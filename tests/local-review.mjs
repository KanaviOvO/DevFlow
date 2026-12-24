import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdir, readFile } from 'node:fs/promises'
const browser = await chromium.launch({channel:process.env.BROWSER_CHANNEL || 'msedge', headless:true})
const errors = []
const page = await browser.newPage({viewport:{width:1366,height:900},locale:'zh-CN'})
page.setDefaultTimeout(12000)
page.on('pageerror', e => errors.push(e.message))
const base = 'http://127.0.0.1:' + (process.env.DEVFLOW_PORT || 8011)
const button = name => page.getByRole('button',{name,exact:true})
const file = page.getByLabel('选择 Git 快照')
const upload = data => file.setInputFiles({name:'delta.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))})
const fixture = {format:'devflow.git-stat/v1',base:'9'.repeat(40),head:'a'.repeat(40),excluded:0,
 files:[{path:'migrations/008_reviews.sql',status:'A',added:65,deleted:0},
        {path:'service/workflow.py',status:'M',added:21,deleted:9},
        {path:'web/src/导入.tsx',status:'M',added:13,deleted:7}]}
await mkdir('test-results',{recursive:true})
try {
  await page.goto(base+'/#local-review')
  await upload(fixture)
  await page.getByText('migrations/008_reviews.sql').waitFor()
  await page.getByLabel('人工复核备注').fill('已准备回退方案，待预发演练。')
  await button('需跟进').click()
  await page.getByText(/未伴随测试文件变更/).click()
  await button('已核对').click()
  await page.getByLabel('筛选证据').fill('导入')
  await page.getByText('web/src/导入.tsx').waitFor()
  assert.equal(await page.getByText('service/workflow.py').count(),0)
  const done = page.waitForEvent('download')
  await button('导出复核记录').click()
  const dl = await done
  const actual = JSON.parse(await readFile(await dl.path(),'utf8'))
  assert.equal(actual.checks.database.state,'followup')
  assert.equal(actual.checks.without_tests.state,'checked')
  assert.equal(actual.tasks,undefined)
  await page.reload()
  await upload(actual)
  await page.getByText('migrations/008_reviews.sql').waitFor()
  assert.equal(await page.getByLabel('人工复核备注').inputValue(),'已准备回退方案，待预发演练。')
  await page.screenshot({path:'test-results/review-desktop.png'})
  await page.setViewportSize({width:390,height:844})
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  await page.screenshot({path:'test-results/review-mobile.png',fullPage:true})
  actual.snapshot.head='1'.repeat(40)
  await upload(actual)
  await page.getByRole('alert').filter({hasText:'不匹配'}).waitFor()
  assert.equal(await page.getByLabel('人工复核备注').inputValue(),'已准备回退方案，待预发演练。')
  assert.deepEqual(errors,[])
  console.log('PASS snapshot upload, evidence filter, decisions, export/reopen, stale recovery, mobile width')
} finally { await browser.close() }
