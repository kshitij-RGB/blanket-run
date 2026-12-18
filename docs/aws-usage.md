# AWS usage

Every service here must earn its place and be visible in the demo video. **Status** is updated only once the service is deployed and verified; nothing marked *planned* may be claimed in the README, writeup or video.

## Amazon DynamoDB
- **Why:** Hubs, Shelters and Claims tables (on-demand, PITR on). `TransactWriteItems` is the core of the system: one claim atomically decrements hub stock, reserves shelter need and writes the claim, or does none of it.
- **What breaks without it:** two volunteers can read "20 on shelf", both claim 20, and one drives to an empty hub. That double-claim is the problem this project solves.
- **Demo shot:** DynamoDB console → `Hubs` table items: H-1 `available_qty` goes 20 → 0 after the Concurrency Lab fires 5 parallel claims; `Claims` items show 2 CLAIMED.
- **Status:** verified on `blanket-run-dev` (race.py: 2 × 200 / 3 × 409, 20 → 0; 10 × 2 blankets absorbed real TransactionConflicts).

## AWS Lambda
- **Why:** `ApiFunction` (Python 3.14 router for all REST routes), `ExpireClaimFunction` (invoked by EventBridge Scheduler to release an expired lease), `BroadcastFunction` (DynamoDB Streams → WebSocket push) and `WebSocketFunction` (tracks open sockets).
- **What breaks without it:** no server-side place to run conditional transactions; clients cannot be trusted to enforce stock rules.
- **Demo shot:** Lambda console → `ExpireClaimFunction` → Monitor → CloudWatch log line `claim expired` ~90 s after an unstarted claim.
- **Status:** verified on `blanket-run-dev` (smoke.py; expire-claim invoked by Scheduler). Account concurrency limit is 10, so 20 parallel requests get 503s; request a Service Quotas increase before any larger demo.

## Amazon API Gateway (HTTP API)
- **Why:** public HTTPS entry point, CORS, per-route JWT authorization and throttling in front of `ApiFunction`.
- **What breaks without it:** no authenticated, throttled public API for the Amplify frontend.
- **Demo shot:** API Gateway console → Routes list with the JWT authorizer attached; terminal running `scripts/race.py` against the execute-api URL.
- **Status:** verified on `blanket-run-dev` (401 without token, JWT authorizer on all 7 routes).

## Amazon EventBridge Scheduler
- **Why:** each claim gets a one-time `at(expires_at)` schedule (auto-deleted after it runs) that invokes `ExpireClaimFunction`, so an abandoned 90 s lease returns stock to the hub even if nobody has the board open. Deleted when the claim starts delivery or is cancelled. `GET /board` also lazily expires overdue leases, so the UI is exact to the second.
- **What breaks without it:** abandoned claims lock blankets forever (or until someone happens to load the board).
- **Demo shot:** EventBridge Scheduler console → schedule group `blanket-run-<stage>` showing a `claim-<uuid>` schedule right after a claim, gone after it fires; Hubs stock restored.
- **Status:** verified on `blanket-run-dev` (smoke.py: schedule created per claim, deleted on start/cancel, abandoned lease EXPIRED ~20 s after lease end with no board polling, schedule self-deleted).

## DynamoDB Streams + API Gateway WebSocket API (live push)
- **Why:** every write to Hubs, Shelters or Claims lands on a DynamoDB Stream (keys only). `BroadcastFunction` reads it and posts a tiny `board_changed` notice to every open socket through the API Gateway WebSocket API (`@connections`). Browsers then re-fetch `GET /board` with their Cognito token, so the socket carries no data. Open sockets live in a connections table with TTL; dead ones are removed on `GoneException`.
- **What breaks without it:** each window only learns about other people's claims on its next poll (4 s). Two volunteers can look at a stale shelf for seconds, and the claim form's suggestion can be out of date.
- **Demo shot:** two browser windows side by side (volunteer + coordinator), header says **LIVE PUSH**. Claim in one, the other updates in under a second. Then Lambda console → `blanket-run-prod-broadcast` → Monitor logs: `{"msg": "broadcast", "sent": 2, ...}`. Optional: API Gateway console → `blanket-run-prod-live` (WebSocket) routes `$connect` / `$disconnect` / `$default`.
- **Status:** verified on dev and prod via `frontend/e2e/live.mjs` against https://main.diiviy83kuvb7.amplifyapp.com: changes reached the other window in 232–804 ms over 6 rounds. A window with the WebSocket blocked showed "Polling 4 s" and still caught up.

## Amazon Cognito
- **Why:** user pool with `coordinators` and `volunteers` groups; the HTTP API JWT authorizer rejects unauthenticated calls and the Lambda enforces coordinator-only routes from the `cognito:groups` claim. `volunteer_name` comes from the token, never the request body.
- **What breaks without it:** anyone could reset the board, restock hubs or claim under someone else's name.
- **Demo shot:** login screen → volunteer account cannot see coordinator controls; Cognito console → Users and groups.
- **Status:** verified on `blanket-run-dev`: in-app SRP login (Amplify Auth), wrong password rejected, volunteer's coordinator actions get HTTP 403 shown in the UI, groups enforced server-side, name from token (browser e2e + smoke.py). Demo users via scripts/seed_users.py.

## AWS Amplify Hosting
- **Why:** builds and hosts the React frontend straight from the public GitHub repo, with `VITE_API_URL` and Cognito ids as environment variables.
- **What breaks without it:** no public URL for judges or volunteers.
- **Demo shot:** Amplify console → app connected to `kshitij-RGB/blanket-run`, latest build green, then the live URL.
- **Status:** verified: app `blanket-run` (diiviy83kuvb7) builds `main` from GitHub via the Amplify GitHub App, monorepo root `frontend`, prod env vars set by `scripts/amplify_setup.sh`. Live at https://main.diiviy83kuvb7.amplifyapp.com; browser e2e passes against it.

## Amazon Location Service (Maps + Routes)
- **Why:**
  - **Maps:** the supply-lines map is a real dark Hyderabad street map: MapLibre GL rendering Location's `Monochrome` style with `color-scheme=Dark`. Hubs, shelters, urgency colours, the green "covered" state and claim lines are drawn on top.
  - **The browser API key** (`blanket-run-<stage>-map`, defined in `template.yaml`) can only call `geo-maps:GetTile`, only from the Amplify URL and localhost (referer check), and it expires on 2027-01-15. Style, fonts and sprites are free and need no key permission.
  - **Routes:** `ApiFunction` calls `CalculateRouteMatrix` (car, departing now) for hubs and shelters → shelters. That is 15 trips in one call, cached for 15 minutes per Lambda instance. It gives road distance + ETA for the claim form's suggested run, the 409 "try another hub" chips and reroute targets, and `GET /board` returns the matrix so the browser uses the same numbers. If the call fails, everything falls back to straight-line (Haversine) distance and says "straight".
- **What breaks without it:** volunteers pick hubs by straight-line distance on a schematic. In a city, the "nearest" hub by straight line can be the slower drive, and a reroute decision has no time attached.
- **Demo shot:**
  1. The app's map itself (dark street map with the © AWS, HERE attribution), then a 409 chip reading `H-3 · 25 on shelf · 2.8 km · 15 min`.
  2. Then the Amazon Location console → API keys → `blanket-run-prod-map`: restrictions show `geo-maps:GetTile` only, the referers and the expiry date.
- **Status:** verified on dev and prod (Dec 18).
  - `e2e/map.mjs` passes against localhost (dev) and the live Amplify URL: real map loaded with no fallback, tiles served through the key with 0 failures, 6 markers, a claim line, and the claim form showing "2.8 km · 15 min by road". The 390 px layout fits.
  - With the key, a tile request from another referer gets 403.
  - `GET /board` on prod returns 15 road routes.
  - Unit tests (with a fake routes client) cover the road values in 409s and reroutes, caching, and the straight-line fallback when routing fails.
  - The full 22-check e2e passes on the live site with the real map.

## Amazon CloudWatch (dashboard + Embedded Metric Format) and AWS X-Ray
- **Why:** shows that the claim logic holds up under real use, and where the time goes.
  - Every `POST /claims` prints one **Embedded Metric Format** log line: `Outcome` 200 / 409 / error, plus latency in ms. CloudWatch turns that line into custom metrics; there is no metrics API call on the request path.
  - Also logged: TransactionConflict retries per operation, and one `ColdStarts` line the first time each function instance runs.
  - The dashboard `blanket-run-<stage>` is defined in `template.yaml`. It shows:
    - claims/min, 200 vs 409
    - conflict retries
    - cold starts
    - p95 claim latency
    - HTTP API 4xx/5xx and p95
    - Lambda concurrency against the account limit of 10
  - **X-Ray** active tracing runs on all four functions. The X-Ray SDK, in a small layer, patches botocore, so every DynamoDB, Scheduler and `@connections` call is a subsegment of the trace.
- **What breaks without it:** we could prove "no oversell" only by running scripts. We couldn't see live that refusals are working as designed, how many conflicts were absorbed, or why a request was slow (cold start, a slow Scheduler call, or throttling).
- **Demo shot:**
  1. CloudWatch → Dashboards → `blanket-run-prod` right after a few Concurrency Lab runs. Point at the orange 409 bars next to the green 200s, the retries bar, and the concurrency line touching the red limit of 10.
  2. Then X-Ray → Traces → open one `POST /claims` trace. The timeline shows `TransactWriteItems` (~15 ms) and then `CreateSchedule` (~70 ms).
- **Status:** verified on dev and prod (Dec 18).
  - All 10 metric series appeared in `BlanketRun/dev`: Claims and ClaimLatency per Outcome, ColdStarts for api/broadcast/expire/ws, and TransactionConflicts/Retries for claim. Every dashboard widget rendered real data (checked with `GetMetricWidgetImage`).
  - The X-Ray service map shows the 4 functions, the 4 DynamoDB tables, Scheduler and execute-api.
  - In a warm claim trace, the request took 100 ms, of which `CreateSchedule` was 69 ms and `TransactWriteItems` 15 ms.
  - Cost: the X-Ray SDK layer added about 60 ms to cold-start init (median 208 → 266 ms over a small sample). Warm requests are unaffected.

## AWS SAM / AWS CloudFormation
- **Why:** the whole backend (tables, functions, API, authorizer, scheduler role, user pool) is one `template.yaml`; `blanket-run-dev` and `blanket-run` stacks are created from it, and `scripts/teardown.sh` removes them.
- **What breaks without it:** manual console setup that cannot be reproduced from the repo.
- **Demo shot:** CloudFormation console → `blanket-run` stack Resources tab.
- **Status:** verified: `blanket-run-dev` and `blanket-run` (prod) stacks deployed from template.yaml. Prod CORS allows only the Amplify origin (checked with a preflight from another origin: no allow-origin header).
