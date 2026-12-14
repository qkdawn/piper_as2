const {chromium} = require('../.cache/ui-test/node_modules/playwright-core')
const assert = require('node:assert/strict')

async function run({port, allow, viewport = {width:1360, height:840}, timeout = 15000, args = []}, test) {
  const base = 'http://127.0.0.1:' + Number(port)
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: true, args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader', ...args]
  })
  try {
    const page = await browser.newPage({viewport})
    page.setDefaultTimeout(timeout)
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.route('**/*', route => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.origin === base && allow(request.method(), url.pathname)) return route.continue()
      errors.push(request.method() + ' ' + url.href)
      return route.abort()
    })
    await test(page, base)
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
}

module.exports = (options, test) => run(options, test).catch(error => {
  console.error(error)
  process.exitCode = 1
})
