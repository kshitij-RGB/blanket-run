# Blanket Run — Winter Hacks (WeMakeDevs x AWS), Dec 17–20, 2026 (solo)

Real-time winter relief logistics app: prevents double-claiming of scarce blankets across relief hubs and shelters during cold waves. Focus on execution, verification and clean code — no basic explanations.

## Environment
- Windows laptop, Ubuntu WSL 2, Brave browser
- Python 3.14.4, Node v26.15.0, npm 11.21.3
- Project root: `~/blanket-run` (`backend/`, `frontend/`)

## Cloud target (deploy later)
AWS SAM (`backend/template.yaml`), HTTP API v2 with CorsConfiguration, single Python 3.14 Lambda router (`backend/app.py`), DynamoDB PAY_PER_REQUEST, Amplify Hosting for frontend (`VITE_API_URL` = execute-api URL), region `ap-south-1`.

## DynamoDB schema (Model B)
1. `HubsTable` (PK `hub_id`): hub_id, name, lat, lng, available_qty
2. `SheltersTable` (PK `shelter_id`): shelter_id, name, lat, lng, urgency (CRITICAL/HIGH/MEDIUM), needed_qty, reserved_qty, open_need (= needed_qty - reserved_qty), delivered_qty
3. `ClaimsTable` (PK `claim_id` = client UUID request_id for idempotency; GSI `ShelterStatusIndex` PK shelter_id, SK status): hub_id, shelter_id, volunteer_name, quantity, status (CLAIMED/IN_TRANSIT/DELIVERED/CANCELLED/EXPIRED), created_at, expires_at (90s lease while CLAIMED, removed on IN_TRANSIT)

## 7 routes (backend/app.py — already written)
1. `POST /admin/seed` — reset + seed H-1=20, H-2=15, H-3=25; S-1 need 10, S-2 need 25, S-3 need 15 (Hyderabad coords)
2. `GET /board` — lazily expire CLAIMED where expires_at <= now (atomic restock), return {hubs, shelters, claims, server_epoch}
3. `POST /claims` — 3-item TransactWriteItems (hub available_qty >= q; shelter open_need >= q; put claim attribute_not_exists), jittered retry on TransactionConflict, idempotent 200 on duplicate request_id, 409 with alternate_hubs / alternate_shelters
4. `PATCH /claims/{claim_id}/status` — CLAIMED->IN_TRANSIT (lease valid), IN_TRANSIT->DELIVERED (+delivered_qty), CLAIMED/IN_TRANSIT->CANCELLED (restock)
5. `POST /claims/{claim_id}/reroute` — move quantity to new_shelter_id atomically
6. `POST /hubs/{hub_id}/restock`
7. `PATCH /shelters/{shelter_id}` — update needed_qty, open_need = max(0, needed - reserved); if needed < reserved return reroute_required, affected_claims (via GSI), recommended_shelters (highest open_need, then shortest Haversine distance_km)

## Local dev (AWS account blocked)
- `backend/local_server.py`: ThreadingHTTPServer on :3000 wrapping app.py with moto `mock_aws`, CORS, auto-seed on startup. Uses a global lock because moto is not thread-safe -> local race test serializes requests (proves conditional checks, not true parallel contention; real DynamoDB handles that with the TransactionConflict retry).
- `backend/.venv` has boto3 + moto[dynamodb]. `requirements.txt` intentionally empty (Lambda's built-in boto3).
- Verified: moto 5.x returns CancellationReasons on TransactionCanceledException, so the 409 reason mapping works locally.
- `local_server.py` blocks its terminal: run it in the background (or a separate terminal) before hitting :3000.

## AWS status
- AWS India account 2375-3526-1265: Active in Account Resolution Center, but all services redirect to billing/signup/incomplete (UPI AutoPay stall; card saves drop after OTP).
- Support case 179744838700887 open (Account and billing -> Account Activation). Monitor passively, no duplicate cases.
- Plan: build 100% locally Dec 17–18. Deploy with `sam build && sam deploy --guided` once unblocked. Hard cutoff Dec 19 morning: if still blocked, new AWS account with Visa/Mastercard (no UPI), $0.01 budget alert, deploy there before Dec 20.

## Current state
- [x] app.py, local_server.py written; app.py has seed fields (open_need etc.)
- [x] template.yaml recreated as a file (was accidentally a directory) — verify `ls -la backend/template.yaml` shows `-rw-`
- [ ] 5-thread race test against :3000 — NOT yet run successfully
- [ ] frontend/ empty, Vite not scaffolded

## Known bugs to fix
- `reroute_claim`: old shelter's reserved_qty decreases but open_need is not recomputed. Fix: in the old-shelter update also set open_need = max(0, needed_qty - new reserved) (simplest: after the transaction succeeds, recompute and SET open_need on the old shelter with a condition on reserved_qty; or read needed_qty first and include it in the transaction with a condition that needed_qty is unchanged).
- `update_shelter`: read-then-write on reserved_qty is not atomic; add ConditionExpression `reserved_qty = :r` and retry on failure.

## Next steps (in order)
1. Start `python3 backend/local_server.py` in the background (venv active), run the 5-thread race (5 × POST /claims, H-1 -> S-2, quantity 10, fresh uuid request_id each). Expect 2× 200 CLAIMED, 3× 409 HUB_STOCK_EXHAUSTED; GET /board shows H-1 available_qty 0, S-2 reserved_qty 20, open_need 5.
2. Smoke-test every route: IN_TRANSIT, DELIVERED, CANCELLED (restock), lease expiry (temporarily LEASE_SECONDS=5), restock, shelter shrink -> reroute_required, reroute. Fix the two known bugs; re-run tests. Turn these into `backend/test_local.py`.
3. Scaffold `frontend/` with Vite + React (JS), `.env.local` VITE_API_URL=http://localhost:3000.
4. Build the UI: single `board` state polled every 4s from GET /board (no Redux, no optimistic UI); Coordinator/Volunteer role toggle; volunteer claim form (default qty = min(hub.available_qty, shelter.open_need)), start delivery, mark delivered, cancel; drift-free lease countdown from `expires_at - server_epoch` (anchor to local time at fetch); coordinator seed/reset, restock, edit needed_qty, reroute banner with 1-click reroute to recommended shelter; Concurrency Lab drawer firing 5 parallel POST /claims via Promise.all with crypto.randomUUID() and per-request performance.now() latency, showing 200/409 results and the 20 -> 10 -> 0 stock change. Clean, distinctive styling.
5. Verify in browser at http://localhost:5173 (no CORS errors), `npm run build` passes.
6. Then: README (problem, architecture diagram, concurrency proof, how to run), git commits, deployment once AWS is unblocked.
