# Blanket Run: a relief board where a blanket can never be promised twice

**Live:** https://main.diiviy83kuvb7.amplifyapp.com · **Code:** https://github.com/kshitij-RGB/blanket-run

Built on the Blanket Run idea from the Winter Hacks example list.

## The problem
In a cold wave, hubs hold scarce blankets that night shelters need tonight. On WhatsApp, two volunteers read "20 on the shelf", both drive for the same blankets, one finds an empty shelf, and a critical shelter waits. It's a race condition paid for in the cold.

## Who it's for
Volunteers with a phone and a vehicle, and coordinators running hubs and shelters.

## What I built
One live board. The claim form suggests the most urgent shelter and the nearest hub with stock. A claim either **atomically** takes the blankets and reserves the shelter's need, or is refused instantly with the nearest alternatives. A claim is a 90-second lease: start the run or the blankets go back. Coordinators restock, edit need and reroute. An in-app Concurrency Lab fires five simultaneous claims at a hub that can satisfy two: exactly two win.

## Where AWS fits
- **DynamoDB `TransactWriteItems`**: stock, need and the claim change together or not at all, so nothing oversells.
- **EventBridge Scheduler** sets a one-time timer per claim; a **Lambda** expires abandoned leases, app open or not.
- **DynamoDB Streams → Lambda → API Gateway WebSocket** pushes "board changed"; data stays behind the authenticated API.
- **Cognito** groups and an **HTTP API JWT authorizer**: volunteers get a visible 403 on coordinator actions.
- **Amazon Location**: street map; road distance and ETA for suggested hubs and reroutes.
- **CloudWatch** dashboard (claims, 409s, retries, p95) and **X-Ray** traces show it working.
- **Amplify Hosting** builds the React app from GitHub; **SAM** defines everything else as code.

## Results on real AWS
Five parallel claims for 10 blankets from a hub of 20: always 2 × 200 and 3 × 409, never oversold, ~300 ms warm. DynamoDB TransactionConflicts under contention were all absorbed by jittered retries. Live updates reach other windows in 0.2–0.8 s.

## What's next
SMS claims for volunteers without mobile data.

## Honest notes
I planned the design before the Dec 17 kickoff, using Gemini. I designed the architecture and data model and built it during the event with Claude Code as my coding assistant, reviewing and testing every change. The new account's 10-concurrency Lambda limit throttles 20-way bursts.
