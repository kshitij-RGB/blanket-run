# How Blanket Run works (study notes)

Plain-language notes for learning and interviews. Updated after every phase.
For each part: what it does, why we chose it, what we rejected, trade-offs, and three likely interview questions.

**Covered so far:** Phase 1 (backend, 1–11), Phase 2 (frontend + login, 12–18), Phase 4 (production + hosting, 19–21), live push (22).

---

## The big picture

A volunteer taps "claim 10 blankets from Hub 1 for Shelter 2". Behind that:

```
Browser ──HTTPS + ID token──▶ API Gateway (HTTP API)
                                 │  checks the Cognito token (JWT authorizer)
                                 ▼
                              Lambda "api" ──one transaction──▶ DynamoDB (Hubs, Shelters, Claims)
                                 │
                                 └─ creates a one-time schedule ─▶ EventBridge Scheduler
                                                                    │ 90 s later
                                                                    ▼
                                                     Lambda "expire-claim" ──▶ DynamoDB (give stock back)
```

The one rule the whole system protects: **a blanket can never be promised twice.**

---

## 1. DynamoDB tables and the data model

**What it does.** Three tables. `Hubs` holds stock (`available_qty`). `Shelters` holds how many blankets each shelter needs (`needed_qty`), how many are already promised (`reserved_qty`), how many arrived (`delivered_qty`), and `open_need`, which is how many it still needs. `Claims` holds each volunteer's promise to move blankets from a hub to a shelter, with a status: CLAIMED → IN_TRANSIT → DELIVERED, or CANCELLED / EXPIRED.

A global secondary index (`ShelterStatusIndex`) lets us ask "which active claims go to shelter S-2?" without scanning every claim.

**Why.** Serverless and pay-per-request: it costs nothing when idle and needs no servers. It also supports **transactions with conditions**, which is the feature the whole app rests on.

**Rejected: RDS / Aurora Postgres.** `SELECT ... FOR UPDATE` would work, but it means a database server or cluster to run, VPC networking for Lambda, and connection pooling (Lambda can open hundreds of connections). That's too much operating work for a 3-day build.

**Trade-offs.**
- We store `open_need` even though it can be computed (`needed - reserved`). That's deliberate: a condition like `open_need >= :q` can only check a stored attribute. The cost is that every write must keep `open_need` correct. Tests check this invariant after every test.
- `reserved_qty` counts CLAIMED + IN_TRANSIT + DELIVERED claims ("committed blankets"). Delivery doesn't change it, so `open_need` doesn't jump back up after a delivery.
- The board uses `Scan`, which is fine for a handful of hubs and shelters but would need a proper query pattern at city scale.

**Interview questions.**
1. *Why store `open_need` if you can compute it?* So DynamoDB can enforce "the shelter still needs at least q" inside the transaction's condition. Conditions can't do arithmetic across attributes.
2. *What is the GSI for?* When a coordinator lowers a shelter's need, we look up that shelter's active claims (shelter_id + status) to suggest reroutes, without a full table scan.
3. *Why on-demand billing?* Traffic is spiky (a cold-wave night) and near zero otherwise. On-demand needs no capacity planning, and an idle demo costs about $0.

---

## 2. The claim transaction (the core)

**What it does.** One `TransactWriteItems` call with three parts, which all succeed or all fail:
1. Hub: subtract q, **only if** `available_qty >= q`.
2. Shelter: add q to reserved and subtract it from open_need, **only if** `open_need >= q`.
3. Claims: insert the claim, **only if** no claim with this id exists.

If any condition fails, DynamoDB writes nothing and tells us which part failed. We turn that into a 409 with a reason (`HUB_STOCK_EXHAUSTED` or `SHELTER_NEED_FILLED`) and suggest other hubs or shelters, ranked by stock or need and then distance.

**Why.** The check and the write happen together inside the database, so there's no gap between "read stock = 20" and "write stock = 10" for another request to slip into. That gap is exactly how double-claiming happens.

**Rejected: read-then-write in the Lambda** (read stock, check in Python, write). Two requests can both read 20 and both write 10, so 20 blankets get promised twice. **Rejected: a lock table / distributed lock.** It adds a second write, lock timeouts and stuck-lock cleanup, and gives us nothing the conditional transaction doesn't already.

**Trade-offs.** Transactions cost 2× the write capacity of plain writes and are limited to 100 items, which is irrelevant here. When two transactions touch the same item at the same moment, DynamoDB cancels one with `TransactionConflict`, so we must retry (section 4).

**Proof on real AWS (`scripts/race.py`).** 5 parallel claims for 10 blankets each from a hub holding 20: exactly 2 × 200 and 3 × 409. Stock 20 → 0, never negative. With 10 parallel claims of 2 blankets each, all 10 succeed and DynamoDB reported real `TransactionConflict`s that the retry absorbed.

**Interview questions.**
1. *How do you prevent overselling?* A conditional write evaluated atomically by the database (`available_qty >= q`) inside a transaction with the shelter update and the claim insert. It never relies on a value read earlier.
2. *Optimistic or pessimistic concurrency?* Optimistic: no locks. Conflicting writers are rejected and retry. It suits short, rarely-conflicting writes.
3. *What if both the hub and the shelter conditions fail?* DynamoDB may report only one of them. We prefer the hub reason when the hub really is short, so the message is consistent. A unit test simulates DynamoDB reporting only the shelter.

---

## 3. Idempotency (request_id)

**What it does.** The browser generates a UUID per claim attempt and sends it as `request_id`. It becomes the claim's primary key. If the same request arrives twice (double-tap, network retry), the third part of the transaction fails `attribute_not_exists`, and we return the existing claim with 200 and `replayed: true`. Stock moves only once.

**Why.** On mobile networks a request can succeed while the response is lost. The client must be able to retry safely.

**Rejected: deduplication by "same volunteer + hub + shelter within N seconds".** It guesses intent and blocks legitimate repeat claims.

**Trade-offs.** The client must keep the same id when retrying. If another account reuses an id, we return 409 `REQUEST_ID_CONFLICT` instead of leaking someone else's claim.

**Interview questions.**
1. *What is idempotency?* Doing the same request twice has the same effect as doing it once.
2. *Why make the request id the primary key?* The uniqueness check then comes free inside the same transaction, with no separate dedup table.
3. *What does a replay return?* The original claim with 200, so the client can't tell (and doesn't need to tell) whether it was a retry.

---

## 4. Retrying TransactionConflict with jitter

**What it does.** `db.transact()` retries up to 8 times when DynamoDB cancels a transaction because another one was touching the same item. It sleeps a random time (0 to 25 ms, then up to 50, 100... capped at 400 ms) between attempts. Each response includes `retries`, and a CloudWatch metric is written using Embedded Metric Format (a JSON log line that CloudWatch turns into a metric, with no extra API call).

**Why random ("jitter")?** If 5 losers all wait exactly 50 ms, they collide again. Random waits spread them out.

**Rejected: fixed delay or immediate retry,** which repeat the collision.

**Trade-offs.** Slightly higher latency under heavy contention. After 8 attempts we give up with 503 `BUSY`, and the client can safely retry with the same request_id.

**Interview questions.**
1. *Conflict vs. condition failure?* Conflict = timing collision, so retry. Condition failure = business rule (no stock), so don't retry; tell the user.
2. *Why exponential backoff with jitter?* Backing off reduces load and jitter breaks lockstep, which together stop retry storms.
3. *How do you observe it?* `TransactionConflicts` / `TransactionRetries` metrics via EMF, plus the `retries` field `race.py` prints.

---

## 5. Releasing stock safely (optimistic concurrency with a guard)

**What it does.** When a claim is cancelled, expires or is rerouted away, the shelter must get `reserved -= q` and `open_need = max(0, needed - reserved)`. DynamoDB update expressions can't do `max()`, so we read the shelter, compute the new absolute values in Python, and write them **only if `reserved_qty` and `needed_qty` are still what we read**. If someone changed the shelter in between, the guard fails, and we re-read and retry. Editing a shelter's need works the same way (guard on `reserved_qty`).

**Why.** "Just add q back to open_need" is wrong if a coordinator lowered the need meanwhile: open_need would go above `needed - reserved`. A test covers exactly that case.

**Rejected: blind increments** (incorrect). **Rejected: never clamping** (negative open_need breaks the claim condition).

**Trade-offs.** One extra read per release and possible retries under contention, in exchange for an invariant that always holds.

**Interview questions.**
1. *What is optimistic concurrency control?* Read a version, write only if it's unchanged, otherwise retry. No locks held.
2. *Why not compute max() in DynamoDB?* Update expressions support + and − but not max/min.
3. *How do you know it's correct?* After every unit test we recompute everything from the claims (stock conserved, reserved/delivered match, open_need invariant) and assert it.

---

## 6. Leases and EventBridge Scheduler (auto-expiry)

**What it does.** A claim is a **90-second lease**: the volunteer must press "start delivery" within 90 s or the blankets go back. When a claim is created, the Lambda creates a **one-time EventBridge Scheduler schedule** at `expires_at + 1 s` that invokes `ExpireClaimFunction`, and the schedule deletes itself after running. That function expires the claim only if it's **still CLAIMED and the time is up** (conditional transaction), then gives the stock back. Starting delivery or cancelling deletes the schedule. Proven live: `scripts/smoke.py` watches the claim in DynamoDB without touching the API, and it flips to EXPIRED on its own (about 20 s after the lease ended in our run).

There's also a **lazy fallback**: `GET /board`, and a claim that would otherwise fail, first expire any overdue leases. The UI is exact to the second even if Scheduler is a little late.

**Why a lease at all?** Without it, a volunteer who claims and then disappears locks blankets forever.

**Rejected: DynamoDB TTL.** It deletes items "within a few days", not on time, and deletion isn't a restock. **Rejected: a cron Lambda every minute scanning for expired claims.** It wastes invocations when idle, is up to a minute late, and adds a full scan. **Rejected: only lazy expiry.** Stock stays locked until someone happens to load the board.

**Trade-offs.** One schedule per claim (free tier: 14 million invocations/month). Scheduler isn't to-the-second precise, hence the lazy fallback. Both paths use the same conditional expiry, so running twice is harmless.

**Interview questions.**
1. *What if the volunteer presses "start" at second 89 and the expiry fires at second 90?* Both are conditional. "Start" requires CLAIMED and an unexpired lease; expiry requires CLAIMED and an expired lease. Exactly one wins and the other is a no-op.
2. *Why one-time schedules instead of a cron?* Work happens only when a lease actually ends, on time, with nothing to scan.
3. *What if creating the schedule fails?* The claim still stands (it's logged), and the lazy fallback expires it on the next board load or claim.

---

## 7. Lambda: one router function + one expiry function

**What it does.** `blanket-run-<stage>-api` handles all 7 routes through a small dictionary router (`app.py`). `blanket-run-<stage>-expire-claim` only runs from Scheduler. Python 3.14 on arm64 (Graviton: cheaper per ms).

**Why one router?** Shared code, one cold start to warm, and simple deploys. **Rejected: one function per route.** Seven functions with duplicated config and more cold starts, for no isolation benefit at this size.

**Trade-offs.** One IAM role covers all routes, so it's slightly broader than per-route roles (still limited to the three tables and our schedule group). The expiry function has its own narrower role.

**Finding on real AWS.** This new account's Lambda concurrency limit is **10**. With 20 simultaneous requests, API Gateway returned 503 for the throttled ones. The limit can be raised through Service Quotas, and the demo's 5-way race fits within 10.

**Interview questions.**
1. *Monolithic Lambda vs. function per route?* For a small API one router is simpler and warmer. Split when routes need different scaling, permissions or teams.
2. *What is a cold start and how did you see it?* The first request on a new instance loads the runtime and code, about 1 s here vs. about 300 ms warm, visible in race.py latencies.
3. *What happens when Lambda is throttled behind API Gateway?* The client gets a 503 from API Gateway. No data is touched, and the request is safe to retry with the same request_id.

---

## 8. API Gateway HTTP API + Cognito JWT authorizer

**What it does.** The public HTTPS endpoint. CORS is configured on the API (browser preflight never reaches Lambda), with throttling at 50 req/s and bursts of 100. A **JWT authorizer** checks every request's Cognito ID token (signature, expiry, issuer, audience) before Lambda runs. Lambda then reads the user's id (`sub`), name and groups from the verified token claims.

**Why HTTP API?** Cheaper and faster than REST API, with native JWT authorizers and simple CORS. **Rejected: REST API.** Features we don't need (usage plans, request validation models) at about 3× the price.

**Trade-offs.** HTTP API passes list claims as a string like `"[coordinators volunteers]"`, so we parse both forms (tested).

**Interview questions.**
1. *Where is authentication vs. authorization done?* Authentication (is the token valid?) happens at API Gateway. Authorization (is this user a coordinator? do they own this claim?) happens in Lambda using the verified claims.
2. *Why take `volunteer_name` from the token and not the body?* The body is user-controlled, so anyone could claim under someone else's name. The token is signed by Cognito.
3. *How does CORS work here?* The browser sends an OPTIONS preflight. API Gateway answers it from the CORS config without auth, and real requests then carry the `Authorization` header.

---

## 9. Amazon Cognito (users and roles)

**What it does.** A user pool with two groups, `coordinators` and `volunteers`. Self sign-up is off: demo accounts are created by `scripts/seed_users.py`, and passwords are saved to a gitignored local file. Coordinator-only routes (seed, restock, edit need, reroute) return 403 for volunteers. A volunteer can only move their own claims; a coordinator can move anyone's.

**Why.** A managed identity provider: no password storage, hashing or token signing of our own.

**Rejected: API keys or a shared password.** No per-person identity, so we couldn't tell volunteers apart or enforce "only your own claim".

**Trade-offs.** Group changes only apply when the user gets a new token. Tokens last 12 hours (chosen for a demo).

**Interview questions.**
1. *ID token vs. access token?* The ID token says who you are (name, email, groups). The access token is for calling APIs with scopes. We use the ID token because we need the `name` claim, and both include groups.
2. *How do you enforce roles?* The `cognito:groups` claim in the verified token is checked in Lambda per route.
3. *Why no self sign-up?* Relief coordinators vet volunteers. For the demo, judges use documented demo accounts.

---

## 10. AWS SAM (infrastructure as code)

**What it does.** `template.yaml` defines everything: tables (with point-in-time recovery), user pool and groups, HTTP API and authorizer, both functions with least-privilege policies, the schedule group and the scheduler's invoke role. `samconfig.toml` has `dev` (`blanket-run-dev`) and `prod` (`blanket-run`) stacks, tagged `project=blanket-run`.

**Why.** Reproducible from the repo with one command (`sam build && sam deploy --config-env dev`), and judges can read the whole architecture in one file.

**Rejected: clicking in the console** (not reproducible). **Rejected: CDK** (more powerful, but more code and setup than this app needs).

**Trade-offs.** CloudFormation deploys take a minute or two. Fixed resource names (nice in the console for the video) mean two stacks of the same stage can't coexist.

**Interview questions.**
1. *What does `Transform: AWS::Serverless-2016-10-31` do?* It expands SAM shorthand (e.g. a function with HttpApi events) into plain CloudFormation resources.
2. *How do you keep IAM least-privilege?* Explicit DynamoDB actions on our three table ARNs only, Scheduler actions only on our schedule group, and `iam:PassRole` only for the scheduler role and only to scheduler.amazonaws.com.
3. *Why separate dev and prod stacks?* Iterate and run destructive tests (race.py re-seeds) on dev without touching the demo environment.

---

## 11. Testing strategy

**What it does.**
- `backend/tests/` (49 tests, moto fakes DynamoDB and Scheduler locally): auth, idempotency, contention outcomes, 409 alternatives, every status transition, lease expiry (lazy and scheduled), reroute, retry paths. After **every** test a bookkeeping check recomputes totals from the claims and asserts stock conservation and the open_need invariant.
- `scripts/race.py`: truly parallel claims against the **deployed** API. This is the real-contention proof, because moto processes requests one at a time.
- `scripts/smoke.py`: every route on the deployed stack, plus Scheduler-driven expiry.

**Why both.** Unit tests are fast and cover logic and edge cases. Only real DynamoDB proves behaviour under true concurrency.

**Trade-offs.** moto doesn't reproduce DynamoDB's exact cancellation-reason behaviour (we found one difference and covered it with a test that simulates real DynamoDB).

**Interview questions.**
1. *How do you test concurrency?* Logic with deterministic unit tests (including injected conflicts and races between read and write), and real behaviour with barrier-synchronised parallel requests against the deployed system.
2. *What is an invariant check?* A rule that must always hold (stock conserved, open_need = max(0, needed − reserved)), checked after every test, not just the ones you thought of.
3. *What did testing on real AWS find that local tests didn't?* The account's Lambda concurrency limit of 10 (503s at 20 parallel), and that DynamoDB may report only one failing condition.

---

# Phase 2: frontend

## 12. React + Vite, one board state, no optimistic UI

**What it does.** A single-page React app built with Vite. The whole screen is drawn from one object: the latest `GET /board` response (hubs, shelters, claims, server time). After every action (claim, start, cancel, restock...) the app asks the server for the board again instead of guessing the result.

**Why.** The server, more precisely DynamoDB, is the only judge of who got the blankets. If the UI showed "claimed!" before the server answered (optimistic UI), it would sometimes have to take it back, which is the exact confusion this app exists to remove. One state object means one source of truth and no syncing between stores.

**Rejected: Redux or another state library.** One object plus `useState` is enough; a store adds boilerplate for no benefit here. **Rejected: optimistic updates.** Faster-feeling, but wrong under contention, which is our main use case.

**Trade-offs.** Each action waits for one round trip (about 300 ms) before the screen changes. We accept that: correctness beats a snappy lie.

**Interview questions.**
1. *What is optimistic UI and why didn't you use it?* Showing the expected result before the server confirms. Under contention the guess is often wrong, so we show only confirmed state.
2. *Why no Redux?* Only one piece of shared state (the board), refreshed as a whole. Local `useState` covers form inputs.
3. *Why Vite?* Instant dev server and a fast, small production build with no config.

## 13. Polling and a drift-free lease countdown

**What it does.** The board is fetched every 4 s (paused when the tab is hidden, refreshed immediately when it comes back). A "Live / Stale / Offline" light in the header shows how fresh the data is. The 90 s countdown is computed from the **server's** clock: each response carries `server_epoch`, and we estimate `offset = server_time − local_time_at_the_middle_of_the_request`. We keep the estimate from the fastest of the last 10 requests (the least distorted by network delay) and count down with `expires_at − (local_now + offset)`, capped at 90.

**Why.** Laptop and phone clocks are often off by seconds. Counting down against the local clock would show "30 s left" when the server already considers the lease expired.

**Rejected: WebSockets for now.** Push is nicer, but polling every 4 s is simple, robust and good enough for a 90 s lease. WebSocket push is a Tier 2 stretch. **Rejected: counting down from "90" when the claim response arrives.** It drifts with network delay and resets on reload.

**Trade-offs.** Up to 4 s of staleness, and a small, steady request load (one cheap request per open tab every 4 s).

**Interview questions.**
1. *How do you sync a countdown with the server?* Measure the clock offset from a server timestamp, take the sample with the smallest round trip (like NTP), and render from server time.
2. *Polling vs. WebSockets?* Polling is simpler and works everywhere; push gives instant updates and less waste at scale. Choose by how fresh the data must be and how many clients there are.
3. *What does "Stale" mean in the header?* The last successful poll is more than 10 s old, so the user knows the numbers may be out of date.

## 14. Cognito login in the browser (Amplify Auth)

**What it does.** The login screen uses AWS Amplify's auth library with **SRP** (Secure Remote Password): the password itself is never sent, only a cryptographic proof. Cognito returns tokens, Amplify stores and refreshes them, and every API call sends the ID token in the `Authorization` header. If the API ever answers 401, the app signs out.

**Why.** It's the standard AWS client for Cognito: no hand-written token storage or refresh logic.

**Rejected: Cognito Hosted UI (redirect login page).** It works, but sends users away from the app and takes OAuth redirect setup; an in-app form looks better in a demo. **Rejected: calling Cognito's API by hand with the plain password flow.** Less code, but the password travels (over TLS) and we'd own refresh logic.

**Trade-offs.** Amplify adds about 100 KB (gzipped) to the bundle. Tokens live in browser storage, so XSS protection matters (React escapes output by default; we never inject raw HTML).

**Interview questions.**
1. *What is SRP?* A protocol where client and server prove they both know the password without sending it.
2. *Which token do you send to the API and why?* The ID token, because it carries `name` and `cognito:groups`, which the API uses for the volunteer name and role checks.
3. *What happens when the token expires?* Amplify silently refreshes it with the refresh token; if that fails, the API returns 401 and the app returns to the login screen.

## 15. Roles you can see: UI hints, server decides

**What it does.** Coordinators see restock, edit need, reroute and reset. Volunteers see the claim form, and a **locked "Coordinator tools" card whose buttons still work**: pressing one sends the real request, the API answers **HTTP 403 FORBIDDEN**, and the card shows that response. The Concurrency Lab is coordinator-only because it resets the board.

**Why.** Hiding buttons is not security; anyone can call the API with curl. Showing the 403 proves on camera that the rule lives on the server.

**Rejected: hiding coordinator actions only.** Looks secure, proves nothing.

**Trade-offs.** Volunteers see buttons they can't use; the "locked" label and explanation keep that from being confusing.

**Interview questions.**
1. *Why isn't hiding the button enough?* The API is public; the check must run on the server against the verified token.
2. *Where exactly is the role checked?* In Lambda, from the `cognito:groups` claim that API Gateway's JWT authorizer already verified.
3. *401 vs. 403?* 401 = we don't know who you are (no or invalid token). 403 = we know who you are, and you're not allowed.

## 16. Claim form that explains itself

**What it does.** The hub dropdown shows live stock ("H-3 · 25 on shelf"), the shelter dropdown shows urgency and need, sorted critical-first. The quantity defaults to `min(stock, open need)`. When the button is disabled, a line next to it says exactly why ("Only 20 on H-1's shelf", "S-1 needs nothing more right now"). If the server still refuses (someone else was faster), the 409 reason and clickable alternatives appear: other hubs with stock (nearest first) or other shelters in need (most urgent first). One tap switches the form to that alternative.

**Why.** At night, under stress, a disabled button with no reason, or a bare "error", wastes the volunteer's time. The 409 is a normal, expected outcome, so it gets a helpful answer.

**Rejected: client-side checks only.** The browser's numbers can be up to 4 s old; the server check is the real one, so the UI just helps users avoid obvious failures.

**Interview questions.**
1. *Why validate on both client and server?* Client: fast feedback. Server: the only check that's actually safe.
2. *How are alternatives ranked?* Hubs: enough stock first, then nearest (Haversine distance to the shelter). Shelters: urgency, then biggest need, then distance.
3. *What is the default quantity and why?* `min(hub stock, shelter open need)`, the most this run can usefully carry.

## 17. Concurrency Lab (proof inside the app)

**What it does.** A drawer that resets the board, then fires 5 `POST /claims` **from your browser at the same moment** (`Promise.all`, a fresh `crypto.randomUUID()` request id each, latency timed with `performance.now()`), each for 10 blankets from a hub holding 20. It shows each request's HTTP status, reason and latency, the stock chain **20 → 10 → 0**, the final board read back from the server, and PASS/FAIL (expects 2 × 200 and 3 × 409).

**Why.** Judges only see the video; this makes the core guarantee visible in 5 seconds without a terminal.

**Rejected: only showing `scripts/race.py`.** It's stronger proof (true parallel threads, 20-way runs) but less visual; the video can show both.

**Trade-offs.** Browsers limit parallel connections per host (about 6 over HTTP/1.1; HTTP/2 multiplexes), so 5 is a safe number. It resets the board, so it's coordinator-only.

**Interview questions.**
1. *Are the 5 requests really simultaneous?* They start in the same tick and travel independently; the server sees them overlap, which is why only 2 win. `race.py` adds barrier-synchronised threads for stronger proof.
2. *Why a new UUID per request?* Each tap is a separate claim attempt; reusing an id would turn them into retries of one claim (idempotency would return the same result).
3. *How does it judge PASS?* Exactly floor(20/10) = 2 winners, the rest 409, and the server's final stock and reservation match.

## 18. Schematic SVG map and browser testing

> **Update (Dec 18 evening):** the real map shipped. See section 25. The schematic below is now the fallback when there is no map key or the map can't load, and its marker drawing is shared with the real map.

**What it does.** The "supply lines" map is plain SVG: hubs and shelters placed from their real latitude/longitude (longitude scaled by cos(latitude) so distances look right), the Musi river and Hussain Sagar for orientation, shelter colours by urgency, dashed amber lines for leased claims, and animated cyan lines for runs on the road. On phones, labels shrink to ids so they stay readable. A Playwright script (`npm run e2e`) logs in as different demo users and checks every flow, including the 409 race between two volunteers, the 403, the reroute and the Lab, with no horizontal overflow at 390 px, and saves screenshots.

**Why SVG instead of a real map?** Amazon Location Service was cut on Dec 18 to save time; a schematic is clear, fast and free.

**Rejected: a map library with tiles.** It needs an API key, network tiles and styling time, for little benefit with 6 points.

**Trade-offs.** No streets or road distances; recommendations use straight-line (Haversine) distance.

**Interview questions.**
1. *How do you project lat/lng onto a flat SVG?* Linear mapping inside a bounding box, with longitude multiplied by cos(mid-latitude) so east–west distances aren't stretched (an equirectangular projection, fine at city scale).
2. *How do you test UI flows that need two users at once?* Two browser contexts with separate logins; one empties the hub while the other's form still shows old stock, then we assert the 409 and its alternatives.
3. *How did you run headless Chrome without admin rights?* Downloaded the missing system libraries' .deb files with `apt-get download`, unpacked them locally, and pointed `LD_LIBRARY_PATH` at them.

---

# Phase 4: production and hosting

## 19. AWS Amplify Hosting (frontend from GitHub)

**What it does.** Amplify watches the `main` branch of the public GitHub repo. On every push it runs `amplify.yml`: in the `frontend` folder (a "monorepo app root"), install with `npm ci` on Node 22, `npm run build`, and publish `frontend/dist` to a global CDN with HTTPS at `https://main.diiviy83kuvb7.amplifyapp.com`. The API URL and Cognito ids are **Amplify environment variables** that Vite bakes into the bundle at build time (`VITE_*`). `scripts/amplify_setup.sh` copies them from the prod stack's outputs, so they never drift by hand.

**Why.** Push to deploy, HTTPS and CDN with no servers, and it's the AWS-native way to host a static React app.

**Rejected: S3 + CloudFront by hand.** Same result, but we'd write the bucket policy, Origin Access Control, cache invalidation and a CI pipeline ourselves. **Rejected: Vercel/Netlify.** Fine products, but the hackathon is about building on AWS.

**Trade-offs.** `VITE_*` values are public (they're in the JavaScript anyone can download), which is fine: an API URL and Cognito pool/client ids are not secrets; security comes from the JWT authorizer. Changing them needs a rebuild. Connecting GitHub used the Amplify GitHub App (installed only on this repo), which needs a one-time browser approval.

**Interview questions.**
1. *Are the environment variables in the frontend secret?* No. Anything shipped to the browser is public. Real secrets stay server-side; our API is protected by Cognito tokens, not by hiding its URL.
2. *What is a monorepo app root?* The repo holds backend and frontend; Amplify is told to build only `frontend/` (`appRoot` in amplify.yml plus `AMPLIFY_MONOREPO_APP_ROOT`).
3. *How do you deploy a change?* `git push` to main: Amplify builds and swaps the site atomically; a failed build leaves the old version live.

## 20. Locking CORS to the real site

**What it does.** The prod API's CORS config allows exactly one origin, the Amplify URL (`AllowedOrigins` parameter in `samconfig.toml`). Dev still allows `*` so `localhost:5173` works. We checked it: a preflight from the Amplify origin gets `Access-Control-Allow-Origin`, a preflight from another origin gets none, so browsers on other sites can't read prod responses.

**Why.** Defence in depth: even with a stolen token in some other web page, the browser won't hand that page our responses.

**Rejected: `*` in prod.** Convenient, but needlessly open.

**Trade-offs.** A new frontend domain (custom domain, preview branches) must be added to the list and redeployed. CORS only restrains browsers; curl ignores it, which is why authentication still matters.

**Interview questions.**
1. *What does CORS protect against?* Other websites' JavaScript reading your API's responses in a user's browser. It is not authentication.
2. *What is a preflight?* An automatic `OPTIONS` request the browser sends before a cross-origin request with custom headers (like `Authorization`) to ask which origins, methods and headers are allowed.
3. *Why different CORS for dev and prod?* Dev must work from localhost; prod should only trust the real site.

## 21. Dev and prod, and measuring honestly

**What it does.** Two copies of the whole backend from one template: `blanket-run-dev` (tests reset it freely) and `blanket-run` (prod, used by the Amplify site and the demo). Each has its own tables, user pool, demo users and schedule group. The same e2e script runs against either: `STAGE=prod npm run e2e -- <url>`.

**Honest latency.** Each `POST /claims` response says whether that request hit a Lambda **cold start** and how many **TransactionConflict retries** it took (also on 409s). The Concurrency Lab explains slow requests from these fields instead of guessing. In our runs the slow 409s (about 1 s) were cold starts, not retries, and the Lab says so.

**Rejected: one shared stack.** Every test run would wipe the demo data and users.

**Trade-offs.** Two of everything (still about $0 idle: on-demand tables, pay-per-use Lambda and API Gateway).

**Interview questions.**
1. *How do you detect a cold start inside Lambda?* A module-level flag set at import time: the first invocation of a new execution environment sees it as true, then flips it.
2. *Why separate stacks instead of separate tables in one stack?* Full isolation (users, schedules, API, IAM) with no risk of a test touching prod, from the same template.
3. *Why report metrics per request rather than just averages?* To explain a specific outcome on screen ("this one was slow because of a cold start") and avoid claiming causes we didn't observe.

---

# Live push (Tier 2)

## 22. WebSocket "doorbell": DynamoDB Streams → Lambda → API Gateway WebSocket

**What it does.**
1. Each browser opens a WebSocket to an API Gateway WebSocket API. On `$connect` a small Lambda saves the connection id in a `connections` table (with a 2-hour TTL); `$disconnect` deletes it.
2. The Hubs, Shelters and Claims tables have **DynamoDB Streams** turned on (keys only). Any committed write, whether a claim, restock, Scheduler expiry or anything else, appears on a stream.
3. `BroadcastFunction` is triggered by the streams. It sends `{"type": "board_changed"}` to every saved connection via the `@connections` API, and deletes connections that come back `Gone`.
4. The browser, on a notice, waits 120 ms (one claim touches three tables, so three notices arrive together and become one fetch), then calls `GET /board` as usual.
5. While the socket is up, polling slows to a 30 s safety net; if the socket drops, the app shows "Polling 4 s", polls every 4 s, and reconnects with exponential backoff (1 s, 2 s, 4 s... up to 30 s).

Measured on the live site: a change in one window shows up in the other in **0.2–0.8 s**.

**Why a doorbell, not the data itself?** The socket isn't authenticated (browsers can't send an `Authorization` header on a WebSocket handshake). Sending only "something changed" means a stranger who connects learns nothing; the real data still goes through the Cognito-protected HTTP API. It also keeps one source of truth: the same `GET /board` code path for polling and push.

**Why Streams instead of broadcasting from the API Lambda?** Streams catch **every** change, including ones the API doesn't make (EventBridge Scheduler expiries via the expire Lambda). And the API stays fast: it doesn't wait on fan-out.

**Rejected: AppSync subscriptions.** Powerful (GraphQL with built-in auth), but it's a second API style to learn and model. **Rejected: IoT Core MQTT.** Great for devices; heavy for a web page. **Rejected: just poll faster (1 s).** 4× the requests for every open tab and still up to a second stale.

**Trade-offs.** Two more Lambdas and a WebSocket API to run; one extra round trip after each notice (notice → GET /board). Every change wakes every client, which is fine for one city's board but would need per-area channels at large scale. Streams deliver in order per item, at least once, so duplicate notices are possible and harmless.

**Interview questions.**
1. *How do you push updates to browsers on serverless AWS?* API Gateway WebSocket API holds the connections; a Lambda posts to them with the `@connections` management API; connection ids live in DynamoDB.
2. *What happens if a push is lost or the socket drops?* The 30 s safety poll catches lost notices; on disconnect the app falls back to 4 s polling and reconnects with backoff. We tested a window with WebSockets blocked: it showed "Polling 4 s" and still updated.
3. *Why not send the board in the push message?* Security (the socket is unauthenticated) and simplicity (one read path). The cost is one small extra request per change.

---

# Observability (Phase 5a)

## 23. CloudWatch dashboard from Embedded Metric Format (EMF)

**What it does.**
1. At the end of every `POST /claims`, `ApiFunction` prints one JSON log line. The line has an `_aws` block that says "the field `Claims` (1) and the field `ClaimLatency` (ms) are metrics in namespace `BlanketRun/prod`, split by the dimension `Outcome`". The outcome is `200`, `409` or `error`.
2. CloudWatch Logs reads that line and creates the metrics. Our code makes no CloudWatch API call.
3. Two more kinds of line: `TransactionRetries` / `TransactionConflicts` per `Operation` (only when a transaction had to retry), and `ColdStarts` per `Function`, printed once by each new Lambda instance.
4. The dashboard `blanket-run-<stage>` is a resource in `template.yaml`, so it is created with the stack. It has:
   - claims per minute, stacked 200 vs 409
   - totals for the time range
   - retries per operation
   - cold starts per function
   - p50/p95 claim latency
   - API Gateway requests/4xx/5xx/p95
   - Lambda concurrency against the account limit of 10
   - a short "how to read this" note

**Why EMF.** No extra latency or failure mode on the request path (it's just `print`). The same line stays searchable in Logs Insights, and percentiles (p95) work on it.

**Why a namespace per stage.** Dev tests and prod demo traffic never mix on one graph.

**Rejected: `PutMetricData` from the Lambda.** That is an extra network call on every claim (tens of ms), it needs IAM, and it fails if CloudWatch is slow. **Rejected: only the built-in Lambda/API Gateway metrics.** They can't tell a 409 refusal (the system working) from a 403 or a 400. All three are just "4xx" to API Gateway.

**Trade-offs.**
- Metrics appear about a minute after the request, not instantly.
- Each metric + dimension value is a separate custom metric (we have about 10 per stage). Beyond the free 10 they cost about $0.30 per metric-month, charged per hour of use, so a few cents for this event.
- A dashboard resource can't take tags.

**Interview questions.**
1. *What is EMF?* A JSON log format: an `_aws` block lists which fields are metrics, their units and dimensions. CloudWatch extracts the metrics from the log line asynchronously.
2. *Why is a 409 shown as a normal outcome, not an error?* Here a 409 means the transaction correctly refused a claim that would have double-booked stock or need. Counting it as an error would page someone for the system doing its job. Real errors (`error`, API 5xx) are separate lines.
3. *How do you get p95 latency for one route?* Emit latency as an EMF metric with `Unit: Milliseconds` and use the `p95` statistic. CloudWatch keeps the distribution, not just an average.

## 24. AWS X-Ray tracing

**What it does.**
- `Tracing: Active` is set on all four functions in the template Globals. Lambda records every invocation, including the cold-start `Initialization` phase, and SAM adds the X-Ray write permission to each role.
- A small layer adds the **X-Ray SDK**. `tracing.py` patches `botocore`, so each AWS call becomes a timed subsegment: DynamoDB `TransactWriteItems`, Scheduler `CreateSchedule`, `@connections` posts.
- The service map then draws functions → tables / Scheduler / WebSocket API.

**What it showed us.** In a warm claim of 100 ms, the DynamoDB transaction took **15 ms** and creating the EventBridge Scheduler timer took **69 ms**. The lease timer, not the transaction, is most of a claim's latency. A possible next step is to create the timer asynchronously. We haven't done it, because creating it inside the request means a claim never exists without its expiry timer.

**Why a layer built with `--no-deps`.** `aws-xray-sdk` depends on `botocore`, which the Lambda runtime already has. A normal install would bundle a second, different botocore (tens of MB) next to the runtime's `boto3`. The layer's Makefile installs only `aws-xray-sdk` and `wrapt` wheels for arm64 / Python 3.14, about 2.5 MB. Cost: about +60 ms cold-start init, measured; warm requests are unchanged.

**Rejected: AWS Distro for OpenTelemetry (ADOT) layer.** It is the long-term direction (the X-Ray SDKs are in maintenance mode). But it adds a collector extension to every cold start, and we are already fighting a 10-concurrency limit. **Rejected: Lambda tracing without the SDK.** You see that a function ran, but not which AWS call inside it was slow, which is exactly what found the Scheduler cost.

**Trade-offs.**
- The HTTP API itself can't emit X-Ray segments (only REST APIs can), so traces start at Lambda.
- Calls made from worker threads (the broadcast fan-out) are only traced when the thread carries the trace context; we chose to skip, not log errors.
- Traces are sampled (the first request each second plus 5%), so not every claim has one.

**Interview questions.**
1. *What does X-Ray add over logs?* A per-request timeline across services: which downstream call took how long, and where errors happened, joined by a trace id.
2. *How do you trace AWS SDK calls in Python Lambda?* Turn on active tracing, then patch botocore with the X-Ray SDK (or use OpenTelemetry instrumentation). Every client call becomes a subsegment.
3. *Did tracing change performance?* Measured +~60 ms on cold-start init from importing the SDK, and no visible change warm. Sampling keeps the cost and overhead bounded.

---

# Amazon Location Service (Dec 18 evening)

## 25. Real street map and road ETAs

**What it does.**
1. **Map.** MapLibre GL (an open-source WebGL map renderer) loads Amazon Location's `Monochrome` style in `Dark` colours, centred on our hubs and shelters. Hubs, shelters and claim lines are the **same SVG overlay** as the schematic. The only difference is where a point goes: the schematic uses its own projection, the real map asks the camera (`map.project([lng, lat])`), and the overlay redraws as you pan or zoom. Markers that would overlap (H-2 and S-2 are 750 m apart) are nudged apart with a leader line to their true spot. On phones, markers shrink to 70%.
2. **Key.** The browser needs an API key to fetch tiles. Ours (in `template.yaml`) can only call `geo-maps:GetTile`, only from our site's pages (the Referer check), and expires on Jan 15. Style, fonts and sprites are free and need no permission.
3. **Routes.** The API Lambda calls `CalculateRouteMatrix` once: origins = 3 hubs + 3 shelters, destinations = 3 shelters, giving 15 real trips with road km and drive minutes (car, departing now, so traffic counts). The result is cached for 15 minutes in the Lambda's memory. It drives:
   - the 409 "try another hub" chips (`2.8 km · 15 min`)
   - shelter alternatives
   - reroute targets
   - and, because `GET /board` returns the matrix, the claim form's suggestion and the route line under it ("5 km · 22 min by road")
4. **Fallbacks.** If routing fails (timeout, throttle, permission), trips use straight-line distance and are labelled "straight", and the failure is cached for a minute so we don't hammer Location. If the map can't load (no key, blocked key, no WebGL) within 12 s, the app shows the schematic.

**Why a route *matrix*, cached.** One call answers every question the app asks (any hub or shelter to any shelter), and hubs don't move. Calling per request would add ~100–300 ms to every 409 and cost money on every 4 s poll. With the cache, a busy day is a few hundred routes, inside the free allowance.

**Why routing on the server, not in the browser.** The routing call stays behind IAM (no public key can run up route charges), and the 409 response can rank alternatives by road distance before it reaches the user.

**Rejected: Google Maps / Mapbox.** Another vendor, account and key, and not AWS. **Rejected: road polylines for each claim line.** One `CalculateRoutes` per claim for a prettier line; straight claim lines with real km/min in the text give the same decision information. **Rejected: an unrestricted key.** Anyone could copy it from the page and use it elsewhere.

**Trade-offs.**
- A Referer can be faked from a script, so the key restriction stops casual reuse in other websites, not a determined abuser. Hence tiles only, an expiry date, and the budget alert.
- MapLibre is ~270 kB gzipped. It is loaded lazily, only after login and only when a key is configured.
- Cached ETAs can be up to 15 minutes old.
- Headless test browsers need a software WebGL flag (`--enable-unsafe-swiftshader`).

**Interview questions.**
1. *How do you put an API key in a public web page safely?* You can't keep it secret, so you limit what it can do: least-privilege actions (tiles only), allowed referers, an expiry, and billing alerts. Anything expensive or sensitive goes through your backend with IAM.
2. *Why a distance matrix instead of one route per request?* One call covers all N×M pairs, the locations are static, and caching it makes every later answer free and instant. Per-request routing adds latency and cost to the hot path.
3. *What happens when the routing service is down?* The answer degrades instead of failing: straight-line distance, clearly labelled, and a short negative cache so the outage doesn't add a timeout to every request.
