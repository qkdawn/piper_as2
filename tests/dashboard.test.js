// No network, browser, SDK or hardware. Exercise the UI's control routes and lock.
const test = require('node:test')
const assert = require('node:assert/strict')
const {setup, tick} = require('./dashboard-fixture.cjs')

test('low state distinguishes missing frames, valid zero angles and stale data', async () => {
  const show = async lowstate => {
    const {el} = setup(true, {sport_frames: 240, lowstate})
    await tick()
    return el('sensor-status').textContent
  }
  assert.match(await show({frames: 0}), /运动状态 240 帧.*LowState 0 帧.*尚未收到首帧/)
  const packet = {frames: 1, fresh: true, age_ms: 24, joint_positions: 12, rpy_deg: [0, 0, 0]}
  assert.match(await show(packet), /12\/12.*0° \/ 0° \/ 0°/)
  const stale = await show({...packet, fresh: false})
  assert.match(stale, /已过期/)
  assert.doesNotMatch(stale, /12\/12|°/)
})

test('real actions require explicit enable; blur retires a held jog', async () => {
  const {el, calls, fire, button} = setup(true)
  await tick()
  assert.equal(button('forward').disabled, true)
  fire('keydown', 'KeyW')
  assert.deepEqual(calls.map(c => c.url), ['/live/status'])
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  assert.equal(button('forward').disabled, false)
  assert.equal(button('body-forward').disabled, true)
  fire('keydown', 'KeyW')
  await tick()
  const start = calls.at(-1)
  assert.equal(start.url, '/live/api/jog/forward')
  assert.equal(start.options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(JSON.parse(start.options.body).phase, 'start')
  fire('blur')
  await tick()
  assert.ok(calls.some(c => c.url === '/live/disable'))
  assert.ok(calls.some(c => c.url.endsWith('/jog/forward') && JSON.parse(c.options.body).phase === 'stop'))
  assert.equal(button('forward').disabled, true)
})

test('experimental position is explicit and clears on blur', async () => {
  const {el, calls, fire, button} = setup(true)
  await tick()
  el('consent').checked = el('position').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  assert.equal(button('body-forward').disabled, false)
  assert.equal(button('body-forward').dataset.sdk, 'BodyPosition()')
  assert.equal(button('body-forward').title, '')
  assert.equal(el('position').disabled, true)
  fire('keydown', 'KeyT')
  await tick()
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')).map(c => c.url),
    ['/live/api/command/body-forward'])
  fire('blur')
  await tick()
  assert.equal(el('position').checked, false)
  assert.equal(button('body-forward').disabled, true)
})

test('offline keyboard never calls WebRTC', async () => {
  const {calls, fire} = setup(false)
  await tick()
  fire('keydown', 'Digit2')
  await tick()
  assert.deepEqual(calls.map(c => c.url), ['/api/status','/api/command/stand-down'])
})
