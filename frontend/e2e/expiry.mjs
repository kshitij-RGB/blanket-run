// Lease expiry on screen: claim, leave it, and check the card flips to "Expired" right when the countdown ends.
// usage: STAGE=dev node e2e/expiry.mjs [baseUrl]   (~95 s)
import { chromium } from 'playwright'
import { readFileSync } from 'node:fs'

const BASE = process.argv[2] || 'http://127.0.0.1:5173'
const users = JSON.parse(readFileSync(new URL('../../scripts/.demo-users.json', import.meta.url)))[process.env.STAGE || 'dev']
const browser = await chromium.launch({ args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] }) // software WebGL for the map
const page = await (await browser.newContext({ viewport: { width: 1280, height: 860 } })).newPage()
await page.goto(BASE)
await page.getByLabel('Username').fill('arjun')
await page.getByLabel('Password').fill(users.arjun.password)
await page.getByRole('button', { name: 'Sign in' }).click()
await page.locator('form.claim').waitFor({ timeout: 20000 })
await page.getByLabel('Quantity').fill('1')
await page.locator('form.claim button.btn-primary').click()
const card = page.locator('.runs').first().locator('.run-card').first()
await card.locator('.lease').waitFor()
// wait until the countdown shows 0 s
await card.locator('.lease span', { hasText: /^0 s/ }).waitFor({ timeout: 100000 })
const t0 = Date.now()
await page.locator('.pill-expired').first().waitFor({ timeout: 10000 })
const ms = Date.now() - t0
await browser.close()
console.log(`card showed Expired ${ms} ms after the countdown reached 0`)
console.log(ms < 2000 ? 'PASS' : 'FAIL')
process.exit(ms < 2000 ? 0 : 1)
