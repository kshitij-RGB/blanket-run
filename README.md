# Blanket Run

**A live relief board where a blanket can never be promised twice.**

Built solo for WeMakeDevs × AWS Winter Hacks (Dec 17–20, 2026). Live app: **https://main.diiviy83kuvb7.amplifyapp.com** (sign-in required; see [Demo logins](#demo-logins)).

## The problem

During a cold wave, relief hubs hold a few hundred blankets and night shelters need them tonight. Volunteers coordinate over WhatsApp groups and spreadsheets. Two volunteers read "20 on the shelf", both drive across the city for the same blankets, one finds an empty shelf, and a critical shelter stays cold for another hour.

Blanket Run replaces the group chat with one live board. A volunteer's claim **atomically** takes stock from a hub and reserves a shelter's need, or it is refused on the spot with the nearest alternatives. Unstarted claims expire after 90 seconds and the blankets go back automatically.

## Who it's for

- **Volunteers** with a phone and a vehicle: see what's on which shelf and who needs it, claim a run, start it, mark it delivered.
- **Relief coordinators** (NGO or municipal control room): restock hubs, change a shelter's need as people arrive or leave, and reroute runs already on the road when a shelter is suddenly covered.

The demo is seeded with three hubs and three night shelters in Hyderabad.

## What it does

| | |
|---|---|
| **No double-claims** | One DynamoDB transaction moves stock, reserves need and writes the claim, all or nothing. A losing claim gets **409** plus the nearest hubs with stock or the most urgent shelters in need, as one-tap chips. |
| **90 s lease** | A claim holds blankets for 90 seconds. An **EventBridge Scheduler** one-time schedule returns them if the run isn't started, even if nobody has the board open. |
| **Live board** | **DynamoDB Streams → Lambda → API Gateway WebSocket** push "board changed" to every window (0.2–0.8 s measured). If the socket drops, the app falls back to 4 s polling. |
| **Roles** | **Cognito** groups. Volunteers can press coordinator buttons and see the API refuse them (**403**); hiding buttons isn't security. |
| **Reroute** | Lower a shelter's need below what's committed and the coordinator gets a banner with one-click reroute to the shelter that needs it most. |
| **Real map, road ETAs** | A dark Hyderabad street map from **Amazon Location Service** (MapLibre) with hubs, shelters and live claim lines. Suggested hubs, 409 alternatives and reroute targets show **road distance and drive time** (e.g. "H-3 · 2.8 km · 15 min"), falling back to straight-line distance if routing is unavailable. |
| **Concurrency Lab** | In-app proof: resets the board, fires 5 parallel claims for 10 blankets from a hub holding 20, shows 2 × 200 / 3 × 409, stock 20 → 10 → 0, per-request retries and cold starts. |

## Architecture

```mermaid
flowchart LR
  subgraph Browser["React app (Amplify Hosting)"]
    UI[Board UI]
  end
  UI -- "sign in (SRP)" --> COG[Amazon Cognito<br/>coordinators / volunteers]
  UI -- "HTTPS + ID token" --> HTTP[API Gateway<br/>HTTP API + JWT authorizer]
  HTTP --> API[Lambda: api<br/>Python 3.14 router]
  API -- "TransactWriteItems<br/>conditional" --> DDB[(DynamoDB<br/>Hubs · Shelters · Claims)]
  API -- "one-time at() schedule<br/>per claim" --> SCH[EventBridge Scheduler]
  SCH -- "lease ends" --> EXP[Lambda: expire-claim]
  EXP -- "conditional release" --> DDB
  DDB -- "Streams (keys only)" --> BC[Lambda: broadcast]
  BC -- "@connections: board_changed" --> WS[API Gateway<br/>WebSocket API]
  WS -. "doorbell" .-> UI
  WS --> WSF[Lambda: ws] --> CONN[(DynamoDB<br/>connections, TTL)]
  API & EXP & BC -. "EMF metric lines,<br/>X-Ray traces" .-> OBS[CloudWatch dashboard<br/>+ AWS X-Ray]
  API -- "CalculateRouteMatrix<br/>(cached 15 min)" --> LOC[Amazon Location<br/>Routes + Maps]
  UI -- "map tiles<br/>(restricted API key)" --> LOC
```

Everything except the Amplify app is one SAM template ([`template.yaml`](template.yaml)), deployed twice: `blanket-run-dev` and `blanket-run` (prod).

**Why each service is there, what breaks without it, and what to look at in the console:** [docs/aws-usage.md](docs/aws-usage.md)

| AWS service | Role |
|---|---|
| Amazon DynamoDB | Hubs, Shelters, Claims; conditional `TransactWriteItems`; PITR on; Streams for live push |
| AWS Lambda | API router, lease expiry, stream broadcast, WebSocket connections |
| Amazon API Gateway | HTTP API with Cognito JWT authorizer and CORS locked to the site; WebSocket API for push |
| Amazon EventBridge Scheduler | One-time schedule per claim to expire unstarted leases |
| Amazon Cognito | Users, coordinator/volunteer groups, tokens |
| Amazon Location Service | Dark street map tiles (browser key: tiles only, our site only, expires Jan 15) and a road distance/ETA matrix for recommendations |
| Amazon CloudWatch + AWS X-Ray | Dashboard in the template from EMF metrics (claims/min, 200 vs 409, conflict retries, cold starts, p95 latency, concurrency vs limit); traces of every function and AWS call |
| AWS Amplify Hosting | Builds `frontend/` from this repo on every push |
| AWS SAM / CloudFormation | All backend infrastructure as code |

Plain-language design notes (each part: what, why, the rejected alternative, trade-offs): [docs/how-it-works.md](docs/how-it-works.md).

## Measured numbers

All from real AWS in `ap-south-1`, Dec 18. The scripts are in this repo, so you can reproduce them.

**Contention** (`scripts/race.py`: threads released together from a barrier, hitting the deployed API):

| Stack | Run | Result | Latency (p50 / max) | TransactionConflict retries |
|---|---|---|---|---|
| dev | 5 × claim 10 from a hub of 20 (cold) | 2 × 200, 3 × 409, stock 20 → 0 | 964 / 1264 ms | 0 |
| dev | 5 × claim 10 (warm) | 2 × 200, 3 × 409 | 322 / 337 ms | 0 |
| dev | 10 × claim 10 | 2 × 200, 8 × 409 | 339 / 1319 ms | 0 |
| dev | 20 × claim 1 | 20 × 200, stock 20 → 0 | 418 / 591 ms | **10, all absorbed** |
| prod | 5 × claim 10 (first run) | 2 × 200, 3 × 409 | 305 / 738 ms | 0 |
| prod | 5 × claim 10 (warm) | 2 × 200, 3 × 409 | 278 / 327 ms | 0 |
| prod | 10 × claim 2 | 10 × 200, stock 20 → 0 | 286 / 327 ms | **2, all absorbed** |
| prod | 10 × claim 2 (repeat) | 9 × 200, **1 × 503 throttled**, stock 20 → 2 | 236 / 736 ms | **4, all absorbed** |

No run ever oversold: hub stock never went below 0 and shelter reservations always matched the winning claims.

**Honest caveats**
- **Cold starts dominate slow requests.** The first request on a new Lambda instance takes about +0.5–1 s. Each `POST /claims` response says whether it hit a cold start (`cold_start`) and how many conflict retries it took (`retries`, also on 409s). The Concurrency Lab explains each run from those fields, so it never guesses. In our runs, slow 409s were cold starts, not retries.
- **Lambda concurrency limit = 10** (new-account default). With 20 simultaneous requests, some got **503 from API Gateway** (throttled before reaching our code), and one prod run of 10 got one 503 because dev, prod and the stream functions share that limit. No data is touched by a throttled request and it's safe to retry with the same `request_id`. Raising the quota fixes it; the 5-way demo fits.

**Lease expiry** (`scripts/smoke.py`, which never loads the board while waiting, so only the Scheduler can expire it): abandoned claims expired **20 s (dev) and 43 s (prod) after the 90 s lease ended**, measured by server time. EventBridge Scheduler is not to-the-second, so the app also fetches the board the moment a lease runs out, and `GET /board` expires overdue leases on the spot. On screen, expiry is exact; the Scheduler guarantees it happens even if no one has the app open.

**Live push** (`frontend/e2e/live.mjs`, two browsers on the Amplify site): a change in one window appeared in the other in **232–804 ms** over 6 rounds. A third window with WebSockets blocked showed "Polling 4 s" and still caught up.

**Where a claim's time goes** (AWS X-Ray, warm `POST /claims` on dev): 100 ms in Lambda, of which DynamoDB `TransactWriteItems` **15 ms** and EventBridge Scheduler `CreateSchedule` **69 ms**. The lease timer, not the transaction, is most of the cost. Tracing added about 60 ms to cold-start init (median 208 → 266 ms, small sample) and nothing measurable warm.

**Road distance vs straight line** (Amazon Location `CalculateRouteMatrix`, car, departing now, measured on dev around 7 PM IST on Dec 18; ETAs vary with traffic): H-3 → S-1 is 2.8 km / 15 min by road, H-1 → S-1 5.0 km / 22 min, S-2 → S-1 12.8 km / 46 min. One matrix call (15 trips) is cached for 15 minutes, so polls and pushes never call Location.

**Tests**: 65 backend unit tests (moto) with a bookkeeping check after every test (stock conserved, reservations match claims, `open_need = max(0, needed − reserved)`); a 22-check browser e2e (Playwright) that passes against both localhost/dev and the live Amplify URL with the real map; a map check (`e2e/map.mjs`: map loads through the key, markers, claim line, road ETA, 390 px); `scripts/smoke.py` covers every route on a deployed stack.

## Run it

Prerequisites: AWS CLI v2, AWS SAM CLI, Python 3.14, Node 22+, an AWS account (`aws configure`).

```bash
# backend tests
cd backend && python3.14 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests && cd ..

# deploy a stack (dev or prod) and create demo users
sam build && sam deploy --config-env dev
backend/.venv/bin/python scripts/seed_users.py dev     # passwords -> scripts/.demo-users.json (gitignored)

# frontend against that stack
backend/.venv/bin/python scripts/frontend_env.py dev   # writes frontend/.env.local
cd frontend && npm ci && npm run dev                   # http://localhost:5173

# proofs against the deployed stack
backend/.venv/bin/python scripts/race.py dev           # 5 parallel claims; --n 10 --quantity 2 for contention
backend/.venv/bin/python scripts/smoke.py dev          # every route + Scheduler expiry (~2 min)
cd frontend && npm run e2e:setup && npm run e2e        # browser e2e (resets the board)
E2E_SCRIPT=live.mjs npm run e2e                        # two-window live push proof
```

**Hosting:** create the Amplify app once in the console from this GitHub repo (monorepo root `frontend`; the build spec is [`amplify.yml`](amplify.yml)), then run `scripts/amplify_setup.sh` to set the prod API/Cognito/WebSocket env vars and build. Prod CORS is locked to the Amplify URL in `samconfig.toml`.

**Teardown:** `scripts/teardown.sh dev|prod|all` deletes the stacks (asks first). Delete the Amplify app in its console.

## Demo logins

Accounts are created by coordinators; there is no self sign-up.

| Username | Role |
|---|---|
| `asha` | Coordinator |
| `ravi`, `meena`, `arjun`, `farah`, `vikram` | Volunteers |

**Prod passwords are available on request** (contact via the hackathon submission). They are never committed. To run your own copy, deploy a stack and run `scripts/seed_users.py`, which generates passwords locally.

## Repo map

```
template.yaml            all backend infrastructure (SAM)
backend/src/             Lambda code: app.py (router), relief.py (transactions), expiry.py (Scheduler),
                         expire_handler.py, broadcast.py + ws_handler.py (live push), routes.py (Location),
                         metrics.py (EMF) + tracing.py (X-Ray), db.py, web.py
backend/layers/xray/     X-Ray SDK layer (Makefile build)
backend/tests/           moto unit tests
frontend/                React + Vite app; e2e/ has the Playwright checks
scripts/                 race.py, smoke.py, seed_users.py, frontend_env.py, amplify_setup.sh, teardown.sh
docs/                    aws-usage.md, how-it-works.md, writeup.md, video-script.md
```

## AI tools and disclosure

- **Gemini** was used for planning: problem framing, architecture options and the phase plan.
- **Claude Code** was used for building: writing code, tests and infrastructure, running the deployments and verification, and drafting docs. Every number above comes from a script run against real AWS, not from the model.
- **Disclosure:** the design (data model, API and the transaction approach) was planned before the Dec 17 kickoff. I designed the architecture and data model and built it during the event with Claude Code as my coding assistant, reviewing and testing every change. The commit history (Dec 17–20, 2026) shows the build step by step.
