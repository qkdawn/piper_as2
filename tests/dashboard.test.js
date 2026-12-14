// No network, browser, SDK or hardware. Exercise the UI's control routes and lock.
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const {setup, tick, enable, enabledPanel} = require('./dashboard-fixture.cjs')

test('preview can stay off before connecting and after a page reload', () => {
  const saved = new Map(), elements = {}, requests = []
  const window = {as2Live:{connected:false}, addEventListener(){}, sessionStorage:{
    getItem:key=>saved.get(key), setItem:(key,value)=>saved.set(key,value),
  }}
  const document = {addEventListener(){}, querySelector(id) {
    return elements[id] ??= {dataset:{}, getContext(){return {}}, addEventListener(event,fn){this[event]=fn}}
  }}
  const load = () => vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../web/as2-camera.js'),'utf8'),
    {window,document,clearTimeout(){},fetch(url){requests.push(url)}})
  load()
  elements['#camera-toggle'].click()
  load()
  window.as2Camera.setConnected(true,{video_fps_limit:15})
  assert.equal(elements['#camera-frame'].hidden,true)
  assert.deepEqual(requests,[])
})

test('video keeps the last image through feedback and frame loss until the viewer turns it off', async () => {
  const requests = [], timers = new Set(), elements = {}
  let fail = false
  const fireTimer = ms => {
    const timer = [...timers].find(t => t.delay === ms)
    assert.ok(timer, 'expected timer ' + ms)
    timers.delete(timer)
    return timer.fn()
  }
  const window = {as2Live: {connected: false}, addEventListener(){}}
  const document = {
    addEventListener(){},
    querySelector(selector) {
      return elements[selector] ??= {
        dataset: {}, open: true, getContext(){return {drawImage(){}}},
        addEventListener(name, fn){this[name] = fn},
      }
    },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/as2-camera.js'), 'utf8'), {
    document, window, AbortController, performance: {now: () => 0},
    setTimeout(fn, delay){const timer = {fn, delay}; timers.add(timer); return timer},
    clearTimeout(timer){timers.delete(timer)},
    async fetch(url, options) {
      requests.push(options)
      if (fail) return {ok:false}
      return {ok: true, headers: {get: name => name === 'Content-Type' ? 'image/jpeg' : 'VideoStream'},
        blob: async () => ({})}
    },
    async createImageBitmap(){return {width: 960, height: 540, close(){}}},
  })
  const update = fps => window.as2Camera.setConnected(true, {video_fps_limit: fps})
  update(10)
  await new Promise(setImmediate)
  assert.equal(requests[0].priority, 'low')
  update(5)
  assert.equal(requests.length, 1)
  update(0)
  assert.equal(elements['#camera-frame'].hidden, false)
  fireTimer(550)
  assert.equal(elements['#camera-status'].dataset.state, 'stale')
  fail = true
  await fireTimer(100)
  assert.equal(elements['#camera-frame'].hidden, false)
  assert.equal(elements['#camera-placeholder'].hidden, true)
  assert.equal(elements['#camera-status'].dataset.state, 'stale')
  fail = false
  await fireTimer(300)
  assert.equal(elements['#camera-status'].dataset.state, 'online')
  update(5)
  fireTimer(200)
  assert.equal(requests.length, 4)
  elements['#camera-toggle'].click()
  assert.ok(requests[3].signal.aborted)
  update(0)
  update(15)
  await new Promise(setImmediate)
  assert.equal(requests.length, 4)
  assert.equal(elements['#camera-frame'].hidden, true)
  elements['#camera-toggle'].click()
  assert.equal(requests.length, 5)
  window.as2Camera.setConnected(false)
  assert.ok(requests[4].signal.aborted)
  assert.equal(elements['#camera-frame'].hidden, true)
})

test('connected panel replaces the credentials form and keeps lock and disconnect separate', async () => {
  const data = {state: {fsm_id: 3, process_state: 0, rpy_deg: [-0.78, 0.14, -0.38]}}
  const {el, poll} = setup(true, data)
  await tick()
  assert.equal(el('live-form').hidden, true)
  assert.equal(el('robot-address').textContent, '192.168.1.96')
  assert.equal(el('sport-roll').textContent, '-0.78°')
  assert.equal(el('disconnect').disabled, false)
  await enable(el)
  assert.equal(el('disconnect').disabled, true)
  assert.equal(el('permission').textContent, '真机控制已启用')
  await el('enable').onclick()
  assert.equal(el('disconnect').disabled, false)
  Object.assign(data, {connected: false, state: null})
  await poll()
  assert.equal(el('live-form').hidden, false)
  assert.equal(el('robot-address').textContent, '')
  assert.equal(el('telemetry').hidden, true)
  assert.equal(el('access-controls').hidden, true)
})

test('live rates use distinct frame arrivals and the server interruption window', async () => {
  let now = 1000
  const low = {source:'webrtc', frames:60, age_ms:50, fresh:true}
  const data = {sport_frames:1200, age_ms:10, lowstate:low, timing:{interruptions_60s:0}}
  const {el, poll} = setup(true, data, {now: () => now})
  const rates = () => ['sport-rate','low-rate','sport-interruptions'].map(id => el(id).textContent)
  await tick()
  assert.deepEqual(rates(), ['—','—','0 次'])
  now += 360
  data.sport_frames += 7
  data.age_ms = 20
  low.age_ms += 360
  await poll()
  assert.deepEqual(rates(), ['20 Hz','—','0 次'])
  now += 650
  data.sport_frames += 13
  low.frames++
  low.age_ms = 60
  await poll()
  assert.deepEqual(rates(), ['20 Hz','1 Hz','0 次'])
  now += 700
  data.age_ms += 700
  data.timing.interruptions_60s = 2
  low.paused = true
  await poll()
  assert.deepEqual(rates(), ['0 Hz','—','2 次'])
  Object.assign(low, {paused:false, frames:65, age_ms:5})
  Object.assign(data, {age_ms:5, sport_frames:1300})
  await poll()
  assert.deepEqual(rates(), ['—','—','2 次'])
  now += 500
  low.source = 'zenoh'
  low.frames = 10000
  data.sport_frames = 5
  await poll()
  assert.deepEqual(rates(), ['—','—','2 次'])
  now += 500
  low.frames += 250
  data.sport_frames += 10
  await poll()
  assert.deepEqual(rates(), ['20 Hz','500 Hz','2 次'])
  data.failPoll = true
  await poll()
  assert.deepEqual(rates(), ['—','—','—'])
})

test('low state distinguishes missing frames, valid zero angles and stale data', async () => {
  const zenoh = setup(true, {lowstate:{source:'zenoh',fresh:true,frames:90,joint_positions:12,rpy_deg:[1,2,3]}})
  await tick()
  assert.equal(zenoh.el('low-source').title,'Zenoh')
  assert.equal(zenoh.el('low-pitch').textContent,'2.00°')
  const show = async lowstate => {
    const {el} = setup(true, {sport_frames: 240, lowstate})
    await tick()
    assert.equal(el('live-warning').textContent, '')
    return ['sport-rate','low-rate','low-age','joint-count','low-roll','low-pitch','low-yaw']
      .map(id => el(id).textContent).join(' ')
  }
  assert.match(await show({frames: 0}), /^— — — —/)
  const packet = {frames: 1, fresh: true, age_ms: 24, joint_positions: 12, rpy_deg: [0, 0, 0]}
  assert.match(await show(packet), /12\/12 0\.00° 0\.00° 0\.00°/)
  const stale = await show({...packet, fresh: false})
  assert.match(stale, /0 Hz 24 ms 前 —/)
  assert.doesNotMatch(stale, /12\/12|°/)
  const paused = await show({...packet, paused:true})
  assert.match(paused, /已暂停/)
  assert.doesNotMatch(paused, /12\/12|°|已过期/)
})

test('blur retires a held jog and focus requires a new press with the same lease', async () => {
  const data = {}
  const {el, calls, fire, button, poll} = setup(true, data)
  await tick()
  assert.equal(button('forward').disabled, true)
  fire('keydown', 'KeyW')
  assert.deepEqual(calls.map(c => c.url), ['/live/status'])
  await enable(el)
  assert.equal(button('forward').disabled, false)
  assert.equal(button('body-forward'), undefined)
  fire('keydown', 'KeyW')
  await tick()
  const start = calls.at(-1)
  assert.equal(start.url, '/live/api/jog/forward')
  assert.equal(start.options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(JSON.parse(start.options.body).phase, 'start')
  fire('blur')
  await tick()
  assert.ok(calls.some(c => c.url === '/live/pause'))
  assert.ok(!calls.some(c => c.url === '/live/disable'))
  assert.ok(calls.some(c => c.url.endsWith('/jog/forward') && JSON.parse(c.options.body).phase === 'stop'))
  assert.equal(button('forward').disabled, true)
  data.timing = {interruptions_60s: 3}
  await poll()
  assert.equal(el('sport-interruptions').textContent, '3 次')
  assert.equal(calls.at(-1).options.headers['X-AS2-Background'], '1')
  assert.equal(calls.find(c => c.options.headers?.['X-AS2-Background'])?.options.headers['X-AS2-Reset-Input'], '1')
  assert.equal(button('forward').disabled, true)
  Object.assign(data, {input_epoch:1, input_reason:'focus'})
  fire('focus')
  assert.equal(button('forward').disabled, true)
  await tick()
  assert.equal(calls.at(-1).options.headers['X-AS2-Background'], undefined)
  assert.equal(button('forward').disabled, false)
  fire('keydown', 'KeyW', {repeat:true})
  assert.equal(calls.filter(c => c.url.endsWith('/jog/forward')).length, 2)
  fire('keyup', 'KeyW')
  fire('keydown', 'KeyW')
  await tick()
  assert.equal(calls.at(-1).options.headers['X-AS2-Input-Epoch'], '1')
  assert.equal(calls.filter(c => c.url === '/live/enable').length, 1)
})

test('a hidden tab keeps settings and ignores a status reply that arrives after blur', async () => {
  const {el, calls, fire, document, poll, button} = await enabledPanel()
  el('drive-normal').click()
  const delayed = poll()
  document.hidden = true
  fire('visibilitychange')
  fire('blur')
  await delayed
  assert.equal(button('forward').disabled, true)
  assert.equal(calls.filter(c => c.url === '/live/pause').length, 1)
  document.hidden = false
  fire('visibilitychange')
  await tick()
  assert.equal(button('forward').disabled, false)
  assert.equal(el('drive-vx').textContent, '0.30')
  assert.ok(!calls.some(c => c.url === '/live/disable'))
  fire('blur')
  fire('pagehide')
  assert.equal(calls.at(-1).url, '/live/disable')
  assert.equal(calls.at(-1).options.keepalive, true)
})

test('background stop blocks new movement but keeps status and stop available', async () => {
  const data = {}
  const {el, calls, fire, poll, button} = await enabledPanel(data)
  fire('keydown','KeyW')
  await tick()
  data.stop_pending = true
  fire('keyup','KeyW')
  await tick()
  assert.equal(button('forward').disabled, true)
  assert.equal(button('stop').disabled, false)
  assert.equal(el('live-warning').textContent, '正在停止移动')
  fire('keydown','KeyW')
  data.stop_pending = false
  await poll()
  assert.equal(button('forward').disabled, false)
  assert.equal(el('live-warning').textContent, '')
  assert.deepEqual(calls.filter(c => c.url.endsWith('/jog/forward'))
    .map(c => JSON.parse(c.options.body).phase), ['start','stop'])
})

test('short feedback gap cancels held input without another enable', async () => {
  const data = {}
  const {el, calls, fire, poll, button} = await enabledPanel(data)
  fire('keydown', 'KeyW')
  await tick()
  Object.assign(data, {paused:true, armed:false, input_epoch:1, state:null, allowed:[],
    timing:{last_interruption_ms:781}})
  await poll()
  await tick()
  assert.equal(el('permission').textContent, '控制已保留 · 动作暂停')
  assert.ok(!el('notice').textContent)
  assert.equal(button('forward').disabled, true)
  assert.ok(calls.some(c => c.url.endsWith('/jog/forward') && JSON.parse(c.options.body).phase === 'stop'))
  assert.equal(calls.some(c=>c.url==='/live/disable'),false)
  Object.assign(data,{paused:false,armed:true,state:{fsm_id:3,process_state:0},allowed:['forward']})
  await poll()
  assert.equal(button('forward').disabled,false)
  assert.equal(calls.filter(c=>c.url.endsWith('/jog/forward')).length,2)
  fire('keyup','KeyW')
  fire('keydown','KeyW')
  await tick()
  assert.equal(calls.at(-1).options.headers['X-AS2-Input-Epoch'],'1')
  assert.equal(JSON.parse(calls.at(-1).options.body).phase,'start')
})

test('lost status reply pauses input and retries with the same lease', async () => {
  const data = {sport_frames: 1500, lowstate: {frames: 1201, fresh: true, age_ms: 1120}}
  const {el, calls, fire, button, poll} = await enabledPanel(data)
  assert.equal(el('low-rate').textContent, '—')
  assert.equal(el('low-age').textContent, '1120 ms 前')
  fire('keydown', 'KeyW')
  await tick()
  data.failPoll = true
  await poll()
  await tick()
  assert.equal(button('forward').disabled, true)
  assert.equal(button('stop').disabled, false)
  assert.equal(el('permission').textContent, '控制已保留 · 动作暂停')
  Object.assign(data, {failPoll:false, input_epoch:1, input_reason:'heartbeat'})
  await poll()
  assert.equal(calls.at(-1).options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(calls.at(-1).options.headers['X-AS2-Reset-Input'], '1')
  assert.ok(!el('notice').textContent)
  assert.equal(button('forward').disabled, false)
  assert.equal(calls.some(c => c.url === '/live/disable'), false)
  assert.deepEqual(calls.filter(c => c.url.endsWith('/jog/forward'))
    .map(c => JSON.parse(c.options.body).phase), ['start', 'stop'])
  Object.assign(data, {connected: false, armed: false, state: null})
  await poll()
  assert.equal(el('permission').textContent, '控制已锁定')
})

test('offline keyboard never calls WebRTC', async () => {
  const {calls, fire} = setup(false)
  await tick()
  fire('keydown', 'Digit2')
  await tick()
  assert.deepEqual(calls.map(c => c.url), ['/api/status','/api/command/stand-down'])
})
