export default function Explainer() {
  return (
    <section className="panel explainer">
      <h2>Why no double-claims</h2>
      <ol>
        <li>
          <b>Atomic transaction.</b> One DynamoDB transaction takes stock from the hub, reserves the shelter's need and
          records the claim, only if there is enough of both. Otherwise nothing changes and you get a 409 with alternatives.
        </li>
        <li>
          <b>90 s lease.</b> A claim holds the blankets for 90 seconds. Start delivery in time or they go back.
        </li>
        <li>
          <b>Auto-expiry.</b> Every claim gets a one-time EventBridge Scheduler timer. If nobody starts the run, a Lambda
          returns the blankets to the hub, even if no one has the board open.
        </li>
      </ol>
    </section>
  )
}
