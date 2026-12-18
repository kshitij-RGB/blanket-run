// Two browser windows, live push proof. Volunteer (ravi) and coordinator (asha) are signed in side by side.
// Each round one of them acts; we time how long until the OTHER window shows the change.
// While push is live the safety poll is 30 s, so sub-2 s updates can only come from the WebSocket.
// usage: STAGE=dev|prod node e2e/live.mjs [baseUrl]   (resets the board)
import { chromium } from 'playwright'
import { mkdirSync, readFileSync } from 'node:fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const STAGE = process.env.STAGE || 'dev'
const users = JSON.parse(readFileSync(new URL('../../scripts/.demo-users.json', import.meta.url)))[STAGE]
const SHOTS = new URL('./screenshots/', import.meta.url).pathname
mkdirSync(SHOTS, { recursive: true })
const LIMIT_MS = 2500

const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] }) // software WebGL for the map
async function session(username) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 } })
  const page = await ctx.newPage()
  await page.goto(BASE)
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(users[username].password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('.link-push').waitFor({ timeout: 20000 })
  return page
}

const leased = (page) => page.locator('.stat-leased .stat-value').textContent().then(Number)
const shelf = (page, hub) => page.locator('form.claim select').first().locator(`option[value="${hub}"]`).textContent()

async function waitChange(read, before, timeout = 15000) {
  const t = Date.now()
  while (Date.now() - t < timeout) {
    const now = await read()
    if (now !== before) return now
    await new Promise((r) => setTimeout(r, 25))
  }
  throw new Error(`no change within ${timeout} ms`)
}

const coord = await session('asha')
const vol = await session('ravi')
await coord.getByRole('button', { name: 'Reset demo board…' }).click()
await coord.getByRole('button', { name: /Confirm: clear all claims/ }).click()
await vol.waitForTimeout(2000)

const rows = []
for (let round = 1; round <= 3; round++) {
  // volunteer claims 1 blanket -> coordinator's "Leased" counter must move
  const before = await leased(coord)
  await vol.getByLabel('Quantity').fill('1')
  const t0 = Date.now()
  await vol.locator('form.claim button.btn-primary').click()
  await waitChange(() => leased(coord), before)
  rows.push({ round, action: 'volunteer claims 1', seenBy: 'coordinator', ms: Date.now() - t0 })

  // coordinator restocks H-2 -> volunteer's hub dropdown must change
  const shelfBefore = await shelf(vol, 'H-2')
  const t1 = Date.now()
  await coord.locator('.row', { hasText: 'H-2' }).getByRole('button', { name: 'Restock' }).click()
  await waitChange(() => shelf(vol, 'H-2'), shelfBefore)
  rows.push({ round, action: 'coordinator restocks H-2', seenBy: 'volunteer', ms: Date.now() - t1 })
  await vol.waitForTimeout(800)
}

// side-by-side screenshot of both windows right after an update
const [a, b] = await Promise.all([vol.screenshot(), coord.screenshot()])
const board = await (await browser.newContext({ viewport: { width: 2560, height: 860 } })).newPage()
await board.setContent(`<body style="margin:0;display:flex;background:#000">
  <img style="width:50%;border-right:4px solid #4fd1c5" src="data:image/png;base64,${a.toString('base64')}">
  <img style="width:50%" src="data:image/png;base64,${b.toString('base64')}"></body>`)
await board.screenshot({ path: `${SHOTS}13-live-two-windows.png` })
// fallback: a window whose WebSocket is blocked must say "Polling 4 s" and still catch up by polling
const ctx3 = await browser.newContext({ viewport: { width: 1280, height: 860 } })
await ctx3.routeWebSocket(/.*/, (ws) => ws.close())
const blocked = await ctx3.newPage()
await blocked.goto(BASE)
await blocked.getByLabel('Username').fill('meena')
await blocked.getByLabel('Password').fill(users.meena.password)
await blocked.getByRole('button', { name: 'Sign in' }).click()
await blocked.locator('.link-live', { hasText: 'Polling 4 s' }).waitFor({ timeout: 20000 })
const fbBefore = await leased(blocked)
const t2 = Date.now()
await vol.getByLabel('Quantity').fill('1')
await vol.locator('form.claim button.btn-primary').click()
await waitChange(() => leased(blocked), fbBefore)
const fallbackMs = Date.now() - t2
await browser.close()

console.log('round  action                     seen by       latency')
for (const r of rows) console.log(`${String(r.round).padStart(5)}  ${r.action.padEnd(26)} ${r.seenBy.padEnd(12)} ${String(r.ms).padStart(6)} ms`)
const worst = Math.max(...rows.map((r) => r.ms))
console.log(`fallback window (WebSocket blocked, shows "Polling 4 s") caught up in ${fallbackMs} ms`)
const ok = worst < LIMIT_MS && fallbackMs < 6000
console.log(`\nworst ${worst} ms (polling fallback is 4 s, safety poll 30 s)\n${ok ? 'PASS' : 'FAIL'}: every change reached the other window in < ${LIMIT_MS} ms; polling fallback < 6 s`)
process.exit(ok ? 0 : 1)
