# Demo video script (target 2:40, hard limit < 3:00)

Everything shown must be real and working (judging rules). Record on **prod**: https://main.diiviy83kuvb7.amplifyapp.com.

## Before recording
1. **Warm up** (avoids cold starts on camera): sign in as `asha`, open Concurrency Lab, run it once, close. Then click **Reset demo board… → Confirm**.
2. Two Brave windows side by side, 1280 px wide each, zoom 90%:
   - **Left:** `ravi` (volunteer). **Right:** `asha` (coordinator). Both headers show **LIVE PUSH**.
   - A third, hidden window as `meena` (volunteer) for the 409 shot.
3. AWS console tabs pre-opened in ap-south-1 (see 1:58–2:28): DynamoDB `blanket-run-prod-hubs` items, EventBridge Scheduler group `blanket-run-prod`, Lambda `blanket-run-prod-broadcast` logs, API Gateway `blanket-run-prod` routes, Cognito users/groups, Amplify app, CloudFormation stack `blanket-run`.
4. Left window: DevTools → Network request blocking, add pattern `*/board`, **unticked** (used at 0:48).
5. Hide bookmarks and notifications. Record 1080p.

## Script

| Time | Screen | Voice-over |
|---|---|---|
| **0:00–0:14** | Title card, then the login screen | "In a cold wave, relief hubs have a few hundred blankets and night shelters need them tonight. Volunteers coordinate over WhatsApp, and two of them often drive across the city for the same twenty blankets. One finds an empty shelf, and a shelter stays cold." |
| **0:14–0:22** | Both windows signed in, point at the role badges | "Blanket Run is one live board for volunteers, and for the coordinators who run hubs and shelters." |
| **0:22–0:36** | Left: suggested run S-1 CRITICAL from H-3, **Claim 10**. Right: the number updates within a second; dashed line on the map | "The form suggests the most urgent shelter and the nearest hub with stock. I claim ten. On the right, the coordinator's board updated instantly. That's a WebSocket push from DynamoDB Streams, not polling." |
| **0:36–0:46** | Left: lease bar counting down from 90; click **Start delivery**; line turns animated | "A claim is a ninety-second lease. Start the run in time, or the blankets go back. Started: it's on the road." |
| **0:46–1:02** | Left: tick the `*/board` block (stale screen, like bad signal); choose H-1 → S-2, 10. Hidden `meena` window: claim 20 from H-1. Left: **Claim** → red **409 HUB_STOCK_EXHAUSTED** and chips; untick the block, click a chip | "Now a stale screen, like a phone on bad signal. Someone else just emptied H-1, and I don't know it. I tap Claim and the server refuses: a 409, with the nearest hubs that still have stock. One tap and I'm on the next best option. Nobody drives to an empty shelf." |
| **1:02–1:24** | Right: **Concurrency Lab → Reset board & fire 5 claims**. Point at 2 × 200, 3 × 409, `20 → 10 → 0`, Retries column, PASS | "The core guarantee. Five volunteers tap Claim at the same instant for ten blankets each, from a hub holding twenty. One DynamoDB transaction per claim, with conditions: exactly two win, three are refused, stock goes 20, 10, 0. Never negative. The retries column shows any real DynamoDB contention." |
| **1:24–1:36** | Left: a claim left unstarted, bar at "5 s to start delivery" (make the claim ~85 s earlier, during the Lab shot). Watch it hit 0: pill turns **Expired**, stock restored on both windows. Then cut to the Scheduler console (2:00) for the timer | "If a volunteer claims and never starts, the lease runs out and the blankets go back. Every claim also gets an EventBridge Scheduler timer that fires a Lambda to do this even if nobody has the app open." |
| **1:36–1:44** | Left: Coordinator tools card → **Reset demo board** → `HTTP 403 FORBIDDEN` | "Volunteers can press coordinator buttons, and the API refuses them. Roles come from Cognito and are enforced on the server, not by hiding buttons." |
| **1:44–1:58** | Right: S-2 **Set need** 4 → orange **Reroute needed** banner → **Reroute to …** → banner clears; left updates | "A shelter fills up and needs fewer blankets than are on the way. The coordinator gets a reroute banner and moves the run to the shelter that needs it most, in one click, atomically." |
| **1:58–2:28** | AWS console, about 4 s each: (1) **DynamoDB** `blanket-run-prod-hubs` items, H-1 `available_qty` 0; (2) **EventBridge Scheduler** group `blanket-run-prod` with a `claim-…` schedule; (3) **Lambda** `blanket-run-prod-broadcast` log `"msg": "broadcast", "sent": 2`; (4) **API Gateway** HTTP API routes with the JWT authorizer, and the WebSocket API `blanket-run-prod-live`; (5) **Cognito** users and the coordinators/volunteers groups; (6) **Amplify** app with a green build from GitHub `main`; (7) **CloudFormation** stack `blanket-run` resources | "All of it is serverless on AWS: DynamoDB transactions and Streams, EventBridge Scheduler, Lambda, API Gateway for HTTP and WebSockets, Cognito for roles, and Amplify hosting from GitHub. The backend is one SAM template, deployed as separate dev and prod stacks." |
| **2:28–2:40** | Both windows, live board; end card with the repo URL | "Blanket Run: every blanket claimed once, delivered where it's needed most. The code, the tests and the measured race results are on GitHub." |

## Notes for the edit
- For 1:24, claim during the Lab segment so the lease ends on camera; no time jump needed. When the countdown hits 0 the app fetches the board and the server expires the lease on the spot. The Scheduler timer is the backstop for when nobody has the app open; say that, don't claim the Scheduler fired at that exact second.
- If a Lab run shows a cold-start ❄, that's real; keep it or re-run after the warm-up. Don't narrate "retries" unless the Retries column shows a non-zero value.
- After recording, run **Reset demo board** so the live site starts clean.
