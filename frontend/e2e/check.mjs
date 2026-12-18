// Browser e2e against a running dev server (default http://127.0.0.1:5173) and the dev API.
// Resets the board. Uses demo logins from scripts/.demo-users.json. Screenshots -> e2e/screenshots/.
// usage: node e2e/check.mjs [baseUrl]
import { chromium } from 'playwright'
import { mkdirSync, readFileSync } from 'node:fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const STAGE = process.env.STAGE || 'dev'
const users = JSON.parse(readFileSync(new URL('../../scripts/.demo-users.json', import.meta.url)))[STAGE]
const SHOTS = new URL('./screenshots/', import.meta.url).pathname
mkdirSync(SHOTS, { recursive: true })

const problems = []
let staleView = false
const results = []
const check = (label, ok, detail = '') => {
  results.push(`${ok ? 'ok  ' : 'FAIL'} ${label}${ok ? '' : `  -> ${detail}`}`)
  if (!ok) problems.push(label)
}

// Diagnostics: how long each login takes to show a ready map, and what to dump if a step crashes.
const mapReady = []
const pages = []
process.on('uncaughtException', async (err) => {
  console.log(results.join('\n'))
  console.log(`\nCRASH after "${results.at(-1) || 'start'}": ${String(err.message).split('\n')[0]}`)
  console.log('map ready (ms):', JSON.stringify(mapReady))
  for (const [i, pg] of pages.entries()) await pg.screenshot({ path: `${SHOTS}crash-${i}.png`, fullPage: true }).catch(() => {})
  console.log(`screenshots: ${SHOTS}crash-*.png`)
  process.exit(1)
})

const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] }) // software WebGL for the map

async function session(username, viewport = { width: 1440, height: 960 }) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: viewport.width < 500 ? 2 : 1 })
  const page = await ctx.newPage()
  pages.push(page)
  // Expected refusals (409 contention, 403 role check) are logged by the browser as resource errors.
  const expected = /status of (409|403) \(\)|net::ERR_FAILED/
  page.on('console', (m) => m.type() === 'error' && !expected.test(m.text()) && problems.push(`console[${username}]: ${m.text()}`))
  page.on('pageerror', (e) => problems.push(`pageerror[${username}]: ${e.message}`))
  // ERR_ABORTED = the browser cancelled an in-flight poll on reload; ERR_FAILED on /board = our simulated stale view.
  page.on('requestfailed', (r) => {
    const err = r.failure()?.errorText || ''
    if (err.includes('ERR_ABORTED') || (staleView && r.url().endsWith('/board'))) return
    problems.push(`requestfailed[${username}]: ${r.url()} ${err}`)
  })
  await page.goto(BASE)
  const t0 = Date.now()
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(users[username].password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('.map svg').waitFor({ timeout: 20000 })
  mapReady.push([username, Date.now() - t0, (await page.locator('.map-live').count()) ? 'live' : 'schematic'])
  return page
}
const shot = (page, name) => page.screenshot({ path: `${SHOTS}${name}.png`, fullPage: true })
const waitText = (page, text, timeout = 12000) => page.getByText(text, { exact: false }).first().waitFor({ timeout })

// ---- login screen
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 960 } })
  const page = await ctx.newPage()
  await page.goto(BASE)
  await page.getByLabel('Username').waitFor()
  await shot(page, '01-login')
  await page.getByLabel('Username').fill('ravi')
  await page.getByLabel('Password').fill('wrong-password-1A')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await waitText(page, 'Wrong username or password')
  check('bad password rejected by Cognito', true)
  await ctx.close()
}

// ---- coordinator resets the board (two-step)
const coord = await session('asha')
await coord.getByRole('button', { name: 'Reset demo board…' }).click()
await coord.getByRole('button', { name: /Confirm: clear all claims/ }).click()
await waitText(coord, 'Demo board reset')
check('coordinator two-step reset', true)

// ---- volunteer claim flow
const ravi = await session('ravi')
const claimBtn = ravi.locator('form.claim button.btn-primary')
const sel = ravi.locator('form.claim select')
check('suggested run: CRITICAL S-1 from nearest stocked hub H-3, qty 10',
  (await sel.nth(1).inputValue()) === 'S-1' && (await sel.nth(0).inputValue()) === 'H-3' &&
  (await ravi.getByLabel('Quantity').inputValue()) === '10' && !(await claimBtn.isDisabled()))
const hubOptions = await ravi.locator('form.claim select').first().locator('option').allTextContents()
check('hub dropdown shows "H-3 · 25 on shelf"', hubOptions.includes('H-3 · 25 on shelf'), hubOptions.join(' | '))
await shot(ravi, '02-volunteer-empty')

await ravi.locator('form.claim select').nth(0).selectOption('H-1')
await ravi.locator('form.claim select').nth(1).selectOption('S-2')
check('default qty = min(stock 20, need 25) = 20', (await ravi.getByLabel('Quantity').inputValue()) === '20')
await ravi.getByLabel('Quantity').fill('0')
check('disabled button explains why', (await claimBtn.isDisabled()) &&
  (await ravi.locator('form.claim .why-disabled').textContent()).includes('Enter at least 1'))
await ravi.getByLabel('Quantity').fill('30')
check('over-stock qty disabled with reason', (await ravi.locator('form.claim .why-disabled').textContent()).includes("Only 20 on H-1"))
await ravi.getByLabel('Quantity').fill('10')
await claimBtn.click()
await waitText(ravi, 'Claimed 10 from H-1 for S-2')
await waitText(ravi, 's to start delivery')
await ravi.waitForTimeout(1500)
const left = await ravi.locator('.lease span').first().textContent()
check('lease countdown runs (<= 90 s)', /^\d+ s/.test(left) && parseInt(left) <= 90 && parseInt(left) >= 80, left)
await shot(ravi, '03-volunteer-claimed')

// ---- 409 with alternatives: meena empties H-1 while ravi's form still shows the old stock.
// Live push would update ravi's form within ~0.5 s, so simulate a stale view (e.g. a dropped connection)
// by failing ravi's GET /board refreshes during this step.
const meena = await session('meena')
staleView = true
await ravi.route('**/board', (route) => route.abort('failed'))
await ravi.locator('form.claim select').nth(0).selectOption('H-1')
await ravi.locator('form.claim select').nth(1).selectOption('S-1')
await ravi.getByLabel('Quantity').fill('10')
await meena.locator('form.claim select').nth(0).selectOption('H-1')
await meena.locator('form.claim select').nth(1).selectOption('S-3')
await meena.getByLabel('Quantity').fill('10')
await meena.locator('form.claim button.btn-primary').click()
await waitText(meena, 'Claimed 10 from H-1')
await claimBtn.click()
await waitText(ravi, 'HUB_STOCK_EXHAUSTED')
const chips = await ravi.locator('.refusal .chip').allTextContents()
check('409 shows alternate hub chips', chips.length > 0 && chips[0].includes('on shelf'), chips.join(' | '))
await ravi.unroute('**/board')
staleView = false
await shot(ravi, '04-volunteer-409-alternatives')
await ravi.locator('.refusal .chip').first().click()
check('chip switches hub selection', (await ravi.locator('form.claim select').nth(0).inputValue()) !== 'H-1')
await ravi.reload()
await ravi.locator('.map svg').waitFor()
check('suggestion never defaults to an empty hub', (await sel.nth(0).inputValue()) !== 'H-1')

check('map labels are explicit ("on shelf", "needs")', (await ravi.locator('.node-label', { hasText: 'on shelf' }).count()) >= 2 &&
  (await ravi.locator('.node-label', { hasText: 'needs' }).count()) >= 1)

// ---- start delivery
await ravi.locator('.run-card', { hasText: 'S-2' }).getByRole('button', { name: 'Start delivery' }).click()
await waitText(ravi, 'Delivery started')
await ravi.waitForSelector('.run-road line')
check('in-transit line drawn on map', (await ravi.locator('.run-road').count()) === 1)
await shot(ravi, '05-volunteer-in-transit')

// ---- volunteer blocked from coordinator actions (server 403)
await ravi.getByRole('button', { name: 'Reset demo board' }).click()
await ravi.locator('.locked-result').waitFor()
const denied = await ravi.locator('.locked-result').textContent()
check('volunteer reset -> HTTP 403 shown', denied.includes('HTTP 403') && denied.includes('FORBIDDEN'), denied)
await ravi.locator('.locked').scrollIntoViewIfNeeded()
await shot(ravi, '06-volunteer-403')

// ---- coordinator: shrink S-2 -> reroute banner -> one-click reroute
await coord.reload()
await coord.locator('.map svg').waitFor()
await coord.getByLabel('S-2 needed blankets').fill('4')
await coord.locator('.row', { hasText: 'S-2' }).getByRole('button', { name: 'Set need' }).click()
await coord.locator('.reroute').waitFor()
await shot(coord, '07-coordinator-reroute-banner')
await coord.locator('.reroute').getByRole('button', { name: /Reroute to/ }).first().click()
await waitText(coord, 'Rerouted 10')
await coord.locator('.reroute').waitFor({ state: 'detached', timeout: 10000 })
check('reroute resolves the banner', true)
await shot(coord, '08-coordinator-after-reroute')

// ---- Concurrency Lab (re-seeds first)
await coord.getByRole('button', { name: 'Concurrency Lab' }).click()
await coord.getByRole('button', { name: /Reset board & fire 5 claims/ }).click()
await coord.locator('.verdict').waitFor({ timeout: 30000 })
const verdict = await coord.locator('.verdict').textContent()
const chain = await coord.locator('.chain').textContent()
check('lab PASS (2 x 200 / 3 x 409)', verdict.startsWith('PASS'), verdict)
check('lab stock chain 20 → 10 → 0', chain.includes('20 → 10 → 0') && chain.includes('now 0'), chain)
check('lab shows the alternatives offered to refused claims', (await coord.locator('.lab-alts .chip').count()) >= 1)
check('lab shows Retries column + latency note', (await coord.locator('.lab-table th', { hasText: 'Retries' }).count()) === 1 &&
  (await coord.locator('.lab-note').textContent()).length > 20)
console.log('lab note:', await coord.locator('.lab-note').textContent())
await coord.screenshot({ path: `${SHOTS}09-concurrency-lab.png` })

// ---- volunteer lab is coordinator-only
await ravi.getByRole('button', { name: 'Concurrency Lab' }).click()
check('volunteer cannot run lab', (await ravi.getByText('Coordinator login needed').count()) === 1)
await ravi.keyboard.press('Escape')

// ---- mobile 390 px
for (const [name, who] of [['10-mobile-volunteer', 'farah'], ['11-mobile-coordinator', 'asha']]) {
  const page = await session(who, { width: 390, height: 844 })
  await page.waitForTimeout(800)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  check(`${name}: no horizontal overflow at 390 px`, overflow <= 0, `${overflow}px`)
  await shot(page, name)
  if (who === 'asha') {
    await page.getByRole('button', { name: 'Concurrency Lab' }).click()
    await page.waitForTimeout(400)
    await page.screenshot({ path: `${SHOTS}12-mobile-lab.png` })
  }
}

await browser.close()
console.log(results.join('\n'))
console.log('\nmap ready (ms):', JSON.stringify(mapReady))
const extra = problems.filter((p) => !results.some((r) => r.includes(p)))
if (extra.length) console.log('\nproblems:\n' + extra.join('\n'))
console.log(problems.length ? `\nFAIL (${problems.length})` : '\nPASS')
process.exit(problems.length ? 1 : 0)
