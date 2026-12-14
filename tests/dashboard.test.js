// No network, browser, SDK or hardware. Exercise the UI's control routes and lock.
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function script(file) {
  const filename = path.join(__dirname, '..', file)
  return new vm.Script(fs.readFileSync(filename, 'utf8'), {filename})
}
const vue = script('.cache/sensors/assets/node_modules/vue/dist/vue.runtime.global.prod.js')
const views = script('.cache/views.js')
const keyboard = script('web/as2.js')
const live = [script('web/live.js'), script('web/shortcuts.js'), keyboard]
const joystick = script('web/drive-sticks.js')
const preview = script('web/as2-camera.js')

function camera(live = true) {
  const elements = {}, subscriptions = [], events = {}, saved = new Map()
  const timers = new Map(), requests = []
  const window = {
    addEventListener(name, fn){ events[name] = fn },
    sessionStorage:{getItem:key => saved.get(key), setItem:(key, value) => saved.set(key, value)},
  }
  if (live) {
    window.as2Live = {connected:false}
    window.as2RTC = {stream:null, video:enabled => subscriptions.push(enabled)}
  }
  const document = {
    addEventListener:window.addEventListener,
    querySelector(id) {
      return elements[id] ??= {
        dataset:{}, hidden:true, srcObject:null, getContext:() => ({drawImage(){}}),
        requestVideoFrameCallback(fn){this.next = fn; return 1},
        cancelVideoFrameCallback(){this.next = null},
        addEventListener(name, fn){this[name] = fn},
      }
    },
  }
  const load = () => preview.runInNewContext({
    window, document, AbortController,
    setTimeout(fn, delay){timers.set(delay, fn); return delay},
    clearTimeout(delay){timers.delete(delay)},
    async fetch(url) {
      requests.push(url)
      return {ok:true, headers:{get:()=>'image/jpeg'}, blob:async () => ({})}
    },
    async createImageBitmap(){return {width:960, height:540, close(){}}},
  })
  load()
  return {window, document, events, subscriptions, requests, timers, load,
    frame:elements['#camera-frame'], toggle:elements['#camera-toggle'], status:elements['#camera-status']}
}

test('preview stays off across reloads until explicitly re-enabled', () => {
  const {window, toggle, load, status, subscriptions} = camera()
  toggle.click()
  assert.equal(toggle.textContent, '自动预览已关闭')
  load()
  window.as2Camera.setConnected(true)
  assert.equal(toggle.textContent, '开启视频')
  assert.equal(status.textContent, '已关闭')
  assert.ok(!subscriptions.includes(true))
})

test('live video follows browser stream changes and holds the last frame through feedback gaps', () => {
  const {window, document, events, subscriptions, requests, frame, toggle, status, timers} = camera()
  window.as2Camera.setConnected(true)
  assert.equal(subscriptions.at(-1), true)
  window.as2RTC.stream = {}
  events.as2stream()
  assert.equal(frame.srcObject, window.as2RTC.stream)
  frame.next()
  timers.get(550)()
  assert.equal(status.dataset.state, 'stale')
  assert.equal(frame.hidden, false)
  window.as2Camera.setConnected(true)
  frame.next()
  assert.equal(status.dataset.state, 'online')
  toggle.click()
  assert.equal(subscriptions.at(-1), false)
  assert.equal(frame.hidden, true)
  window.as2RTC.stream = {}
  events.as2stream()
  assert.equal(frame.srcObject, null)
  toggle.click()
  assert.equal(frame.srcObject, window.as2RTC.stream)
  document.hidden = true
  events.visibilitychange()
  assert.equal(frame.srcObject, null)
  document.hidden = false
  events.visibilitychange()
  assert.equal(frame.srcObject, window.as2RTC.stream)
  window.as2Camera.setConnected(false)
  assert.equal(frame.srcObject, null)
  assert.deepEqual(requests, [])
})

test('standalone DDS preview keeps using JPEG and stops polling when hidden', async () => {
  const {frame, requests, timers, events} = camera(false)
  await tick()
  assert.equal(frame.width, 960)
  assert.equal(frame.hidden, false)
  assert.deepEqual(requests, ['/api/camera/frame'])
  events.pagehide()
  assert.equal(timers.size, 0)
})

async function setup(telemetry = {}, {real = true, clock = performance, sticks} = {}) {
  const handlers = {}, elements = {}, buttons = [], calls = []
  const timers = new Set()
  const make = () => ({
    value: '', dataset: {}, classList: {add(){}, remove(){}, toggle(){}, contains(){return false}},
    hidden:false, disabled:false, textContent:'', tagName:'DIV', namespaceURI:'',
    append(){}, prepend(){}, setAttribute(k,v){if(k==='id') elements[v]=this}, removeAttribute(){}, focus(){},
    insertBefore(child, next) {
      child.parentNode = this
      child.nextSibling = next
      if (this.tail && !next) this.tail.nextSibling = child
      if (!next) this.tail = child
    },
    removeChild(child){child.parentNode = null}, setPointerCapture(){}, closest(){return null},
    addEventListener(name, fn){this['on' + name] = (event={target:this}) => fn(event)},
    querySelectorAll(){return buttons.filter(b => b.dataset.command)},
    replaceChildren(){}, click(){if (!this.disabled) this.onclick?.()},
    showModal(){this.open = true}, close(){this.open = false},
  })
  const el = id => elements[id] ??= make()
  if (real) el('drive-speed').dataset.speeds = JSON.stringify({
    fine:[.12,.08,.25], normal:[.30,.16,.55], brisk:[.48,.24,.85],
  })
  if (real) el('drive-speed').dataset.poses = JSON.stringify({
    fine:{step:1,limit:8,interval:70}, normal:{step:3,limit:12,interval:50}, brisk:{step:4,limit:16,interval:45},
  })
  el('sdk-panel').dataset.bindings = JSON.stringify({
    Heart: ['W', '比心', 'gesture'], GetVolume: ['G', '查询音量', 'read'],
    HandStand: ['3', '前腿倒立', 'stance', 8],
  })
  const window = {addEventListener(key, fn) { (handlers[key] ??= []).push(fn) }}
  const document = {
    createTextNode:make, createComment:make, createElementNS:make,
    createElement(tag) {
      const element = make()
      if (tag === 'button') buttons.push(element)
      return element
    },
    querySelector(selector) { return selector === '#live' && !real ? null : el(selector.slice(1)) },
    getElementById: el, addEventListener: window.addEventListener, hasFocus(){return true},
  }
  if (sticks) {
    el('group-view').getAttribute = () => 'true'
    el('sticks').hidden = true
    el('sticks').querySelectorAll = () => sticks.nodes = [0,1].map(index => ({
      ...make(), dataset:{stick:String(index)}, firstElementChild:{style:{}},
      getBoundingClientRect:()=>({left:0,top:0,width:100,height:100}),
      querySelector:()=>({}),
    }))
  }
  const ctx = vm.createContext({
    navigator:{getGamepads:()=>sticks?.pads || []}, queueMicrotask,
    requestAnimationFrame(fn){sticks.frame=fn;return 1},cancelAnimationFrame(){sticks.frame=null},
    window, document, AbortSignal, AbortController, performance: clock, setInterval(){}, clearInterval(){},
    setTimeout(fn, delay){const timer = {fn,delay}; timers.add(timer); return timer},
    clearTimeout(timer){timers.delete(timer)},
    FormData: class { *[Symbol.iterator](){} },
    async fetch(url, options = {}) {
      calls.push({url, options, body:options.body && JSON.parse(options.body)})
      if (url === '/live/status' && telemetry.failPoll) throw new Error('timeout')
      const data = url === '/live/enable' ? {lease: 'test-key'} : {
        connected: true, ip: '192.168.1.96', age_ms: 15,
        state: {fsm_id: 3, process_state: 0}, allowed: ['forward','stand-down'],
        can_enable: true, can_steer: true,
        armed: options.headers?.['X-AS2-Lease'] === 'test-key',
        ...telemetry,
      }
      return {ok: true, json: async () => data}
    },
  })
  vue.runInContext(ctx)
  views.runInContext(ctx)
  if (sticks) joystick.runInContext(ctx)
  for (const file of real ? live : [keyboard]) file.runInContext(ctx)
  // Synchronous dispatch lets tests overlap key events. Await only when a reply should arrive.
  const fire = (name, code, props = {}) => {
    for (const fn of handlers[name]) fn({code, target: el('device-controls'), preventDefault(){}, ...props})
    return tick()
  }
  async function runTimers(ms, count = 1) {
    for (let i = 0; i < count; i++) {
      for (const timer of [...timers]) if (timer.delay <= ms && timers.delete(timer)) timer.fn()
      await tick()
    }
  }
  await tick()
  const button = name => buttons.find(b => b.dataset.command === name)
  function controls(expected) {
    for (const [name, enabled] of Object.entries(expected))
      assert.equal(button(name).disabled, !enabled, name)
  }
  const text = (...ids) => ids.map(id => el(id).textContent)
  const keys = type => (...codes) => Promise.all(codes.map(code => fire(type, code)))
  function poll(update) {
    Object.assign(telemetry, update)
    return window.as2Live.poll()
  }
  return {window, el, calls, fire, document, runTimers, poll, button,
    text, controls, down: keys('keydown'), up: keys('keyup')}
}
const jogPhases = calls => calls.filter(c => c.url.includes('/jog/')).map(c => c.body.phase)
const tick = () => new Promise(resolve => setImmediate(resolve))

async function enableControl(el, notify = false) {
  el('consent').checked = true
  if (notify) el('consent').onchange()
  await el('enable').onclick()
  await tick()
}

async function enabledPanel(data = {}, sticks = null) {
  const panel = await setup(data, {sticks})
  await enableControl(panel.el)
  return panel
}

test('driving sticks use one leased jog, steer it, and stop on pointer release', async () => {
  const sticks = {}
  const {el, calls, down} = await setup({allowed:['forward','left','turn-left','stop']}, {sticks})
  assert.equal(el('stick-toggle').disabled,true)
  await enableControl(el)
  el('stick-toggle').click()
  assert.equal(el('sticks').hidden,false)
  const [left,right] = sticks.nodes
  const event = {button:0,clientX:25,clientY:25,pointerId:1,preventDefault(){}}
  left.onpointerdown(event)
  await tick()
  down('KeyZ')
  right.onpointerdown({...event,pointerId:2})
  await tick()
  right.onpointerup({pointerId:2})
  await tick()
  left.onpointerup(event)
  await tick()
  const sent = calls.filter(c=>c.url.includes('jog/') || c.url.endsWith('/steer'))
  assert.deepEqual(sent.map(c=>c.url),['/live/api/jog/forward+left','/live/steer','/live/steer','/live/api/jog/stop'])
  assert.equal(sent[1].body.direction,'forward+left+turn-left')
  assert.equal(sent[3].body.phase,'stop')
  assert.equal(new Set(sent.map(c=>c.body.token)).size,1)
  assert.ok(sent.every(c=>c.options.headers['X-AS2-Lease']==='test-key'))
})

test('live gamepad must be enabled at neutral and cannot resume after a disconnect', async () => {
  const pad = {index:1,mapping:'standard',connected:true,axes:[0,-1,0,0]}
  const sticks = {pads:[null,pad]}
  const {el, calls, fire} = await enabledPanel({}, sticks)
  assert.equal(sticks.frame,undefined)
  el('pad-toggle').click()
  sticks.frame()
  assert.deepEqual(jogPhases(calls),[])
  pad.axes[1] = 0
  sticks.frame()
  pad.axes[1] = -.8
  sticks.frame()
  await tick()
  assert.deepEqual(jogPhases(calls),['start'])
  pad.connected = false
  await fire('gamepaddisconnected')
  pad.connected = true
  fire('gamepadconnected')
  assert.deepEqual(jogPhases(calls),['start','stop'])
  assert.equal(sticks.frame,null)
})

test('Shift actions require confirmation, never jog, and cancel on stale input', async () => {
  const {el, calls, down, fire, poll} = await setup({shortcuts: ['Heart', 'HandStand', 'GetVolume']})
  const shift = code => fire('keydown', code, {shiftKey: true})
  shift('KeyW')
  assert.ok(!el('sdk-dialog').open)
  await enableControl(el, true)
  shift('KeyW')
  assert.equal(el('sdk-title').textContent, '比心')
  down('KeyW')
  el('sdk-cancel').click()
  shift('Digit3')
  assert.ok(el('sdk-dialog').open)
  await poll({input_epoch: 1})
  assert.ok(!el('sdk-dialog').open)
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')), [])
  await poll({state: {fsm_id: 8, process_state: 0}})
  shift('Digit3')
  assert.equal(el('sdk-title').textContent, '退出前腿倒立')
  await el('sdk-form').onsubmit({preventDefault(){}})
  await tick()
  const sent = calls.filter(c => c.url.includes('/api/'))
  assert.equal(sent.length, 1)
  assert.equal(sent[0].url, '/live/api/shortcut/HandStand')
  assert.equal(sent[0].options.headers['X-AS2-Confirm'], 'HandStand')
  assert.deepEqual(sent[0].body, {enter: false})
  await shift('KeyG')
  assert.ok(calls.some(c => c.url === '/live/api/shortcut/GetVolume'))
})

test('connected panel replaces the credentials form and keeps lock and disconnect separate', async () => {
  const data = {connected:false, state:{fsm_id:3, process_state:0, rpy_deg:[-0.78, 0.14, -0.38]}}
  const {el, text, window, calls} = await setup(data)
  const key = 'a'.repeat(32)
  const rtc = window.as2RTC = {
    connect: test.mock.fn(async () => Object.assign(data, {connected:true})),
    close: test.mock.fn(async () => Object.assign(data, {connected:false, state:null})),
  }
  el('target').value = '192.168.1.96'
  el('key').value = key
  el('live-form').onsubmit({preventDefault(){}})
  await tick()
  assert.deepEqual(rtc.connect.mock.calls.map(call => ({...call.arguments[0]})), [{target:'192.168.1.96', source:'', key}])
  assert.equal(el('key').value, '')
  assert.equal(el('live-form').hidden, true)
  assert.deepEqual(text('robot-address', 'link-state', 'sport-roll'), ['192.168.1.96', '已连接', '-0.78°'])
  assert.equal(el('disconnect').disabled, false)
  await enableControl(el, true)
  assert.equal(el('disconnect').disabled, true)
  assert.deepEqual(text('enable', 'permission'), ['锁定控制', '真机控制已启用'])
  await el('enable').onclick()
  assert.equal(el('disconnect').disabled, false)
  assert.equal(rtc.close.mock.callCount(), 0)
  await el('disconnect').onclick()
  await tick()
  assert.equal(rtc.close.mock.callCount(), 1)
  assert.ok(!JSON.stringify(calls).includes(key))
  assert.equal(el('live-form').hidden, false)
  assert.equal(el('robot-address').textContent, '')
  assert.equal(el('telemetry').hidden, true)
  assert.equal(el('access-controls').hidden, true)
})

test('live rates use distinct frame arrivals and the server interruption window', async () => {
  let now = 1000
  const low = {source:'webrtc', frames:60, age_ms:50, fresh:true}
  const data = {sport_frames:1200, age_ms:10, lowstate:low, timing:{interruptions_60s:0}}
  const {text, poll} = await setup(data, {clock:{now: () => now}})
  const rates = () => text('sport-rate','low-rate','sport-interruptions')
  assert.deepEqual(rates(), ['—','—','0 次'])
  for (const [elapsed, sport, lowstate, expected] of [
    [360, {sport_frames:1207, age_ms:20}, {age_ms:410}, ['20 Hz','—','0 次']],
    [650, {sport_frames:1220}, {frames:61, age_ms:60}, ['20 Hz','1 Hz','0 次']],
    [700, {age_ms:720, timing:{interruptions_60s:2}}, {paused:true}, ['0 Hz','—','2 次']],
    [0, {age_ms:5, sport_frames:1300}, {paused:false, frames:65, age_ms:5}, ['—','—','2 次']],
    [0, {failPoll:true}, {}, ['—','—','—']],
  ]) {
    now += elapsed
    await poll({...sport, lowstate:Object.assign(low, lowstate)})
    assert.deepEqual(rates(), expected)
  }
})

test('low state distinguishes missing frames, valid zero angles and stale data', async () => {
  const show = async lowstate => {
    const {el, text} = await setup({sport_frames: 240, lowstate})
    assert.equal(el('live-warning').textContent, '')
    return text('sport-rate','low-rate','low-age','joint-count','low-roll','low-pitch','low-yaw').join(' ')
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

test('a hidden tab keeps settings and ignores a status reply that arrives after blur', async () => {
  const {el, controls, calls, fire, poll, document} = await enabledPanel()
  el('drive-normal').click()
  const delayed = poll()
  document.hidden = true
  fire('visibilitychange')
  fire('blur')
  await delayed
  controls({forward: false})
  assert.equal(calls.filter(c => c.url === '/live/pause').length, 1)
  document.hidden = false
  await fire('visibilitychange')
  controls({forward: true})
  assert.equal(el('drive-vx').textContent, '0.30')
  assert.equal(el('enable').textContent, '锁定控制')
  assert.ok(!calls.some(c => c.url === '/live/disable'))
  fire('blur')
  fire('pagehide')
  assert.equal(calls.at(-1).url, '/live/disable')
  assert.equal(calls.at(-1).options.keepalive, true)
})

test('drive speed changes no hardware until a new press, stays fixed while held and resets on lock', async () => {
  const {el, text, calls, down, up, runTimers} = await enabledPanel()
  assert.equal(el('drive-vx').textContent,'0.12')
  const before = calls.length
  el('drive-normal').click()
  assert.equal(calls.length,before)
  assert.deepEqual(text('drive-vx', 'drive-vy', 'drive-yaw'), ['0.30', '0.16', '31.5'])
  await down('KeyW')
  assert.equal(calls.at(-1).body.profile,'normal')
  assert.equal(el('drive-brisk').disabled,true)
  el('drive-brisk').click()
  assert.equal(el('drive-vx').textContent,'0.30')
  await runTimers(90)
  assert.equal(calls.at(-1).body.profile,undefined)
  await up('KeyW')
  el('drive-brisk').click()
  assert.equal(el('drive-vx').textContent,'0.48')
  await el('enable').onclick()
  await tick()
  assert.equal(el('drive-vx').textContent,'0.12')
})

test('W + Z steers a single live hold and releasing either key preserves the other', async () => {
  const {controls, calls, down, up, fire, poll, runTimers} = await enabledPanel()
  await down('KeyW')
  const token = calls.at(-1).body.token
  await poll({allowed:['stop']})
  controls({'turn-left': true, 'stand-down': false})
  down('KeyZ')
  await fire('keydown','KeyZ',{repeat:true})
  assert.equal(calls.at(-1).url, '/live/steer')
  assert.deepEqual(calls.at(-1).body,{token,revision:1,direction:'forward+turn-left'})
  await runTimers(90)
  assert.equal(calls.at(-1).url, '/live/api/jog/forward+turn-left')
  assert.deepEqual(calls.at(-1).body,{token,phase:'renew'})
  await up('KeyZ')
  assert.deepEqual(calls.at(-1).body,{token,revision:2,direction:'forward'})
  down('KeyZ')
  await up('KeyW')
  assert.deepEqual(calls.at(-1).body,{token,revision:4,direction:'turn-left'})
  await up('KeyZ')
  const movement = calls.filter(c=>c.url.includes('/jog/'))
  assert.deepEqual(movement.map(c=>c.url),['/live/api/jog/forward','/live/api/jog/forward+turn-left','/live/api/jog/turn-left'])
  assert.deepEqual(movement.at(-1).body,{phase:'stop',token})
})

for (const release of [false, true]) {
  test(`a pending turn is ${release ? 'discarded on release' : 'coalesced behind start'}`, async () => {
    const {calls, down, up, fire} = await enabledPanel()
    down('KeyW', 'KeyA', 'KeyC')
    if (release) up('KeyC', 'KeyA', 'KeyW')
    await tick()
    const changes = calls.filter(c => c.url.endsWith('/steer')).map(c => c.body.direction)
    assert.deepEqual(changes, release ? [] : ['forward+left+turn-right'])
    await fire('blur')
    assert.equal(calls.filter(c=>c.url.includes('/jog/')&&c.body.phase==='stop').length,1)
  })
}

function touch(button, pointerId) {
  const event = {pointerId, button:0, isPrimary:pointerId === 1}
  button.onpointerdown(event)
  return ({cancel = false} = {}) => {
    if (cancel) button.onpointercancel(event)
    button.onpointerup(event)
    if (!cancel) button.onlostpointercapture(event)
    button.onclick({detail:1})
    return tick()
  }
}

test('two touch contacts steer independently, cancellation never becomes a tap', async () => {
  const {button, calls, runTimers} = await enabledPanel({allowed:['forward','turn-left']})
  const release = touch(button('forward'), 1)
  const releaseTurn = touch(button('turn-left'), 2)
  await runTimers(90)
  assert.equal(calls.at(-1).body.direction,'forward+turn-left')
  await release()
  assert.equal(calls.at(-1).body.direction,'turn-left')
  await releaseTurn({cancel:true})
  assert.deepEqual(jogPhases(calls), ['start','stop'])
})

test('attitude contacts compose and released axes stay clear through delayed replies', async () => {
  const {button, commands} = await attitudePanel()
  const releaseYaw = touch(button('yaw-right'), 1)
  const releasePitch = touch(button('pitch-down'), 2)
  await tick()
  releaseYaw()
  await releasePitch()
  assert.deepEqual(commands(), [[0,-3],[3,-3],[3,0],[0,0]])
})

test('opposing keys cancel all held axes and cannot resume on release', async () => {
  const {calls, down, up, fire} = await enabledPanel()
  await down('KeyW')
  await down('KeyZ')
  await down('KeyS')
  up('KeyS')
  fire('keydown','KeyW',{repeat:true})
  await up('KeyW', 'KeyZ')
  assert.deepEqual(jogPhases(calls),['start','stop'])
  assert.equal(calls.filter(c=>c.url.endsWith('/steer')).length,1)
})

async function attitudePanel() {
  const data = {allowed:['pitch-up','pitch-down','yaw-left','yaw-right',
    'euler-neutral','body-reset','forward','raise-body'], acknowledged:true}
  const panel = await enabledPanel(data)
  const commands = () => panel.calls
    .filter(c => c.url.includes('/api/command/') || c.url === '/live/attitude')
    .map(c => c.url === '/live/attitude' ? [c.body.pitch, c.body.yaw] : c.url.split('/').at(-1))
  return {...panel, data, commands}
}

test('V remaps WASD to pitch and yaw, keeps combinations, and blocks all driving', async () => {
  const {el, controls, calls, commands, down, up, fire, poll, data} = await attitudePanel()
  await poll({allowed:[...data.allowed,'back','left','right','turn-left','turn-right']})
  fire('keydown','KeyV',{shiftKey:true})
  fire('keydown','KeyV',{isComposing:true})
  controls({forward: true})
  down('KeyV')
  fire('keydown','KeyV',{repeat:true})
  assert.equal(el('device-controls').dataset.mode,'pose')
  controls({forward: false})
  assert.deepEqual(commands(),[])
  for (const code of ['KeyZ','KeyC']) {
    down(code)
    up(code)
  }
  await down('KeyW', 'KeyA')
  down('KeyV')
  el('mode-walk').click()
  assert.equal(el('device-controls').dataset.mode,'pose')
  await up('KeyW')
  await up('KeyA')
  await down('KeyD', 'KeyS')
  await up('KeyD')
  await up('KeyS')
  assert.deepEqual(commands(),[[-3,0],[-3,3],[0,3],[0,0],[0,-3],[3,-3],[3,0],[0,0]])
  assert.equal(calls.some(c => c.url.includes('/jog/')),false)
})

test('mode changes wait for released keys, including a pending pointer tap', async () => {
  const {el, button, calls, commands, down, up, fire} = await attitudePanel()
  const w = button('forward')
  w.onpointerdown({button:0,pointerId:4})
  el('mode-pose').click()
  assert.equal(w.disabled,false)
  w.onpointercancel({pointerId:4})
  await down('KeyW', 'KeyV')
  await up('KeyW')
  assert.equal(w.disabled,false)
  el('mode-pose').click()
  assert.equal(el('device-controls').dataset.mode,'pose')
  fire('keydown','KeyW',{repeat:true})
  await up('KeyW')
  assert.deepEqual(commands(),[])
  assert.deepEqual(jogPhases(calls),['start','stop'])
})

for (const code of ['KeyV','KeyR']) {
  test(`${code} leaves Euler only after confirmed reset and never sends movement`, async () => {
    const {el, calls, commands, down, poll, data} = await attitudePanel()
    el('mode-pose').click()
    await poll({state:{fsm_id:15, process_state:0}})
    assert.equal(el('mode-walk').textContent,'复位后切回行走')
    data.confirmed = false
    await down(code, 'KeyW')
    assert.equal(el('device-controls').dataset.mode,'pose')
    data.confirmed = true
    await down(code)
    assert.equal(el('device-controls').dataset.mode,'walk')
    assert.deepEqual(commands(),['body-reset','body-reset'])
    assert.equal(calls.some(c=>c.url.includes('/jog/')),false)
  })
}

test('normal and brisk pose ramps are bounded, lock during use and reset on page exit', async () => {
  const {el, button, commands, down, up, fire, runTimers} = await attitudePanel()
  down('KeyV')
  assert.equal(el('pose-picker').hidden,false)
  assert.equal(el('pose-limit').textContent,'每轴 ±6.9°')
  await down('KeyW')
  assert.equal(el('pose-brisk').disabled,true)
  el('pose-brisk').click()
  await runTimers(50, 5)
  await up('KeyW')
  el('pose-brisk').click()
  assert.equal(el('pose-limit').textContent,'每轴 ±9.2°')
  assert.deepEqual(commands(),[[-3,0],[-6,0],[-9,0],[-12,0],[0,0]])
  button('yaw-right').onpointerdown({pointerId:1,button:0})
  await tick()
  await runTimers(45, 5)
  button('yaw-right').onpointerup({pointerId:1})
  await tick()
  assert.deepEqual(commands().slice(5),[[0,-4],[0,-8],[0,-12],[0,-16],[0,0]])
  fire('pagehide')
  assert.equal(el('pose-limit').textContent,'每轴 ±6.9°')
})

test('fine WASD ramps independently, saturates, and sends no stale steps after release', async () => {
  const {el, commands, down, up, runTimers} = await attitudePanel()
  down('KeyV')
  el('pose-fine').click()
  await down('KeyW')
  await runTimers(70, 2)
  await down('KeyA')
  await runTimers(70)
  assert.deepEqual(commands(),[[-1,0],[-2,0],[-3,0],[-3,1],[-4,2]])
  await up('KeyW')
  await runTimers(70, 12)
  assert.deepEqual(commands().slice(5),[[0,2],[0,3],[0,4],[0,5],[0,6],[0,7],[0,8]])
  await up('KeyA')
  await runTimers(70)
  assert.deepEqual(commands().slice(12),[[0,0]])
})

test('a slow reply cannot queue ramp ticks, and stale input cancels the next tick', async () => {
  const {commands, down, up, poll, runTimers} = await attitudePanel()
  down('KeyJ')
  runTimers(70)
  down('KeyU')
  await up('KeyU', 'KeyJ')
  assert.deepEqual(commands(),[[-3,0],[0,0]])
  await down('KeyL')
  await poll({input_epoch: 1})
  await runTimers(100)
  assert.deepEqual(commands(),[[-3,0],[0,0],[3,0]])
})

test('pitch and yaw coalesce and return to zero on final release without leaving Euler', async () => {
  const {controls, commands, down, up, fire} = await attitudePanel()
  down('KeyJ', 'KeyU')
  await fire('keydown','KeyU',{repeat:true})
  controls({forward: false, 'raise-body': false, 'yaw-right': true})
  await up('KeyJ')
  await up('KeyU')
  assert.deepEqual(commands(),[[-3,0],[-3,3],[0,3],[0,0]])
  controls({'body-reset': true})
})

test('R exits a held attitude and opposite keys center without reviving the old key', async () => {
  const {commands, down, up} = await attitudePanel()
  await down('KeyU', 'KeyO')
  up('KeyO', 'KeyU')
  down('KeyJ', 'KeyR')
  await up('KeyJ')
  assert.deepEqual(commands(),[[0,3],[0,0],[-3,0],'body-reset'])
})

test('blur drops queued attitude changes and late releases', async () => {
  const {commands, down, up, fire} = await attitudePanel()
  down('KeyU', 'KeyJ')
  await fire('blur')
  up('KeyU', 'KeyJ')
  assert.deepEqual(commands(),[[0,3]])
})

test('background stop blocks new movement but keeps status and stop available', async () => {
  const data = {}
  const {el, controls, calls, down, up, poll} = await enabledPanel(data)
  await down('KeyW')
  data.stop_pending = true
  await up('KeyW')
  controls({forward: false, stop: true})
  assert.equal(el('live-warning').textContent, '正在停止移动')
  down('KeyW')
  await poll({stop_pending:false})
  controls({forward: true})
  assert.equal(el('live-warning').textContent, '')
  assert.deepEqual(jogPhases(calls), ['start','stop'])
})

for (const [reason, gap] of Object.entries({
  focus: {timing:{interruptions_60s:3}},
  heartbeat: {failPoll:true},
  feedback: {paused:true, armed:false, input_epoch:1, state:null, allowed:[], timing:{last_interruption_ms:781}},
})) {
  test(`${reason} gap stops held input and requires a fresh press with the same lease`, async () => {
    const data = {sport_frames:1500, lowstate:{frames:1201, fresh:true, age_ms:1120}}
    const {el, text, controls, calls, down, up, fire, poll} = await enabledPanel(data)
    assert.deepEqual(text('low-rate','low-age'), ['—','1120 ms 前'])
    await down('KeyW')
    const start = calls.at(-1)
    assert.equal(start.url, '/live/api/jog/forward')
    assert.equal(start.options.headers['X-AS2-Lease'], 'test-key')
    if (reason === 'focus') {
      await fire('blur')
      controls({forward:false})
    }
    await poll(gap)
    await tick()
    assert.deepEqual(jogPhases(calls), ['start','stop'])
    Object.assign(data, {failPoll:false, paused:false, armed:true, input_epoch:1, input_reason:reason,
      state:{fsm_id:3, process_state:0}, allowed:['forward']})
    if (reason === 'focus') {
      controls({forward:false})
      assert.ok(calls.some(c => c.url === '/live/pause'))
      assert.equal(el('sport-interruptions').textContent, '3 次')
      assert.equal(calls.at(-1).options.headers['X-AS2-Background'], '1')
      assert.equal(calls.find(c => c.options.headers?.['X-AS2-Background']).options.headers['X-AS2-Reset-Input'], '1')
      fire('focus')
      controls({forward:false})
      await tick()
    } else {
      assert.equal(el('permission').textContent, '控制已保留 · 动作暂停')
      controls({forward:false, stop:true})
      await poll()
    }
    const headers = calls.at(-1).options.headers
    assert.equal(headers['X-AS2-Lease'], 'test-key')
    assert.equal(headers['X-AS2-Background'], undefined)
    if (gap.failPoll) assert.equal(headers['X-AS2-Reset-Input'], '1')
    assert.ok(!el('notice').textContent)
    controls({forward:true})
    fire('keydown', 'KeyW', {repeat:true})
    assert.equal(calls.filter(c => c.url === '/live/api/jog/forward').length, 2)
    assert.deepEqual(jogPhases(calls), ['start','stop'])
    up('KeyW')
    await down('KeyW')
    assert.equal(calls.at(-1).options.headers['X-AS2-Input-Epoch'], '1')
    assert.deepEqual(jogPhases(calls), ['start','stop','start'])
    assert.equal(calls.filter(c => c.url === '/live/enable').length, 1)
    assert.ok(!calls.some(c => c.url === '/live/disable'))
    await poll({connected:false, armed:false, state:null})
    assert.equal(el('permission').textContent, '控制已锁定')
  })
}

test('live controls omit body translation and roll even with a valid lease', async () => {
  const {el, button, controls, calls, down, up, fire} = await setup()
  controls({forward: false})
  down('KeyW')
  assert.deepEqual(calls.map(c => c.url), ['/live/status'])
  await enableControl(el, true)
  controls({forward: true})
  assert.deepEqual(calls.find(c => c.url === '/live/enable').body, {seat_only:false})
  for (const command of ['body-forward','body-back','body-left','body-right','roll-left','roll-right'])
    assert.equal(button(command), undefined)
  for (const code of ['KeyT','KeyG','KeyF','KeyH','KeyI','KeyK']) {
    down(code)
    up(code)
  }
  await tick()
  assert.equal(calls.some(c => c.url.includes('/api/')), false)
  await fire('pagehide')
  assert.equal(el('consent').checked, false)
  controls({forward: false})
})

test('Esc uses the current exit once while Space never stands the robot up', async () => {
  const data = {state: {fsm_id: 23, process_state: 0}, allowed:['exit-sit'],
    escape:{kind:'exit',mode:23,version:8,label:'退出坐姿',sdk:'Sit(False)'}}
  const {el, button, calls, down, fire} = await setup(data)
  down('Escape')
  assert.ok(!calls.some(c => c.url === '/live/escape'))
  await enableControl(el)
  assert.equal(el('escape-label').textContent, '退出坐姿')
  assert.equal(button('emergency-stop').title, 'Sit(False)')
  down('Space')
  fire('keydown','Escape',{repeat:true})
  fire('keydown','Escape',{target:{closest(){return true}}})
  assert.ok(!calls.some(c => c.url === '/live/escape' || c.url.endsWith('/command/stop')))
  await down('Escape', 'Escape')
  const exits = calls.filter(c => c.url === '/live/escape')
  assert.equal(exits.length,1)
  assert.deepEqual(exits[0].body, {mode:23,version:8})
  assert.equal(exits[0].options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(calls.some(c => c.url.endsWith('/disable')),false)
  assert.equal(el('permission').textContent,'真机控制已启用')
})

for (const [kind,key] of [['lock','Escape'],['stop','Escape'],['stop','Space']]) {
  test(`${key} issues only ${kind} when instructed by the current mode`, async () => {
    const {calls, down} = await enabledPanel({escape:{kind,label:'测试'}})
    await down(key)
    const sent = calls.map(c => c.url).filter(url => !['/live/status','/live/enable'].includes(url))
    assert.deepEqual(sent, [kind === 'stop' ? '/live/api/command/stop' : '/live/disable'])
  })
}

test('a persistent sit exposes limited authorization and M takes the checked exit path', async () => {
  const data = {state:{fsm_id:23,process_state:1,sit_phase:'held'}, check_sit:true, allowed:['stop'], acknowledged:false,
    error:'坐姿查询超时（450 ms），未发送起身指令',
    seat_only:true, escape:{kind:'exit',mode:23,version:7,label:'退出坐姿',sdk:'Sit(False)'}}
  const {el, controls, calls, down} = await setup(data)
  assert.equal(el('enable').textContent,'授权退出坐姿')
  await enableControl(el)
  assert.equal(calls.find(c=>c.url==='/live/enable').body.seat_only,true)
  controls({forward: false, 'exit-sit': true})
  assert.equal(el('posture').textContent,'坐姿')
  assert.equal(el('live-warning').textContent, '')
  await down('KeyM')
  assert.equal(calls.filter(c=>c.url==='/live/escape').length,1)
  assert.match(el('notice').textContent,/坐姿查询超时/)
  assert.ok(!calls.some(c=>c.url==='/live/disable'))
  assert.equal(el('permission').textContent,'仅限退出坐姿')
  controls({forward: false})
  data.acknowledged = true
  await down('KeyM')
  assert.equal(calls.filter(c=>c.url==='/live/escape').length,2)
  assert.ok(calls.some(c=>c.url==='/live/disable'))
  assert.ok(!calls.some(c=>c.url.endsWith('/command/stop')))
})

test('a held sit stays distinct from entering, unverified and exiting without automatic commands', async () => {
  const seated = sit_phase => ({state:{fsm_id:23, process_state:1, sit_phase}, allowed:['stop']})
  const {el, controls, calls, poll} = await setup(seated('entering'))
  assert.equal(el('posture').textContent,'坐下中')
  controls({'exit-sit': false})
  for (const [phase,label] of [['unverified','坐姿 · 待核实'],['held','坐姿'],['exiting','已请求退出坐姿']]) {
    await poll(seated(phase))
    assert.equal(el('posture').textContent,label)
  }
  assert.ok(calls.every(c=>c.url==='/live/status'))
})

test('sit and rise use separate keys and never invoke lie down', async () => {
  const {el, controls, calls, down, poll} = await setup({allowed:['sit','stand-down']})
  controls({sit: false})
  await enableControl(el, true)
  controls({sit: true, 'exit-sit': false})
  await down('KeyN')
  await poll({allowed: ['exit-sit'], state: {fsm_id: 23, process_state: 0}})
  assert.equal(el('posture').textContent, '坐姿')
  controls({sit: false, 'exit-sit': true})
  await down('Digit2', 'KeyM')
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')).map(c => c.url),
    ['/live/api/command/sit', '/live/api/command/exit-sit'])
  await poll({state:{fsm_id:1, process_state:0}})
  assert.equal(el('posture').textContent, '趴下')
})

test('offline keyboard never calls WebRTC', async () => {
  const {calls, down} = await setup({}, {real:false})
  await down('Digit2')
  assert.deepEqual(calls.map(c => c.url), ['/api/status','/api/command/stand-down'])
})
