import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { mkdir } from 'node:fs/promises'

await mkdir('test-results', { recursive: true })
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || 'msedge',
  headless: true,
})
const errors = []
const page = await browser.newPage({ viewport: { width: 1366, height: 900 }, locale: 'zh-CN' })
page.setDefaultTimeout(16000)
page.on('pageerror', (e) => errors.push(e.message))
page.on('dialog', (d) => d.accept())
const button = (name) => page.getByRole('button', { name, exact: true })
const click = (name) => button(name).click()
const shot = (name) => page.screenshot({ path: 'test-results/' + name + '.png', animations: 'disabled' })
const mobile = async (name) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await shot(name + '-mobile')
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await page.setViewportSize({ width: 1366, height: 900 })
}
const flow = 'http://127.0.0.1:' + (process.env.DEVFLOW_PORT || 8011)
try {
  await page.goto(flow)
  await page.locator('.landing').waitFor()
  await shot('devflow')
  await mobile('devflow')
  await click('新建对话')
  await page
    .locator('.threads .current')
    .getByText(/新会话/)
    .waitFor()
  await page.locator('.landing').waitFor()
  await page.getByLabel('输入问题').fill('分析 PR #8 的改动与合入风险')
  await click('发送')
  await button('有帮助').waitFor({ timeout: 60000 })
  assert.equal(await page.locator('.answer [role=alert]').count(), 0)
  const sourceCount = await page.locator('.sources').count()
  if (sourceCount) await page.locator('.sources summary').first().click()
  await shot('chat')
  await click('有帮助')
  await page.getByText('反馈已记录').waitFor()
  await page.reload()
  await page.getByText('反馈已记录').waitFor()
  assert.equal(await page.locator('.sources').count(), sourceCount)
  console.log('PASS chat, feedback, reload; citation groups:', sourceCount)
  assert.ok(sourceCount > 0)
  await click('多智能体评审')
  await page.getByLabel('输入问题').fill('请审查 PR #8、Issue #1 和 CI，判断能不能合并。')
  await click('发送')
  await button('确认执行').waitFor()
  await shot('plan')
  await click('确认执行')
  await button('有帮助').nth(1).waitFor({ timeout: 60000 })
  assert.equal(await page.locator('.answer [role=alert]').count(), 0)
  assert.ok((await page.locator('.answer').last().innerText()).includes('工具调用'))
  console.log('PASS plan, human confirmation, execution and tool trace')
  for (const kind of ['代码评审', '问题跟踪', '持续集成']) {
    await page.locator('nav button').filter({ hasText: kind }).click()
    await page.locator('.entry').first().click()
    await click('开始分析')
    await page.locator('.report').waitFor({ timeout: 45000 })
    console.log('PASS', kind, (await page.locator('.report').innerText()).slice(0, 75))
    if (kind === '代码评审') await shot('analysis')
  }
  await click('智能对话')
  await page.locator('.threads .current .remove').click()
  await page.locator('.landing').waitFor()
  await click('换一批')
  await page.waitForSelector('.suggestHead button:enabled')
  assert.equal(await page.locator('[role=alert]').count(), 0)
  assert.deepEqual(errors, [])
  console.log('PASS delete chat, prompt recommendations, 390px layout, no uncaught browser errors')
} catch (e) {
  console.error(errors, (await page.locator('body').innerText()).slice(0, 850))
  await shot('failed')
  throw e
} finally {
  await browser.close()
}
