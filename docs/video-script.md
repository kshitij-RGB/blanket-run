# Demo video script (2:40, hard limit < 2:45)

Everything shown must be real and working (judging rules). Record on **prod**: https://main.diiviy83kuvb7.amplifyapp.com.

**Scenes are recorded separately and edited together.** Each row below is its own take; cut between them. There are no time jumps inside a scene.

## Before recording
1. **Warm up** (avoids cold starts on camera): sign in as `asha`, open the Concurrency Lab, run it once, close. Then **Reset demo board… → Confirm**.
2. Two Brave windows side by side, 1280 px wide each, zoom 90%. **Left:** `ravi` (volunteer). **Right:** `asha` (coordinator). Both headers show **LIVE PUSH**.
3. Architecture diagram: the Mermaid diagram from the README, rendered on GitHub (full-screen, zoomed).
4. AWS console tabs in ap-south-1 for the 1:52 shots:
   - DynamoDB `blanket-run-prod-hubs` items
   - EventBridge Scheduler group `blanket-run-prod`
   - **CloudWatch** → Dashboards → `blanket-run-prod`, time range 1 h
   - **X-Ray** → Traces, filtered to `service("blanket-run-prod-api")`, with a trace that includes `CreateSchedule` open on its timeline
   - Cognito user pool `blanket-run-prod` → Groups
   - CloudFormation stack `blanket-run` → Resources
5. **Feed the dashboard:** run the Concurrency Lab 3–4 times at least 2 minutes before the console takes. EMF metrics arrive about a minute late.
6. Hide bookmarks and notifications. Record 1080p.

## Script

| Time | Scene | Voice-over |
|---|---|---|
| **0:00–0:14** | Title card, then the login screen | "In a cold wave, relief hubs have a few hundred blankets and night shelters need them tonight. Volunteers coordinate over WhatsApp, and two of them often drive across the city for the same twenty blankets. One finds an empty shelf, and a shelter stays cold." |
| **0:14–0:22** | Both windows signed in; point at the role badges | "Blanket Run is one live board for volunteers, and for the coordinators who run hubs and shelters." |
| **0:22–0:36** | Left: suggested run S-1 CRITICAL from H-3, route line under the form reads "2.8 km · 15 min by road"; **Claim 10**. Right: the number updates within a second; dashed line appears on the dark street map | "The form suggests the most urgent shelter and the nearest hub with stock, by road: Amazon Location says fifteen minutes' drive. I claim ten. On the right, the coordinator's map updated instantly. That's a WebSocket push driven by DynamoDB Streams." |
| **0:36–0:44** | Left: lease bar counting down from 90; **Start delivery**; the line animates | "A claim is a ninety-second lease. Start the run in time or the blankets go back. Started: it's on the road." |
| **0:44–1:10** | Right: **Concurrency Lab → Reset board & fire 5 claims**. Point at 2 × 200, 3 × **409 HUB_STOCK_EXHAUSTED**, the **"Refused claims were offered: H-2 · 15 on shelf · … km · … min"** chips, `20 → 10 → 0`, PASS | "Now the core guarantee. Five volunteers tap Claim at the same instant for ten blankets each, from a hub holding twenty. Each claim is one DynamoDB transaction with conditions: exactly two win, three get a 409. And a 409 isn't a dead end: they're offered the hubs that still have stock, with real drive times. Stock goes 20, 10, 0, never negative." |
| **1:10–1:22** | Left: a claim made about 80 s earlier (during the Lab take), bar at "8 s to start delivery". It hits 0: pill turns **Expired**, stock restored in both windows | "If a volunteer claims and never starts, the lease runs out and the blankets go back. Every claim also gets an EventBridge Scheduler timer that does this even if nobody has the app open." |
| **1:22–1:30** | Left: Coordinator tools → **Reset demo board** → `HTTP 403 FORBIDDEN` | "Volunteers can press coordinator buttons, and the API refuses them. Roles come from Cognito and are enforced on the server." |
| **1:30–1:44** | Right: S-2 **Set need** 4 → orange **Reroute needed** banner → **Reroute to …** → banner clears; left updates | "A shelter fills up and needs fewer blankets than are on the way. The coordinator gets a reroute banner and moves the run to the shelter that needs it most, in one click, atomically." |
| **1:44–1:52** | Architecture diagram, full screen | "Under the hood: the React app is hosted on Amplify from GitHub. Every request goes through API Gateway with a Cognito token to Lambda and DynamoDB transactions, and a second API Gateway, for WebSockets, pushes changes back." |
| **1:52–2:26** | AWS console, six shots of about 5–7 s: (1) **DynamoDB** `blanket-run-prod-hubs` items, H-1 `available_qty` 0; (2) **EventBridge Scheduler** group `blanket-run-prod` with a `claim-…` schedule; (3) **CloudWatch dashboard** `blanket-run-prod`: green 200s next to orange 409s, retries, cold starts, p95, concurrency line; (4) **X-Ray** trace of one `POST /claims`: `TransactWriteItems` then `CreateSchedule` on the timeline; (5) **Cognito** groups `coordinators` / `volunteers`; (6) **CloudFormation** stack `blanket-run` resources | "Here it is on AWS. The hub that went to zero. One Scheduler timer per claim. A CloudWatch dashboard, defined in the template, of claims, refusals, conflict retries and cold starts. X-Ray shows where a claim's time goes: a few milliseconds in the transaction, most of it creating the timer. Cognito groups for roles. And the whole backend as one SAM template, deployed as dev and prod stacks." |
| **2:26–2:40** | Both windows, live board, then the closing card: **https://main.diiviy83kuvb7.amplifyapp.com** · **github.com/kshitij-RGB/blanket-run** · **"Built solo for Winter Hacks 2026"** | "Blanket Run: every blanket claimed once, delivered where it's needed most. The live app, the code and the measured race results are linked here." |

Total: 2:40. (0:22 line is a few words longer; trim "by road" phrasing if it runs over.)

## Notes for the edit
- Record the 1:10 scene so the lease ends on camera: make the claim during the Lab take, then roll. When the countdown hits 0 the app fetches the board and the server expires the lease on the spot. The Scheduler timer is the backstop for when nobody has the app open; don't claim it fired at that exact second.
- Only narrate retries or cold starts if the Lab shows them (Retries column, ❄ marks). Re-run after the warm-up if a ❄ distracts.
- X-Ray voice-over: say "most of it creating the timer" only if the trace on screen shows `CreateSchedule` as the longest bar. That was true on dev (15 ms vs 69 ms). X-Ray samples requests, so pick a trace that has both calls.
- Drive times come from live traffic, so the numbers on screen may differ from the script. Read out whatever the app shows, never the script's numbers.
- The map's © AWS, HERE attribution must stay visible (bottom right of the map).
- After recording, **Reset demo board** so the live site starts clean, then rotate the prod demo passwords (CLAUDE.md checklist).
