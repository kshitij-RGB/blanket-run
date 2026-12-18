// Amazon Location map check: the real dark street map loads (no schematic fallback), tiles come back
// through the referer-restricted key, markers/labels/claim lines are drawn on top, road ETAs show in
// the claim form. Resets the board. usage: [STAGE=prod] node e2e/map.mjs [baseUrl]
import { chromium } from 'playwright'
import { mkdirSync, readFileSync } from 'node:fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const STAGE = process.env.STAGE || 'dev'
const users = JSON.parse(readFileSync(new URL('../../scripts/.demo-users.json', import.meta.url)))[STAGE]
const SHOTS = new URL('./screenshots/', import.meta.url).pathname
mkdirSync(SHOTS, { recursive: true })

const results = []
const problems = []
const check = (label, ok, detail = '') => {
  results.push(`${ok ? 'ok  ' : 'FAIL'} ${label}${ok ? '' : `  -> ${detail}`}`)
  if (!ok) problems.push(label)
}

// Headless Chromium needs the software WebGL renderer for MapLibre.
const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] })

async function session(username, viewport) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: viewport.width < 500 ? 2 : 1 })
  const page = await ctx.newPage()
  const tiles = { ok: 0, bad: 0 }
  page.on('response', (r) => {
    if (!r.url().includes('/v2/tiles/')) return
    if (r.ok()) tiles.ok++
    else tiles.bad++
  })
  page.on('console', (m) => m.type() === 'warning' && m.text().includes('Location map unavailable') && problems.push(`fallback: ${m.text()}`))
  page.on('pageerror', (e) => problems.push(`pageerror[${username}]: ${e.message}`))
  await page.goto(BASE)
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(users[username].password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.locator('.map-live .map-overlay').waitFor({ timeout: 25000 })
  await page.waitForLoadState('networkidle').catch(() => {})
  await page.waitForTimeout(1500)
  return { page, tiles }
}

const { page: asha, tiles } = await session('asha', { width: 1440, height: 960 })
await asha.getByRole('button', { name: 'Reset demo board…' }).click()
await asha.getByRole('button', { name: /Confirm: clear all claims/ }).click()
await asha.waitForTimeout(1500)

check('real map loaded (no schematic fallback)', (await asha.locator('.map-schematic').count()) === 0)
check('map canvas rendered (WebGL)', (await asha.locator('.map-live canvas.maplibregl-canvas').count()) === 1)
check(`map tiles served through the key (${tiles.ok} ok, ${tiles.bad} failed)`, tiles.ok > 0 && tiles.bad === 0)
check('6 markers on the map', (await asha.locator('.map-live .node').count()) === 6)
check('labels explicit ("on shelf", "needs")',
  (await asha.locator('.map-live .node-label', { hasText: 'on shelf' }).count()) === 3 &&
  (await asha.locator('.map-live .node-label', { hasText: 'needs' }).count()) === 3)
check('Amazon Location attribution shown', (await asha.locator('.maplibregl-ctrl-attrib').count()) === 1)
await asha.screenshot({ path: `${SHOTS}map-1-board.png` })

const { page: ravi } = await session('ravi', { width: 1440, height: 960 })
const route = await ravi.locator('.claim-trip').innerText()
check(`claim form shows road distance + ETA ("${route.trim()}")`, /\d+(\.\d)? km · \d+ min by road/.test(route))
await ravi.getByRole('button', { name: /^Claim \d+ blanket/ }).click()
await ravi.locator('.map-live .run-leased').waitFor({ timeout: 10000 })
check('claim line drawn on the real map', (await ravi.locator('.map-live .run-leased').count()) === 1)
await asha.locator('.map-live .run-leased').waitFor({ timeout: 10000 })
await asha.waitForTimeout(500)
await asha.screenshot({ path: `${SHOTS}map-2-claimed.png` })

const { page: mobile } = await session('ravi', { width: 390, height: 844 })
const overflow = await mobile.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
check('390 px: map fits, no horizontal overflow', !overflow)
await mobile.locator('.map-live').screenshot({ path: `${SHOTS}map-3-mobile.png` })

// Leave the board clean.
await asha.getByRole('button', { name: 'Reset demo board…' }).click()
await asha.getByRole('button', { name: /Confirm: clear all claims/ }).click()
await asha.waitForTimeout(800)

await browser.close()
console.log(results.join('\n'))
if (problems.length) {
  console.log('\nproblems:\n' + problems.join('\n'))
  process.exit(1)
}
console.log('\nPASS')
