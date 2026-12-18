# Blanket Run: a relief board where a blanket can never be promised twice

## The problem
In a cold wave, relief hubs hold a few hundred blankets and night shelters need them tonight. Volunteers coordinate in WhatsApp groups. Two volunteers read "20 on the shelf", both drive across the city for the same blankets, one finds an empty shelf, and a critical shelter waits another hour. The bug is a race condition, and people pay for it in the cold.

## Who it's for
Volunteers with a phone and a vehicle, and the coordinators who run relief hubs and night shelters for an NGO or city control room.

## What we built
One live board. A volunteer picks a run (the form suggests the most urgent shelter and the nearest hub with stock) and claims it. The claim either **atomically** takes the blankets from the hub and reserves the shelter's need, or is refused instantly with the nearest alternatives. A claim is a 90-second lease: start the run or the blankets go back automatically. Coordinators restock hubs, change a shelter's need and reroute runs already on the road with one click. Every window updates within a second. An in-app Concurrency Lab fires five simultaneous claims at a hub that can only satisfy two, and shows exactly two winners.

## Where AWS fits
- **DynamoDB `TransactWriteItems`** with conditions is the core: hub stock, shelter need and the claim change together or not at all. A conditional write can't oversell, however many requests arrive at once.
- **EventBridge Scheduler** creates a one-time schedule per claim; a **Lambda** expires abandoned leases even when nobody has the app open.
- **DynamoDB Streams → Lambda → API Gateway WebSocket** pushes "board changed" to every browser; data still flows only through the authenticated API.
- **Cognito** groups separate volunteers from coordinators; the **HTTP API's JWT authorizer** and Lambda enforce it (volunteers get a visible 403).
- **Amplify Hosting** builds the React app from GitHub; **SAM** defines the rest as code.

## Results on real AWS
Five parallel claims for 10 blankets from a hub of 20: always 2 × 200 and 3 × 409, never oversold, about 300 ms warm. Under heavier contention DynamoDB raised real TransactionConflicts, and jittered retries absorbed all of them. Live updates reach other windows in 0.2–0.8 s. Slow requests are reported as cold starts or retries from the API's own fields, not guessed.

## Honest notes
The design was planned before the Dec 17 kickoff; all code was written during the event, with Gemini for planning and Claude Code for building. The new account's Lambda concurrency limit (10) throttles 20-way bursts; the map is a schematic.
