// Real same-origin requests through the dashboard, without HTTP interception or a robot.
const assert = require('node:assert/strict')
const offlineBrowser = require('../fixtures/offline-browser.cjs')

offlineBrowser({
  port: process.argv[2],
  allow: (method, path) => method === 'GET' || ['/sensors/slam', '/sensors/start', '/sensors/rtc', '/sensors/stop'].includes(path)
}, async (page, base) => {
  await page.goto(base + '/health/live')
  const key = process.argv[3]
  const result = await page.evaluate(async key => {
    const request = async (path, body) => {
      const response = await fetch('/sensors/' + path, body && {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
      })
      if (!response.ok) throw Error(path + ' failed with ' + response.status)
      return response
    }
    if (key) {
      const slam = async action => (await request('slam', {action})).json()
      for (const [phase, action] of [['idle','start'], ['recording','stop'], ['synced',null]]) {
        for (let i = 0; i < 60; i++) {
          const state = await slam('status')
          if (state.phase === phase) break
          if (i === 59) throw Error(JSON.stringify(state))
          await new Promise(resolve => setTimeout(resolve, 100))
        }
        if (action) await slam(action)
      }
      return (await (await request('maps/list')).json())[0].id
    }
    const owner = crypto.randomUUID()
    await request('start', {source: 'rtc', owner})
    try {
      await request('rtc', {owner, frames: [['rt/lf/lowstate', 0, {tick: 51}]]})
      const [bag] = await (await request('library')).json()
      const response = await request('replay-cloud?frame=1&dataset=' + bag.name)
      const points = Array.from(new Float32Array(await response.arrayBuffer()))
      for (let i = 0; i < 50; ++i) {
        const state = await (await request('state')).json()
        if (state.rows.some(row => row.sample?.tick === 51)) return points
        await new Promise(resolve => setTimeout(resolve, 50))
      }
      throw Error('Missing browser telemetry')
    } finally {
      await request('stop', {owner})
    }
  }, key)
  if (key) {
    assert.equal(result, key)
    await page.goto(base + '/sensors/?replay=latest#map/' + key)
    await page.locator('#mapStats').getByText('点云数量').waitFor()
    return
  }
  assert.deepEqual(result, [1, 2, 3, 4, 5, 6])
})
