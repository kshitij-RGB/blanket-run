# Blanket Run: a relief board where a blanket can never be promised twice

**Live:** https://main.diiviy83kuvb7.amplifyapp.com · **Code:** https://github.com/kshitij-RGB/blanket-run

Built on the Blanket Run idea from the Winter Hacks example list.

## The problem
In a cold wave, relief hubs hold a few hundred blankets and night shelters need them tonight. On WhatsApp, two volunteers read "20 on the shelf", both drive across the city for the same blankets, one finds an empty shelf, and a critical shelter waits another hour. It's a race condition paid for in the cold.

## Who it's for
Volunteers with a phone and a vehicle, and the coordinators who run hubs and night shelters for an NGO or city control room.

## What I built
One live board. The claim form suggests the most urgent shelter and the nearest hub with stock. A claim either **atomically** takes the blankets and reserves the shelter's need, or is refused instantly with the nearest alternatives. A claim is a 90-second lease: start the run or the blankets go back. Coordinators restock, edit need and reroute runs in one click. Every window updates within a second. An in-app Concurrency Lab fires five simultaneous claims at a hub that can satisfy two, and shows exactly two winners.

## Where AWS fits
- **DynamoDB `TransactWriteItems`** with conditions: stock, need and the claim change together or not at all, so nothing oversells.
- **EventBridge Scheduler** sets a one-time timer per claim; a **Lambda** expires abandoned leases even when nobody has the app open.
- **DynamoDB Streams → Lambda → API Gateway WebSocket** pushes "board changed" to every browser; data flows only through the authenticated API.
- **Cognito** groups plus the **HTTP API JWT authorizer**: volunteers who try coordinator actions get a visible 403.
- **Amplify Hosting** builds the React app from GitHub; **SAM** defines everything else as code.

## Results on real AWS
Five parallel claims for 10 blankets from a hub of 20: always 2 × 200 and 3 × 409, never oversold, about 300 ms warm. Under heavier contention DynamoDB raised real TransactionConflicts; jittered retries absorbed all of them. Live updates reach other windows in 0.2–0.8 s.

## What's next
SMS claims for volunteers without mobile data, and a real road map with ETAs.

## Honest notes
I designed it before the Dec 17 kickoff and wrote all the code during the event, using Gemini for planning and Claude Code for building. The new account's Lambda concurrency limit (10) throttles 20-way bursts. The map is a schematic.
