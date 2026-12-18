# Demo video script (target 2:40, hard limit < 2:45)

Everything shown must be real and working (judging rules). Record on **prod**: https://main.diiviy83kuvb7.amplifyapp.com.

**Scenes are recorded separately and edited together.** Each row below is its own take; cut between them. There are no time jumps inside a scene.

## Before recording
1. **Warm up** (avoids cold starts on camera): sign in as `asha`, open the Concurrency Lab, run it once, close. Then **Reset demo board… → Confirm**.
2. Two Brave windows side by side, 1280 px wide each, zoom 90%. **Left:** `ravi` (volunteer). **Right:** `asha` (coordinator). Both headers show **LIVE PUSH**.
3. Architecture diagram: the Mermaid diagram from the README, rendered on GitHub (full-screen, zoomed).
4. AWS console tabs in ap-south-1 for the 2:08 shots: DynamoDB `blanket-run-prod-hubs` items, EventBridge Scheduler group `blanket-run-prod`, **CloudWatch dashboard** (needs Phase 5a, not built yet), Cognito user pool `blanket-run-prod` → Groups, CloudFormation stack `blanket-run` → Resources.
5. Hide bookmarks and notifications. Record 1080p.

## Script

| Time | Scene | Voice-over |
|---|---|---|
| **0:00–0:14** | Title card, then the login screen | "In a cold wave, relief hubs have a few hundred blankets and night shelters need them tonight. Volunteers coordinate over WhatsApp, and two of them often drive across the city for the same twenty blankets. One finds an empty shelf, and a shelter stays cold." |
| **0:14–0:22** | Both windows signed in; point at the role badges | "Blanket Run is one live board for volunteers, and for the coordinators who run hubs and shelters." |
| **0:22–0:36** | Left: suggested run S-1 CRITICAL from H-3, **Claim 10**. Right: the number updates within a second; dashed line on the map | "The form suggests the most urgent shelter and the nearest hub with stock. I claim ten. On the right, the coordinator's board updated instantly. That's a WebSocket push driven by DynamoDB Streams." |
| **0:36–0:44** | Left: lease bar counting down from 90; **Start delivery**; the line animates | "A claim is a ninety-second lease. Start the run in time or the blankets go back. Started: it's on the road." |
| **0:44–1:10** | Right: **Concurrency Lab → Reset board & fire 5 claims**. Point at 2 × 200, 3 × **409 HUB_STOCK_EXHAUSTED**, the **"Refused claims were offered: H-2 · 15 on shelf…"** chips, `20 → 10 → 0`, PASS | "Now the core guarantee. Five volunteers tap Claim at the same instant for ten blankets each, from a hub holding twenty. Each claim is one DynamoDB transaction with conditions: exactly two win, three get a 409. And a 409 isn't a dead end: they're offered the nearest hubs that still have stock. Stock goes 20, 10, 0, never negative." |
| **1:10–1:22** | Left: a claim made about 80 s earlier (during the Lab take), bar at "8 s to start delivery". It hits 0: pill turns **Expired**, stock restored in both windows | "If a volunteer claims and never starts, the lease runs out and the blankets go back. Every claim also gets an EventBridge Scheduler timer that does this even if nobody has the app open." |
| **1:22–1:30** | Left: Coordinator tools → **Reset demo board** → `HTTP 403 FORBIDDEN` | "Volunteers can press coordinator buttons, and the API refuses them. Roles come from Cognito and are enforced on the server." |
| **1:30–1:44** | Right: S-2 **Set need** 4 → orange **Reroute needed** banner → **Reroute to …** → banner clears; left updates | "A shelter fills up and needs fewer blankets than are on the way. The coordinator gets a reroute banner and moves the run to the shelter that needs it most, in one click, atomically." |
| **1:44–1:52** | Architecture diagram, full screen | "Under the hood: the React app is hosted on Amplify from GitHub. Every request goes through API Gateway with a Cognito token to Lambda and DynamoDB transactions, and a second API Gateway, for WebSockets, pushes changes back." |
| **1:52–2:22** | AWS console, about 6 s each: (1) **DynamoDB** `blanket-run-prod-hubs` items, H-1 `available_qty` 0; (2) **EventBridge Scheduler** group `blanket-run-prod` with a `claim-…` schedule; (3) **CloudWatch dashboard**: claims/min, 200 vs 409, conflict retries, cold starts, p95; (4) **Cognito** groups `coordinators` / `volunteers`; (5) **CloudFormation** stack `blanket-run` resources | "Here it is on AWS. The hub that went to zero. One Scheduler timer per claim. A CloudWatch dashboard of claims, refusals, conflict retries and cold starts. Cognito groups for roles. And the whole backend as one SAM template, deployed as dev and prod stacks." |
| **2:22–2:36** | Both windows, live board, then the closing card: **https://main.diiviy83kuvb7.amplifyapp.com** · **github.com/kshitij-RGB/blanket-run** · **"Built solo for Winter Hacks 2026"** | "Blanket Run: every blanket claimed once, delivered where it's needed most. The live app, the code and the measured race results are linked here." |

Total: 2:36.

## Notes for the edit
- Record the 1:10 scene so the lease ends on camera: make the claim during the Lab take, then roll. When the countdown hits 0 the app fetches the board and the server expires the lease on the spot. The Scheduler timer is the backstop for when nobody has the app open; don't claim it fired at that exact second.
- Only narrate retries or cold starts if the Lab shows them (Retries column, ❄ marks). Re-run after the warm-up if a ❄ distracts.
- The CloudWatch dashboard shot depends on Phase 5a. If it doesn't ship, swap in the Lambda `blanket-run-prod-broadcast` log line `"msg": "broadcast", "sent": 2`.
- After recording, **Reset demo board** so the live site starts clean.
