# AWS usage

Every service here must earn its place and be visible in the demo video. **Status** is updated only once the service is deployed and verified; nothing marked *planned* may be claimed in the README, writeup or video.

## Amazon DynamoDB
- **Why:** Hubs, Shelters and Claims tables (on-demand, PITR on). `TransactWriteItems` is the core of the system: one claim atomically decrements hub stock, reserves shelter need and writes the claim, or does none of it.
- **What breaks without it:** two volunteers can read "20 on shelf", both claim 20, and one drives to an empty hub. That double-claim is the problem this project solves.
- **Demo shot:** DynamoDB console → `Hubs` table items: H-1 `available_qty` goes 20 → 0 after the Concurrency Lab fires 5 parallel claims; `Claims` items show 2 CLAIMED.
- **Status:** planned (Phase 1).

## AWS Lambda
- **Why:** `ApiFunction` (Python 3.14 router for all REST routes) and `ExpireClaimFunction` (invoked by EventBridge Scheduler to release an expired lease).
- **What breaks without it:** no server-side place to run conditional transactions; clients cannot be trusted to enforce stock rules.
- **Demo shot:** Lambda console → `ExpireClaimFunction` → Monitor → CloudWatch log line `claim expired` ~90 s after an unstarted claim.
- **Status:** planned (Phase 1).

## Amazon API Gateway (HTTP API)
- **Why:** public HTTPS entry point, CORS, per-route JWT authorization and throttling in front of `ApiFunction`.
- **What breaks without it:** no authenticated, throttled public API for the Amplify frontend.
- **Demo shot:** API Gateway console → Routes list with the JWT authorizer attached; terminal running `scripts/race.py` against the execute-api URL.
- **Status:** planned (Phase 1).

## Amazon EventBridge Scheduler
- **Why:** each claim gets a one-time `at(expires_at)` schedule (auto-deleted after it runs) that invokes `ExpireClaimFunction`, so an abandoned 90 s lease returns stock to the hub even if nobody has the board open. Deleted when the claim starts delivery or is cancelled. `GET /board` also lazily expires overdue leases, so the UI is exact to the second.
- **What breaks without it:** abandoned claims lock blankets forever (or until someone happens to load the board).
- **Demo shot:** EventBridge Scheduler console → schedule group `blanket-run-<stage>` showing a `claim-<uuid>` schedule right after a claim, gone after it fires; Hubs stock restored.
- **Status:** planned (Phase 1).

## Amazon Cognito
- **Why:** user pool with `coordinators` and `volunteers` groups; the HTTP API JWT authorizer rejects unauthenticated calls and the Lambda enforces coordinator-only routes from the `cognito:groups` claim. `volunteer_name` comes from the token, never the request body.
- **What breaks without it:** anyone could reset the board, restock hubs or claim under someone else's name.
- **Demo shot:** login screen → volunteer account cannot see coordinator controls; Cognito console → Users and groups.
- **Status:** planned (Phase 1 backend, Phase 2 login UI).

## AWS Amplify Hosting
- **Why:** builds and hosts the React frontend straight from the public GitHub repo, with `VITE_API_URL` and Cognito ids as environment variables.
- **What breaks without it:** no public URL for judges or volunteers.
- **Demo shot:** Amplify console → app connected to `kshitij-RGB/blanket-run`, latest build green, then the live URL.
- **Status:** planned (Phase 4).

## AWS SAM / AWS CloudFormation
- **Why:** the whole backend (tables, functions, API, authorizer, scheduler role, user pool) is one `template.yaml`; `blanket-run-dev` and `blanket-run` stacks are created from it, and `scripts/teardown.sh` removes them.
- **What breaks without it:** manual console setup that cannot be reproduced from the repo.
- **Demo shot:** CloudFormation console → `blanket-run` stack Resources tab.
- **Status:** planned (Phase 1).
