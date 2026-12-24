import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'
const browser = await chromium.launch({ channel:'msedge', headless:true })
try {
  const page = await browser.newPage({viewport: {width:1366,height:940}})
  page.setDefaultTimeout(8000)
  const base = 'http://127.0.0.1:' + (process.env.DEVFLOW_PORT || '18371')
  const other = []
  page.on('request', r => { if (new URL(r.url()).origin !== base) other.push(r.url()) })
  await page.goto(base + '/#model-review')
  await page.getByText('代码审查评测', {exact:true}).waitFor()
  assert.equal(await page.locator('.mlist button').count(),2)
  await page.getByText('stock.go',{exact:true}).first().click()
  await page.locator('.mcase').getByText('stock.go',{exact:true}).waitFor()
  await mkdir('test-results',{recursive:true})
  await page.screenshot({path:'test-results/model-review.png',fullPage:true})
  await page.getByText('查看全部样例').click()
  assert.equal(await page.locator('.mlist button').count(),20)
  await page.setViewportSize({width:390,height:850})
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  assert.deepEqual(other,[])
  console.log('PASS: historical results, 2 mismatches, 20 cases, mobile, no external requests')
} finally {
  await browser.close()
}
