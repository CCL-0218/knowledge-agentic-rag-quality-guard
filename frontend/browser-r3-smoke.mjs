import fs from 'node:fs'
import path from 'node:path'

const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright')
const artifacts = path.resolve('../artifacts')
fs.mkdirSync(artifacts, {recursive: true})
const launch = process.env.PLAYWRIGHT_EXECUTABLE
  ? {executablePath: process.env.PLAYWRIGHT_EXECUTABLE, headless: true}
  : {channel: 'chrome', headless: true}
const browser = await chromium.launch(launch)
const page = await browser.newPage({viewport: {width: 1440, height: 1050}})
const visitor = await browser.newPage({viewport: {width: 1280, height: 950}})
const errors = []
page.on('pageerror', error => errors.push(error.message))
visitor.on('pageerror', error => errors.push(error.message))
const base = 'http://127.0.0.1:8023'

async function finished() {
  await page.waitForFunction(() => {
    const button = Array.from(document.querySelectorAll('button')).find(item => item.textContent.includes('导出 Word'))
    return button && !button.disabled
  }, null, {timeout: 60000})
}

async function download(buttonName, filename, signature) {
  const pending = page.waitForEvent('download')
  await page.getByRole('button', {name: buttonName, exact: true}).click()
  const result = await pending
  const target = path.join(artifacts, filename)
  await result.saveAs(target)
  const bytes = fs.readFileSync(target)
  if (!bytes.subarray(0, signature.length).equals(Buffer.from(signature))) {
    throw new Error(`${filename} did not start with the expected file signature`)
  }
  if (bytes.length < 1000) throw new Error(`${filename} is unexpectedly small`)
  return bytes.length
}

try {
  await page.goto(base)
  await page.getByLabel('账号', {exact: true}).fill('admin')
  await page.getByLabel('密码', {exact: true}).fill('Browser-test-only-3948')
  await page.getByRole('button', {name: '登录工作台 →'}).click()

  await page.getByRole('button', {name: '加载 R2 多场景教学验证集', exact: true}).click()
  await page.locator('.section-heading').getByRole('heading', {name: 'R2 多场景教学验证', exact: true}).waitFor()
  await page.getByRole('button', {name: '运行评测 →', exact: true}).click()
  await page.getByLabel('实际索引版本').fill('r3-browser-fixture-index')
  await page.getByRole('checkbox', {name: '我确认这是离线教学回放，不代表线上质量。'}).check()
  const taskResponse = page.waitForResponse(response =>
    response.url().endsWith('/api/evaluations') && response.request().method() === 'POST')
  await page.getByRole('button', {name: '创建并开始评测 →', exact: true}).click()
  const taskId = (await (await taskResponse).json()).task_id
  await finished()

  await page.getByRole('button', {name: /质量看板/}).click()
  await page.getByRole('heading', {name: '质量总览', exact: true}).waitFor()
  await page.getByText('未知 / 未评分', {exact: true}).first().waitFor()
  await page.getByLabel('开始日期').fill('2026-01-01')
  await page.getByLabel('结束日期').fill('2026-12-31')
  const filtered = page.waitForResponse(response =>
    response.url().includes('/api/dashboard?') && response.request().method() === 'GET')
  await page.getByRole('button', {name: '更新看板', exact: true}).click()
  await filtered
  await page.getByText('当前筛选：', {exact: false}).waitFor()
  await page.screenshot({path: path.join(artifacts, 'r3-01-dashboard.png'), fullPage: true})

  const pngBytes = await download('导出看板 PNG', 'r3-dashboard.png', [137, 80, 78, 71, 13, 10, 26, 10])
  const pdfBytes = await download('导出看板 PDF', 'r3-dashboard.pdf', [37, 80, 68, 70, 45, 49, 46, 52])

  await page.getByRole('button', {name: '创建只读分享', exact: true}).click()
  await page.getByLabel(/有效时长/).fill('2')
  const shareResponse = page.waitForResponse(response =>
    response.url().endsWith('/api/shares') && response.request().method() === 'POST')
  await page.getByRole('button', {name: '生成一次性分享链接', exact: true}).click()
  const created = await (await shareResponse).json()
  if (!created.token || !created.id) throw new Error('share creation did not return one-time token and metadata')
  await page.getByLabel('一次性分享 token', {exact: true}).waitFor()
  const link = await page.getByLabel('一次性只读分享链接', {exact: true}).inputValue()
  if (!link.includes('#share=')) throw new Error('share link is missing the public fragment route')
  await page.getByRole('button', {name: '我已保存并关闭', exact: true}).click()
  if ((await page.locator('body').innerText()).includes(created.token)) {
    throw new Error('one-time token remained in the page after closing the reveal dialog')
  }

  await visitor.goto(link)
  await visitor.getByRole('heading', {name: '质量看板只读摘要', exact: true}).waitFor()
  await visitor.getByText('本页不包含逐题问题、答案、上下文、引用、裁判理由、用户名、配置凭证或分享 token 哈希。', {exact: true}).waitFor()
  const publicText = await visitor.locator('body').innerText()
  for (const forbidden of ['登录工作台', '回答中的陈述', 'api_key', created.token]) {
    if (publicText.includes(forbidden)) throw new Error(`public share leaked forbidden content: ${forbidden}`)
  }
  await visitor.screenshot({path: path.join(artifacts, 'r3-02-public-share.png'), fullPage: true})

  await page.getByRole('button', {name: '撤销', exact: true}).click()
  await page.getByText('分享链接已撤销；原链接现不可读取', {exact: true}).waitFor()
  await visitor.reload()
  await visitor.getByRole('heading', {name: '无法查看此分享', exact: true}).waitFor()

  await page.getByRole('button', {name: /控制变量实验/}).click()
  await page.getByText('尚未收到负责人 2 的稳定路由、响应字段与验收边界。本页面不会显示推测值、示例配置或虚构的质量结论。', {exact: true}).waitFor()
  await page.screenshot({path: path.join(artifacts, 'r3-03-pending-integration.png'), fullPage: true})
  if (errors.length) throw new Error('Page runtime errors: ' + errors.join(';'))

  fs.writeFileSync(
    path.join(artifacts, 'release3-browser-validation.json'),
    JSON.stringify({
      passed: true,
      taskId,
      shareId: created.id,
      pngBytes,
      pdfBytes,
      runtimeErrors: errors,
      dataSource: 'offline teaching fixture; not real cross-group validation',
      checks: [
        'login and R3 navigation',
        'dashboard filter applied',
        'unknown metrics remain unknown',
        'PNG download signature and size',
        'PDF download signature and size',
        'one-time token removed after modal close',
        'public safe summary without login',
        'revoked link becomes unavailable',
        'pending integration page uses no sample values',
      ],
    }, null, 2),
  )
  console.log('Release 3 browser workflow passed with offline fixture data.')
} catch (error) {
  await page.screenshot({path: path.join(artifacts, 'r3-failure.png'), fullPage: true}).catch(() => {})
  fs.writeFileSync(path.join(artifacts, 'r3-failure.txt'), String(error) + '\n' + errors.join('\n'))
  throw error
} finally {
  await browser.close()
}
