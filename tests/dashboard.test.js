// Real SFCs in an isolated DOM. No network, SDK or hardware.
const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const vm = require('node:vm')
const root = path.resolve(__dirname, '../frontend')
const frontend = require('node:module').createRequire(path.join(root, 'package.json'))
const {Window} = frontend('happy-dom')
const tick = () => new Promise(resolve => setImmediate(resolve))
let bundle

test.before(async () => {
  const {build} = frontend('vite')
  const vue = frontend('@vitejs/plugin-vue').default
  const result = await build({
    root, define:{'process.env.NODE_ENV':'"production"'}, resolve:{dedupe:['three','vue-router']}, configFile:false, plugins:[vue()], logLevel:'error',
    build:{
      lib:{entry:path.join(root, 'tests/control.js'), name:'fixture', formats:['iife']},
      write:false, minify:false,
    },
  })
  bundle = new vm.Script(result[0].output[0].code)
})

function dispatch(element, type, props = {}) {
  const {Event} = element.ownerDocument.defaultView
  element.dispatchEvent(Object.assign(new Event(type, {bubbles:true, cancelable:true}), props))
}

async function setup(telemetry = {}, {real = true, clock = performance, sticks} = {}) {
  const window = new Window({url:'http://127.0.0.1:8765/'})
  const {document} = window
  const calls = [], timers = new Set(), intervals = new Map()
  const el = id => document.getElementById(id)
  const config = {
    speeds:{fine:[.12,.08,.25], normal:[.30,.16,.55], brisk:[.48,.24,.85]},
    poses:{
      fine:{step:.4,limit:8,interval:25}, normal:{step:1,limit:12,interval:25}, brisk:{step:1.25,limit:16,interval:25},
    },
    bindings:{
      Heart:['W','比心','gesture'], GetVolume:['G','查询音量','read'], HandStand:['3','前腿倒立','stance',8],
    },
  }
  Object.defineProperty(document, 'hidden', {writable:true, value:false})
  Object.defineProperty(document, 'visibilityState', {get:() => document.hidden ? 'hidden' : 'visible'})
  document.hasFocus = () => true
  window.navigator.getGamepads = () => sticks?.pads || []
  window.HTMLElement.prototype.setPointerCapture = () => {}
  window.HTMLCanvasElement.prototype.getContext = () => ({drawImage(){}})
  window.HTMLVideoElement.prototype.requestVideoFrameCallback = function(fn) { this.next = fn; return 1 }
  window.HTMLVideoElement.prototype.cancelVideoFrameCallback = function() { this.next = null }
  Object.defineProperty(window,'performance',{value:clock})
  Object.assign(window, {
    requestAnimationFrame(fn){if(sticks)sticks.frame=fn;return 1},
    cancelAnimationFrame(){if(sticks)sticks.frame=null},
    setInterval(fn,delay){intervals.set(delay,fn);return delay},
    clearInterval(delay){intervals.delete(delay)},
    setTimeout(fn, delay){const timer = {fn,delay}; timers.add(timer); return timer},
    clearTimeout(timer){timers.delete(timer)},
    async createImageBitmap(){return {width:960, height:540, close(){}}},
    async fetch(url, options = {}) {
      if (url.startsWith('/as2/')) throw Error('no WebGL')
      calls.push({url, options, body:options.body && JSON.parse(options.body)})
      if (url === '/api/camera/frame') return {ok:true, headers:{get:()=>'image/jpeg'}, blob:async () => ({})}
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
  const context = vm.createContext(window)
  bundle.runInContext(context)
  const mode = real === 'camera' ? real : real ? 'drive' : 'onboard'
  const mount = () => window.fixture.mount(mode, config)
  const {rtc, unmount} = mount()
  if (sticks) {
    sticks.nodes = [...document.querySelectorAll('[data-stick]')]
    for (const node of sticks.nodes) node.getBoundingClientRect = () => ({left:0,top:0,width:100,height:100})
  }
  const fire = (name, code, props = {}) => {
    if (name === 'visibilitychange') document.dispatchEvent(new window.Event(name))
    else if (name.startsWith('key')) dispatch(el('device-controls'), name, {code, ...props})
    else window.dispatchEvent(new window.Event(name))
    return tick()
  }
  async function runTimers(ms, count = 1) {
    for (let i = 0; i < count; i++) {
      for (const timer of [...timers]) if (timer.delay <= ms && timers.delete(timer)) timer.fn()
      await tick()
    }
  }
  await tick()
  async function poll(update) {
    Object.assign(telemetry, update)
    await intervals.get(350)?.()
    await tick()
  }
  const button = name => document.querySelector('.keyboard-key[data-command="' + name + '"]') || undefined
  function controls(expected) {
    for (const [name, enabled] of Object.entries(expected))
      assert.equal(button(name).disabled, !enabled, name)
  }
  const text = (...ids) => ids.map(id => el(id).textContent)
  const keys = type => (...codes) => Promise.all(codes.map(code => fire(type, code)))
  return {window, el, calls, fire, document, runTimers, poll, button, rtc, unmount, mount, intervals,
    text, controls, down:keys('keydown'), up:keys('keyup')}
}

test('preview stays off across reloads until explicitly re-enabled', async () => {
  const data = {connected:false}
  const {el, unmount, mount, poll} = await setup(data)
  el('camera-toggle').click()
  await tick()
  assert.equal(el('camera-toggle').textContent, '自动预览已关闭')
  unmount()
  const {rtc} = mount()
  rtc.video = test.mock.fn()
  await tick()
  data.connected = true
  await poll()
  assert.equal(el('camera-toggle').textContent, '开启视频')
  assert.equal(el('camera-status').textContent, '已关闭')
  assert.ok(!rtc.video.mock.calls.some(({arguments:[active]}) => active))
})

test('live video follows browser stream changes and holds the last frame through feedback gaps', async () => {
  const data = {connected:false}
  const {el,rtc,fire,document,runTimers,poll,calls,window} = await setup(data)
  const frame = el('camera-frame'), status = el('camera-status'), toggle = el('camera-toggle')
  const subscriptions = []
  rtc.video = active => subscriptions.push(active)
  data.connected = true
  await poll()
  Object.defineProperty(frame, 'srcObject', {writable:true, value:null})
  window.MediaStream = class {getTracks(){return []}}
  window.WebSocket = class {close(){}}
  window.RTCPeerConnection = class {
    createDataChannel(){return {}}
    addTransceiver(){}
    close(){}
  }
  rtc.connect().catch(()=>{})
  await tick()
  assert.equal(subscriptions.at(-1), true)
  assert.equal(frame.srcObject, rtc.stream)
  frame.next()
  await runTimers(550)
  assert.equal(status.dataset.state, 'stale')
  assert.equal(frame.hidden, false)
  await poll()
  frame.next()
  await tick()
  assert.equal(status.dataset.state, 'online')
  toggle.click()
  await tick()
  assert.equal(subscriptions.at(-1), false)
  assert.equal(frame.hidden, true)
  rtc.close()
  rtc.connect().catch(()=>{})
  await tick()
  assert.equal(frame.srcObject, null)
  toggle.click()
  await tick()
  assert.equal(frame.srcObject, rtc.stream)
  document.hidden = true
  await fire('visibilitychange')
  assert.equal(frame.srcObject, null)
  document.hidden = false
  await fire('visibilitychange')
  assert.equal(frame.srcObject, rtc.stream)
  data.connected = false
  await poll()
  assert.equal(frame.srcObject, null)
  assert.ok(!calls.some(c=>c.url.includes('camera')))
})

test('standalone DDS preview keeps using JPEG and stops polling when hidden', async () => {
  const {el, calls, fire, runTimers} = await setup({}, {real:'camera'})
  const frame = el('camera-frame')
  assert.equal(frame.width, 960)
  assert.equal(frame.hidden, false)
  await fire('pagehide')
  await runTimers(1000)
  assert.deepEqual(calls.map(c=>c.url), ['/api/camera/frame'])
})

const jogPhases = calls => calls.filter(c => c.url.includes('/jog/')).map(c => c.body.phase)

async function enableControl(el) {
  el('consent').click()
  await tick()
  el('enable').click()
  await tick()
}

async function enabledPanel(data = {}, sticks = null) {
  const panel = await setup(data, {sticks})
  await enableControl(panel.el)
  return panel
}

test('dual sticks share a leased four-axis stream and stop on final release', async () => {
  const sticks = {}
  const {el,calls,fire,runTimers} = await setup({allowed:['forward','left','turn-left','stop']},{sticks})
  assert.equal(el('stick-toggle').disabled,true)
  await enableControl(el)
  el('stick-toggle').click()
  await tick()
  assert.equal(el('sticks').hidden,false)
  const [left,right] = sticks.nodes
  const event = {button:0,clientX:25,clientY:25,pointerId:1,preventDefault(){}}
  dispatch(left, 'pointerdown', event)
  await tick()
  fire('keydown','KeyZ')
  dispatch(right, 'pointerdown', {...event,pointerId:2})
  await runTimers(50)
  dispatch(right, 'pointerup', {pointerId:2})
  await runTimers(50)
  dispatch(left, 'pointerup', event)
  await tick()
  const sent = calls.filter(c=>c.url.includes('jog/') || c.url.endsWith('/wireless'))
  assert.deepEqual(sent.map(c=>c.url),['/live/wireless','/live/wireless','/live/wireless','/live/api/jog/stop'])
  const v = 1 / Math.sqrt(2)
  assert.deepEqual(sent.slice(0,3).map(c=>c.body.revision),[0,1,2])
  assert.deepEqual(sent[1].body.axes,[-v,v,-v,v])
  assert.deepEqual(sent[2].body.axes,[-v,v,0,0])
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
  assert.equal(calls.filter(c=>c.url==='/live/wireless').length,1)
  pad.connected = false
  await fire('gamepaddisconnected')
  pad.connected = true
  fire('gamepadconnected')
  assert.deepEqual(jogPhases(calls),['stop'])
  assert.equal(sticks.frame,null)
})

test('Shift actions require confirmation, never jog, and cancel on stale input', async () => {
  const data = {shortcuts: ['Heart', 'HandStand', 'GetVolume']}
  const {el, calls, fire, poll} = await setup(data)
  const shift = code => fire('keydown', code, {shiftKey: true})
  await shift('KeyW')
  assert.ok(!el('sdk-dialog').open)
  await enableControl(el)
  await shift('KeyW')
  assert.equal(el('sdk-title').textContent, '比心')
  fire('keydown', 'KeyW')
  el('sdk-cancel').click()
  await shift('Digit3')
  assert.ok(el('sdk-dialog').open)
  data.input_epoch = 1
  await poll()
  assert.ok(!el('sdk-dialog').open)
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')), [])
  data.state = {fsm_id: 8, process_state: 0}
  await poll()
  await shift('Digit3')
  assert.equal(el('sdk-title').textContent, '退出前腿倒立')
  dispatch(el('sdk-form'),'submit')
  await tick()
  const sent = calls.filter(c => c.url.includes('/api/'))
  assert.equal(sent.length, 1)
  assert.equal(sent[0].url, '/live/api/shortcut/HandStand')
  assert.equal(sent[0].options.headers['X-AS2-Confirm'], 'HandStand')
  assert.deepEqual(sent[0].body, {enter: false})
  await shift('KeyG')
  await tick()
  assert.ok(calls.some(c => c.url === '/live/api/shortcut/GetVolume'))
})

test('connected panel replaces the credentials form and keeps lock and disconnect separate', async () => {
  const data = {connected:false, state:{fsm_id:3, process_state:0, rpy_deg:[-0.78, 0.14, -0.38]}}
  const {el, calls, rtc} = await setup(data)
  const key = 'a'.repeat(32)
  Object.assign(rtc, {
    connect: test.mock.fn(async () => Object.assign(data, {connected:true})),
    close: test.mock.fn(async () => Object.assign(data, {connected:false, state:null})),
  })
  el('target').value = '192.168.1.96'
  el('key').value = key
  for (const id of ['key','target']) dispatch(el(id),'input')
  dispatch(el('live-form'),'submit')
  await tick()
  assert.deepEqual(rtc.connect.mock.calls.map(call => ({...call.arguments[0]})), [{target:'192.168.1.96', source:'', key}])
  assert.equal(el('key').value, '')
  assert.equal(el('live-form').hidden, true)
  assert.equal(el('robot-address').textContent, '192.168.1.96')
  assert.equal(el('link-state').textContent, '已连接')
  assert.equal(el('sport-roll').textContent, '-0.78°')
  assert.equal(el('disconnect').disabled, false)
  await enableControl(el)
  assert.equal(el('disconnect').disabled, true)
  assert.equal(el('enable').textContent, '锁定控制')
  assert.equal(el('permission').textContent, '真机控制已启用')
  el('enable').click()
  await tick()
  assert.equal(el('disconnect').disabled, false)
  assert.equal(rtc.close.mock.callCount(), 0)
  el('disconnect').click()
  await tick()
  assert.equal(rtc.close.mock.callCount(), 1)
  assert.ok(!JSON.stringify(calls).includes(key))
  assert.equal(el('live-form').hidden, false)
  assert.equal(el('robot-address').textContent, '')
  assert.equal(el('telemetry').hidden, true)
  assert.equal(el('access-controls').hidden, true)
})

test('leaving while authorization is pending retires the eventual grant and poller', async () => {
  const {el, unmount, intervals, calls} = await setup()
  el('consent').click()
  await tick()
  el('enable').click()
  unmount()
  await tick()
  assert.equal(intervals.has(350), false)
  assert.deepEqual(calls.map(c => c.url), ['/live/status','/live/enable','/live/disable'])
  assert.equal(calls.at(-1).options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(calls.at(-1).options.keepalive, true)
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
  await tick()
  assert.equal(calls.at(-1).url, '/live/disable')
  assert.equal(calls.at(-1).options.keepalive, true)
})

test('drive speed changes no hardware until a new press, stays fixed while held and resets on lock', async () => {
  const {el, text, calls, down, up, runTimers} = await enabledPanel()
  assert.equal(el('drive-vx').textContent,'0.12')
  const before = calls.length
  el('drive-normal').click()
  await tick()
  assert.equal(calls.length,before)
  assert.deepEqual(text('drive-vx', 'drive-vy', 'drive-yaw'), ['0.30', '0.16', '31.5'])
  await down('KeyW')
  assert.equal(calls.at(-1).body.profile,'normal')
  assert.equal(el('drive-brisk').disabled,true)
  el('drive-brisk').click()
  await tick()
  assert.equal(el('drive-vx').textContent,'0.30')
  await runTimers(90)
  assert.equal(calls.at(-1).body.profile,undefined)
  await up('KeyW')
  el('drive-brisk').click()
  await tick()
  assert.equal(el('drive-vx').textContent,'0.48')
  el('enable').click()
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
  dispatch(button, 'pointerdown', event)
  return ({cancel = false} = {}) => {
    if (cancel) dispatch(button, 'pointercancel', event)
    dispatch(button, 'pointerup', event)
    if (!cancel) dispatch(button, 'lostpointercapture', event)
    dispatch(button, 'click', {detail:1})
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
  const {button, commands, advance} = await attitudePanel()
  const releaseYaw = touch(button('yaw-right'), 1)
  const releasePitch = touch(button('pitch-down'), 2)
  await tick()
  await advance(2)
  releaseYaw()
  await advance(20)
  assert.deepEqual(commands().at(-1), [12,0])
  await releasePitch()
  await advance(25)
  assert.deepEqual(commands().at(-1), [0,0])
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

async function attitudePanel(sticks) {
  const data = {allowed:['pitch-up','pitch-down','yaw-left','yaw-right',
    'euler-neutral','body-reset','forward','raise-body'], acknowledged:true}
  const panel = await setup(data,{sticks,clock:{now:()=>0}})
  await enableControl(panel.el)
  const commands = () => panel.calls
    .filter(c => c.url.includes('/api/command/') || c.url === '/live/attitude')
    .map(c => c.url === '/live/attitude' ? [c.body.pitch, c.body.yaw] : c.url.split('/').at(-1))
  return {...panel, data, commands, advance:(n=1)=>panel.runTimers(25,n)}
}

test('V remaps WASD to pitch and yaw, keeps combinations, and blocks all driving', async () => {
  const {el, controls, calls, commands, down, up, fire, poll, data, advance} = await attitudePanel()
  await poll({allowed:[...data.allowed,'back','left','right','turn-left','turn-right']})
  fire('keydown','KeyV',{shiftKey:true})
  fire('keydown','KeyV',{isComposing:true})
  controls({forward: true})
  down('KeyV')
  fire('keydown','KeyV',{repeat:true})
  await tick()
  assert.equal(el('device-controls').dataset.mode,'pose')
  assert.equal(el('action-groups').querySelector('[data-command=forward]'), null)
  assert.deepEqual(commands(),[])
  for (const code of ['KeyZ','KeyC']) {
    down(code)
    up(code)
  }
  await down('KeyW', 'KeyA')
  down('KeyV')
  el('mode-walk').click()
  await tick()
  assert.equal(el('device-controls').dataset.mode,'pose')
  await advance()
  assert.deepEqual(commands().at(-1),[-2,1])
  await up('KeyW','KeyA')
  await advance(20)
  assert.deepEqual(commands().at(-1),[0,0])
  await down('KeyD', 'KeyS')
  await advance()
  assert.deepEqual(commands().at(-1),[1,-2])
  await up('KeyD','KeyS')
  await advance(20)
  assert.deepEqual(commands().at(-1),[0,0])
  assert.equal(calls.some(c => c.url.includes('/jog/')),false)
})

test('mode changes wait for released keys, including a pending pointer tap', async () => {
  const {el, button, calls, commands, down, up, fire} = await attitudePanel()
  const w = button('forward')
  dispatch(w, 'pointerdown', {button:0,pointerId:4})
  el('mode-pose').click()
  await tick()
  assert.equal(w.disabled,false)
  dispatch(w, 'pointercancel', {pointerId:4})
  await down('KeyW', 'KeyV')
  await up('KeyW')
  assert.equal(w.disabled,false)
  el('mode-pose').click()
  await tick()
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

function checkRamp(samples, from, to, step) {
  assert.ok(samples.length > 4)
  for (const value of samples) {
    const change = (value - from) * Math.sign(to - from)
    assert.ok(Math.abs(change - Math.min(step, Math.abs(to-from))) < 1e-9, JSON.stringify(samples))
    from = value
  }
  assert.equal(from, to)
}

for (const [profile, limit, step] of [['fine',8,.4], ['normal',12,1], ['brisk',16,1.25]]) {
  test(profile+' ramp holds, eases back to zero and keeps the profile locked until centered', async () => {
    const {el, commands, down, up, fire, advance} = await attitudePanel()
    await down('KeyV')
    el('pose-'+profile).click()
    await tick()
    assert.equal(el('pose-limit').textContent,'每轴 ±'+(limit*1.8/Math.PI).toFixed(1)+'°')
    await down('KeyW')
    await advance(40)
    checkRamp(commands().map(c=>c[0]),0,-limit,step)
    const held = commands().length
    await up('KeyW')
    assert.equal(el('pose-brisk').disabled,true)
    await advance(40)
    checkRamp(commands().slice(held).map(c=>c[0]),-limit,0,step)
    assert.equal(el('pose-brisk').disabled,false)
    await fire('pagehide')
    assert.equal(el('pose-limit').textContent,'每轴 ±6.9°')
  })
}

test('native axes ignore gamepad drift and retain fractional travel independently of keyboard mode', async () => {
  const pad = {index:0,mapping:'standard',connected:true,axes:[0,0,0,-.5]}
  const sticks = {pads:[pad]}
  const {el, calls, commands, down, runTimers} = await attitudePanel(sticks)
  await down('KeyV')
  el('pad-toggle').click()
  const move = y => {pad.axes[3]=y;sticks.frame()}
  const samples = () => calls.filter(c=>c.url==='/live/wireless').map(c=>c.body.axes.map(v=>Number(v.toFixed(8))))
  move(-.12)
  move(.06)
  assert.deepEqual(samples(),[])
  move(-.31)
  await tick()
  move(.54)
  await runTimers(50)
  assert.deepEqual(samples(),[[0,0,0,.25],[0,0,0,-.5]])
  move(0)
  await tick()
  assert.deepEqual(jogPhases(calls),['stop'])
  assert.deepEqual(commands(),[])
})

test('screen stick coalesces samples during a delayed reply, including small deflections', async () => {
  const sticks = {}
  const {el, calls, runTimers, window} = await attitudePanel(sticks)
  el('stick-toggle').click()
  await tick()
  const right = sticks.nodes[1]
  const move = (type,x,y) => dispatch(right,type,{button:0,pointerId:1,clientX:50+x*29,clientY:50+y*29})
  const fetch = window.fetch
  let reply
  const gate = new Promise(resolve=>{reply=resolve})
  window.fetch = async (...args) => {const response = await fetch(...args);await gate;return response}
  move('pointerdown',0,-.125)
  move('pointermove',-1,0)
  move('pointermove',.5,-.25)
  await runTimers(50)
  const samples = () => calls.filter(c=>c.url==='/live/wireless').map(c=>c.body.axes.map(v=>Number(v.toFixed(8))))
  assert.deepEqual(samples(),[[0,0,0,.125]])
  reply()
  await tick()
  await runTimers(50)
  assert.deepEqual(samples().at(-1),[0,0,.5,.25])
  move('pointerup',0,0)
  assert.deepEqual(jogPhases(calls),['stop'])
})

test('pressing again during return retargets from the last angle, with no queued zero', async () => {
  const {commands, down, up, advance} = await attitudePanel()
  await down('KeyJ')
  await advance(30)
  await up('KeyJ')
  await advance(4)
  const partial = commands().at(-1)[0]
  assert.ok(partial < 0 && partial > -12)
  await down('KeyJ')
  await advance(1)
  assert.equal(commands().at(-1)[0],partial - 1)
  await advance(25)
  assert.ok(commands().every(([pitch])=>pitch<0))
  assert.deepEqual(commands().at(-1),[-12,0])
})

test('a failed acknowledgement cancels the remaining return', async () => {
  const {commands, down, up, advance, data} = await attitudePanel()
  await down('KeyU')
  await advance(30)
  await up('KeyU')
  data.acknowledged = false
  await advance()
  const sent = commands()
  assert.deepEqual(sent.at(-1),[0,11])
  await advance(30)
  assert.deepEqual(commands(),sent)
})

test('expired input cancels a pending return instead of replaying it', async () => {
  const {commands, down, up, poll, advance} = await attitudePanel()
  await down('KeyL')
  await advance(5)
  await up('KeyL')
  await poll({input_epoch:1})
  const sent = commands()
  await advance(25)
  assert.deepEqual(commands(),sent)
  assert.deepEqual(sent.at(-1),[6,0])
})

test('pitch and yaw release independently without leaving Euler', async () => {
  const {controls, commands, down, up, fire, advance} = await attitudePanel()
  down('KeyJ','KeyU')
  await fire('keydown','KeyU',{repeat:true})
  controls({forward:false, 'raise-body':false, 'yaw-right':true})
  await advance(30)
  assert.deepEqual(commands().at(-1),[-12,12])
  await up('KeyJ')
  await advance(25)
  assert.deepEqual(commands().at(-1),[0,12])
  await up('KeyU')
  await advance(25)
  assert.deepEqual(commands().at(-1),[0,0])
  controls({'body-reset':true})
})

test('opposite keys center and R exits without replaying queued angles', async () => {
  const {commands, down, up, advance} = await attitudePanel()
  await down('KeyU','KeyO')
  await up('KeyO','KeyU')
  await advance(20)
  assert.deepEqual(commands().at(-1),[0,0])
  await down('KeyJ')
  await down('KeyR')
  await up('KeyJ')
  await advance(25)
  assert.deepEqual(commands().slice(-2),[[-1,0],'body-reset'])
})

test('blur drops queued attitude changes and late releases', async () => {
  const {commands, down, up, fire, advance} = await attitudePanel()
  down('KeyU','KeyJ')
  await fire('blur')
  await up('KeyU','KeyJ')
  await advance(25)
  assert.deepEqual(commands(),[[0,1]])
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
  await enableControl(el)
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
  dispatch(el('target'),'keydown',{code:'Escape'})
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
  await enableControl(el)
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
