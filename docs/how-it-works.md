# How Blanket Run works (study notes)

Plain-language notes for learning and interviews. Updated after every phase.
For each part: what it does, why we chose it, what we rejected, trade-offs, and three likely interview questions.

**Phase 1 (backend) covered here.** Frontend, Cognito login UI and Amplify follow in later phases.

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
