# Blanket Run — Winter Hacks (WeMakeDevs x AWS), Dec 17–20, 2026 (solo)

FRESH BUILD. Started after the 8 AM IST Dec 17 kickoff. Do NOT copy or read files from `~/blanket-run` (an earlier pre-kickoff prototype). Write everything new in this repo. Design notes below were planned before kickoff; all code is written during the event (disclosed in the writeup).

## Judging rules (hard constraints)
- Judges score ONLY three things: the public GitHub repo, a < 3 min YouTube video, and a short writeup (problem, build, where AWS fits). No live demo. Criteria: see "Judging" below.
- Anything not shown in the video does not count. Every AWS service must appear on screen (see "Demo shot" lines in `docs/aws-usage.md`).
- Never claim a feature (README, writeup, video, UI copy) that is not working and shown.
- Repo history must match the event dates (Dec 17–20): commit small and often. Never read, copy or diff anything from `~/blanket-run`.

## Scope (cut on Dec 18, a day behind)
- Order after Phase 6 (updated Dec 18 evening; supersedes the earlier Tier 3 / Location cut):
  1. Phase 5a: AWS X-Ray tracing on all functions + CloudWatch dashboard in template.yaml (claims/min, 200 vs 409, TransactionConflict retries, cold starts, p95 latency) from EMF custom metrics. Deploy dev then prod; add Demo shots to docs/aws-usage.md.
  2. Amazon Location Service upgrade: MapLibre + Location map style (API key restricted to the Amplify URL and localhost) and route calculator for road distance/ETA in recommendations, Haversine fallback. Check pricing/free tier and tell the user the expected cost BEFORE building.
  3. Bedrock dispatch copilot ONLY if 1–2 are done by Dec 19 12:00 IST: concrete, data-grounded suggestions that the coordinator applies through the existing transactional routes.
  - SKIP SNS.
- Amazon Location SHIPPED Dec 18 (~20:00 IST): MapLibre + dark Monochrome style (key: GetTile only, referers, expires 2027-01-15), CalculateRouteMatrix cached 15 min with straight-line fallback; road km + ETA in claim form, 409 chips, reroute. Schematic kept as fallback. Proof: `E2E_SCRIPT=map.mjs npm run e2e`.
- Phase 5a SHIPPED Dec 18: X-Ray (all functions, SDK layer patches botocore) + CloudWatch dashboard `blanket-run-<stage>` from EMF (namespace BlanketRun/<stage>); deployed dev + prod. Video shots: dashboard + one POST /claims trace.
- WebSocket push (Tier 2) SHIPPED Dec 18 after Phase 4: DynamoDB Streams → BroadcastFunction → API Gateway WebSocket (doorbell only, no data); 30 s safety poll while live, 4 s polling fallback. Proof: `E2E_SCRIPT=live.mjs npm run e2e`.

## The problem
During cold waves, relief hubs hold scarce blankets and night shelters need them. Volunteers coordinating over WhatsApp double-claim the same stock: two volunteers drive to a hub for the same 10 blankets, one arrives to an empty shelf, and a CRITICAL shelter stays cold. Blanket Run is a real-time board where a claim either atomically reserves stock and shelter need, or is rejected instantly with alternatives. Nobody can double-claim.

## Judging (from wemakedevs.org/aws/winter) — optimise for these
1. Idea and impact  2. Built on AWS  3. Design and usability  4. Execution (one working feature beats five half-done)  5. Demo video (< 3 min, must SHOW AWS).
Judges see only: public repo, writeup, video. No live demo. Every AWS service must earn its place and be visible in the video.

## Environment
Windows + Ubuntu WSL 2, Brave. Python 3.14, Node v26. Region `ap-south-1` (Mumbai). User runs `aws configure` themselves — never ask for or print credentials. Keep a $1 AWS Budget alert in place.

## Architecture (AWS SAM, all IaC in `template.yaml`)
Tier 1 = must ship. Tier 2 = ship if Tier 1 is solid. Tier 3 = stretch. Verify every service/feature is available in ap-south-1 before building it; if not, say so and propose the closest alternative.

### Tier 1 — core (correctness story)
- **Amazon DynamoDB** (on-demand): `Hubs`, `Shelters`, `Claims` (+ GSI `ShelterStatusIndex` PK shelter_id, SK status). Point-in-time recovery on.
- **AWS Lambda** (python3.14) API router + **Amazon API Gateway HTTP API** with CORS.
- **DynamoDB TransactWriteItems** for claim/cancel/deliver/reroute/expire — the heart of the project.
- **Amazon EventBridge Scheduler**: each new claim creates a one-time `at(expires_at)` schedule (ActionAfterCompletion=DELETE) that invokes an `ExpireClaimFunction`. Expiry is a conditional transaction (no-op if the claim already moved on). Delete the schedule on IN_TRANSIT/CANCELLED (ignore not-found). Keep lazy expiry in GET /board as a fallback so the UI is exact to the second.
- **Amazon Cognito** user pool with groups `coordinators` and `volunteers`; HTTP API JWT authorizer. Coordinator-only routes enforced server-side via the group claim. `volunteer_name` comes from the token, not the body. Seed demo users via a script (no self sign-up needed for judges; document demo logins in README).
- **AWS Amplify Hosting** for the React frontend, connected to the public GitHub repo, env var `VITE_API_URL` (+ Cognito ids).

### Tier 2 — real-time + map (design/usability story)
- **DynamoDB Streams → BroadcastFunction → API Gateway WebSocket API**: push board changes to all connected clients (connections table with TTL). Frontend uses WebSocket, falls back to 5 s polling if disconnected. Show two browser windows updating live in the video.
- **Amazon Location Service**: real Hyderabad map (MapLibre + Location map style via API key) for hubs/shelters/claim lines, and **route calculator** for road distance + ETA in shelter recommendations (fallback to Haversine if the call fails).

### Tier 3 — stretch
- **Amazon Bedrock** "Dispatch copilot": coordinator clicks "Suggest plan"; Lambda sends current board JSON to a Bedrock model (Amazon Nova or Claude, via cross-region inference if needed) and returns a short, structured rebalancing suggestion. Suggestions are advisory only — the human clicks to apply, and applying goes through the normal transactional routes.
- **Observability**: AWS X-Ray tracing on functions, a CloudWatch dashboard (claims/min, 409s, TransactionConflict retries, p95 latency) defined in the template, structured JSON logs.
- **Amazon SNS**: email alert to coordinators when a CRITICAL shelter has open need and no active claim for > N minutes.

## Data model
- Hubs (PK hub_id): name, lat, lng, available_qty
- Shelters (PK shelter_id): name, lat, lng, urgency (CRITICAL/HIGH/MEDIUM), needed_qty, reserved_qty, open_need, delivered_qty. Invariant: open_need = max(0, needed_qty - reserved_qty).
- Claims (PK claim_id = client request_id UUID for idempotency): hub_id, shelter_id, volunteer_name, volunteer_sub, quantity, status (CLAIMED/IN_TRANSIT/DELIVERED/CANCELLED/EXPIRED), created_at, expires_at (90 s lease while CLAIMED, removed on IN_TRANSIT), schedule_name.
- Seed: H-1 Central Relief Hub 20, H-2 North Depot (Secunderabad) 15, H-3 South Depot (Charminar) 25; S-1 Old City Night Shelter CRITICAL need 10, S-2 Railway Station Camp HIGH need 25, S-3 Riverbank Relief Tent MEDIUM need 15. Real Hyderabad coordinates.

## API (HTTP API, JWT auth)
- `GET /board` (any user) → {hubs, shelters, claims, server_epoch}; lazy-expires overdue CLAIMED.
- `POST /claims` (volunteer or coordinator) → 3-item transaction (hub available_qty >= q, shelter open_need >= q, put claim attribute_not_exists). Jittered retry on TransactionConflict (count retries in a metric). Duplicate request_id → 200 with existing claim. 409 with reason HUB_STOCK_EXHAUSTED + alternate_hubs or SHELTER_NEED_FILLED + alternate_shelters.
- `PATCH /claims/{id}/status` → IN_TRANSIT (lease valid), DELIVERED (+delivered_qty), CANCELLED (restock hub; open_need recomputed with the invariant, NOT blindly + q).
- `POST /claims/{id}/reroute` (coordinator) → move quantity to new shelter atomically; recompute old shelter open_need with the invariant; optimistic-concurrency conditions on reserved/needed; reason codes TARGET_NEED_FILLED / CLAIM_STATE_CHANGED / REROUTE_CONFLICT.
- `POST /hubs/{id}/restock` (coordinator)
- `PATCH /shelters/{id}` (coordinator) → update needed_qty with condition reserved_qty unchanged (retry); if needed < reserved return reroute_required, affected_claims (via GSI), recommended_shelters (highest open_need, then shortest distance/ETA).
- `POST /admin/seed` (coordinator) → reset demo board.
- (Tier 3) `POST /copilot/suggest` (coordinator).

## Frontend (React + Vite, JS)
Dark "night shift relief ops" look. Header: server clock, leased, on the road, live link status. Supply-lines map (dashed = leased, animated = in transit, urgency colours in the legend, Hyderabad area context). Volunteer view: claim form (default qty = min(stock, open need); hub dropdown shows "H-3 · 25 on shelf"; disabled button explains why), 409 alternatives as chips, run ledger with drift-free lease countdown (expires_at vs server_epoch, capped at lease length), start/deliver/cancel. Coordinator view: totals, restock, edit need, reroute banner with one-click reroute or cancel, seed/reset (two-step). "Why no double-claims" explainer (atomic transaction → 90 s lease → auto-expiry by EventBridge Scheduler). Concurrency Lab drawer: re-seeds, fires 5 parallel POST /claims (fresh crypto.randomUUID each, performance.now latency), shows 2 × 200 / 3 × 409, 20 → 10 → 0, and pass/fail. Responsive to 390 px. Login screen with Cognito (Amplify JS auth or hosted UI).

## Testing
- `backend/tests/` unit tests with moto (transactions, invariants, idempotency, expiry, reroute, auth group checks). Bookkeeping check after every test: stock conserved, reserved/delivered match claims, open_need invariant.
- `scripts/race.py`: 5 (and 20) truly parallel claims against the DEPLOYED API — report status codes, latency, and TransactionConflict retries. This is the real-contention proof (local moto was serialized).
- Playwright e2e against the Amplify URL (don't run during the demo recording; it resets the board).

## Working rules
- Separate dev and prod stacks (`blanket-run-dev`, `blanket-run`); use `sam sync --watch` on dev while iterating.
- Commit after every working step with a clear message. Repo is public: never commit secrets, .env.local, keys, or .aws-sam/.
- Keep a running `docs/aws-usage.md`: each service, why it is used, what breaks without it, Demo shot, Status.
- Update `docs/how-it-works.md` after every phase (user's interview study notes, plain language): per component what it does, why chosen, rejected alternative + why, trade-offs, 3 likely interview questions with short answers. Commit it with the phase.
- Least-privilege IAM in the template (no wildcard actions except where the service requires it).
- Tag all resources `project=blanket-run`. Write `scripts/teardown.sh`.

## Phases (do in order, stop and report at each checkpoint)
0. Tooling: install AWS CLI v2 + latest SAM CLI in WSL; verify `aws sts get-caller-identity` (user runs `aws configure`). Check region availability for Scheduler, Cognito, Location, Bedrock, WebSocket API.
1. Backend Tier 1 + unit tests → deploy dev → `scripts/race.py` against dev. CHECKPOINT.
2. Frontend core + Cognito login against dev API. CHECKPOINT (screenshots).
3. Tier 2: WebSocket push, Location map + routes. CHECKPOINT.
4. Deploy prod stack, Amplify Hosting from GitHub, seed demo users. CHECKPOINT (live URL).
5. Tier 3 if time (target: done by Dec 19 noon).
6. README (problem, architecture diagram, AWS usage table, concurrency proof with deployed numbers, demo logins, how to run/deploy, AI tools used: Gemini for planning, Claude Code for building; disclosure that design was planned before kickoff), writeup draft, video script.

## Schedule
- Dec 17: Phases 0–2. Dec 18: Phases 3–4 + polish. Dec 19: Phase 5, README, record video. Dec 20: submit in the afternoon (form closes at midnight IST, strict).

## End-of-project checklist
- [ ] After the video is recorded: reset the prod demo board (Coordinator tools → Reset demo board).
- [ ] After the video is recorded: rotate the prod demo passwords (`backend/.venv/bin/python scripts/seed_users.py prod --rotate`: new random passwords, saved only to the gitignored `scripts/.demo-users.json`). The old ones were shared and also printed in local session logs. Never commit the new ones.
