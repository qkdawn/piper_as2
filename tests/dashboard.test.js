// No network, browser, SDK or hardware. Exercise the UI's control routes and lock.
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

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
  assert.equal(elements['#camera-toggle'].textContent, '自动预览已关闭')
  load()
  window.as2Camera.setConnected(true,{video_fps_limit:15})
  assert.equal(elements['#camera-toggle'].textContent,'开启视频')
  assert.equal(elements['#camera-status'].textContent,'已关闭')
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

function setup(real, telemetry = {}, clock = performance, sticks = null) {
  const handlers = {}, elements = {}, buttons = [], calls = []
  const timers = new Set()
  const make = () => ({
    value: '', dataset: {}, classList: {add(){}, remove(){}, toggle(){}, contains(){return false}},
    append(){}, prepend(){}, setAttribute(){}, focus(){}, setPointerCapture(){}, closest(){return null},
    addEventListener(name, fn){this['on' + name] = fn},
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
    window, document, AbortSignal, AbortController, performance: clock, setInterval(){},
    setTimeout(fn, delay){const timer = {fn,delay}; timers.add(timer); return timer},
    clearTimeout(timer){timers.delete(timer)},
    FormData: class { *[Symbol.iterator](){} },
    async fetch(url, options = {}) {
      calls.push({url, options})
      if (url === '/live/status' && telemetry.failPoll) throw new Error('timeout')
      const data = url === '/live/enable' ? {lease: 'test-key'} : {
        connected: true, ip: '192.168.1.96', age_ms: 15,
        state: {fsm_id: 3, process_state: 0}, allowed: ['forward','stand-down'],
        armed: options.headers?.['X-AS2-Lease'] === 'test-key',
        ...telemetry,
      }
      return {ok: true, json: async () => data}
    },
  })
  if (sticks) vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/drive-sticks.js'),'utf8'),ctx)
  for (const file of real ? ['live.js','shortcuts.js','as2.js'] : ['as2.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../web', file), 'utf8'), ctx)
  }
  const fire = (name, code, props = {}) => handlers[name].forEach(fn =>
    fn({code, target: el('device-controls'), preventDefault(){}, ...props}))
  const runTimers = ms => {
    for (const timer of [...timers]) if (timer.delay <= ms && timers.delete(timer)) timer.fn()
  }
  return {el, calls, fire, document, runTimers, poll: window.as2Live?.poll, button: name => buttons.find(b => b.dataset.command === name)}
}
const tick = () => new Promise(resolve => setImmediate(resolve))

test('driving sticks use one leased jog, steer it, and stop on pointer release', async () => {
  const sticks = {}
  const {el,calls,fire} = setup(true,{allowed:['forward','left','turn-left','stop']},performance,sticks)
  await tick()
  assert.equal(el('stick-toggle').disabled,true)
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  el('stick-toggle').click()
  assert.equal(el('sticks').hidden,false)
  const [left,right] = sticks.nodes
  const event = {button:0,clientX:25,clientY:25,pointerId:1,preventDefault(){}}
  left.onpointerdown(event)
  await tick()
  fire('keydown','KeyZ')
  right.onpointerdown({...event,pointerId:2})
  await tick()
  right.onpointerup({pointerId:2})
  await tick()
  left.onpointerup(event)
  await tick()
  const sent = calls.filter(c=>c.url.includes('jog/') || c.url.endsWith('/steer'))
  assert.deepEqual(sent.map(c=>c.url),['/live/api/jog/forward+left','/live/steer','/live/steer','/live/api/jog/stop'])
  assert.equal(JSON.parse(sent[1].options.body).direction,'forward+left+turn-left')
  assert.equal(JSON.parse(sent[3].options.body).phase,'stop')
  assert.equal(new Set(sent.map(c=>JSON.parse(c.options.body).token)).size,1)
  assert.ok(sent.every(c=>c.options.headers['X-AS2-Lease']==='test-key'))
})

test('live gamepad must be enabled at neutral and cannot resume after a disconnect', async () => {
  const pad = {index:1,mapping:'standard',connected:true,axes:[0,-1,0,0]}
  const sticks = {pads:[null,pad]}
  const {el,calls,fire} = setup(true,{},performance,sticks)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  assert.equal(sticks.frame,undefined)
  el('pad-toggle').click()
  sticks.frame()
  const jogs = () => calls.filter(c=>c.url.includes('jog/')).map(c=>JSON.parse(c.options.body).phase)
  assert.deepEqual(jogs(),[])
  pad.axes[1] = 0
  sticks.frame()
  pad.axes[1] = -.8
  sticks.frame()
  await tick()
  assert.deepEqual(jogs(),['start'])
  pad.connected = false
  fire('gamepaddisconnected')
  await tick()
  pad.connected = true
  fire('gamepadconnected')
  assert.deepEqual(jogs(),['start','stop'])
  assert.equal(sticks.frame,null)
})

test('Shift actions require confirmation, never jog, and cancel on stale input', async () => {
  const data = {shortcuts: ['Heart', 'HandStand', 'GetVolume']}
  const {el, calls, fire, poll} = setup(true, data)
  await tick()
  const shift = code => fire('keydown', code, {shiftKey: true})
  shift('KeyW')
  assert.ok(!el('sdk-dialog').open)
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  shift('KeyW')
  assert.equal(el('sdk-title').textContent, '比心')
  fire('keydown', 'KeyW')
  el('sdk-cancel').click()
  shift('Digit3')
  assert.ok(el('sdk-dialog').open)
  data.input_epoch = 1
  await poll()
  assert.ok(!el('sdk-dialog').open)
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')), [])
  data.state = {fsm_id: 8, process_state: 0}
  await poll()
  shift('Digit3')
  assert.equal(el('sdk-title').textContent, '退出前腿倒立')
  await el('sdk-form').onsubmit({preventDefault(){}})
  await tick()
  const sent = calls.filter(c => c.url.includes('/api/'))
  assert.equal(sent.length, 1)
  assert.equal(sent[0].url, '/live/api/shortcut/HandStand')
  assert.equal(sent[0].options.headers['X-AS2-Confirm'], 'HandStand')
  assert.deepEqual(JSON.parse(sent[0].options.body), {enter: false})
  shift('KeyG')
  await tick()
  assert.ok(calls.some(c => c.url === '/live/api/shortcut/GetVolume'))
})

test('connected panel replaces the credentials form and keeps lock and disconnect separate', async () => {
  const data = {state: {fsm_id: 3, process_state: 0, rpy_deg: [-0.78, 0.14, -0.38]}}
  const {el, poll} = setup(true, data)
  await tick()
  assert.equal(el('live-form').hidden, true)
  assert.equal(el('robot-address').textContent, '192.168.1.96')
  assert.equal(el('link-state').textContent, '已连接')
  assert.equal(el('sport-roll').textContent, '-0.78°')
  assert.equal(el('disconnect').disabled, false)
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  assert.equal(el('disconnect').disabled, true)
  assert.equal(el('enable').textContent, '锁定控制')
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
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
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
  const {el, calls, fire, document, poll, button} = setup(true)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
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
  assert.equal(el('enable').textContent, '锁定控制')
  assert.ok(!calls.some(c => c.url === '/live/disable'))
  fire('blur')
  fire('pagehide')
  assert.equal(calls.at(-1).url, '/live/disable')
  assert.equal(calls.at(-1).options.keepalive, true)
})

test('drive speed changes no hardware until a new press, stays fixed while held and resets on lock', async () => {
  const {el,calls,fire,runTimers} = setup(true)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  assert.equal(el('drive-vx').textContent,'0.12')
  const before = calls.length
  el('drive-normal').click()
  assert.equal(calls.length,before)
  assert.equal(el('drive-vx').textContent,'0.30')
  assert.equal(el('drive-vy').textContent,'0.16')
  assert.equal(el('drive-yaw').textContent,'31.5')
  fire('keydown','KeyW')
  await tick()
  assert.equal(JSON.parse(calls.at(-1).options.body).profile,'normal')
  assert.equal(el('drive-brisk').disabled,true)
  el('drive-brisk').click()
  assert.equal(el('drive-vx').textContent,'0.30')
  runTimers(90)
  await tick()
  assert.equal(JSON.parse(calls.at(-1).options.body).profile,undefined)
  fire('keyup','KeyW')
  await tick()
  el('drive-brisk').click()
  assert.equal(el('drive-vx').textContent,'0.48')
  await el('enable').onclick()
  await tick()
  assert.equal(el('drive-vx').textContent,'0.12')
})

test('W + Z steers a single live hold and releasing either key preserves the other', async () => {
  const data = {}
  const {el,calls,fire,poll,button,runTimers} = setup(true,data)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  fire('keydown','KeyW')
  await tick()
  const token = JSON.parse(calls.at(-1).options.body).token
  data.allowed = ['stop']
  await poll()
  assert.equal(button('turn-left').disabled, false)
  assert.equal(button('stand-down').disabled, true)
  fire('keydown','KeyZ')
  fire('keydown','KeyZ',{repeat:true})
  await tick()
  assert.equal(calls.at(-1).url, '/live/steer')
  assert.deepEqual(JSON.parse(calls.at(-1).options.body),{token,revision:1,direction:'forward+turn-left'})
  runTimers(90)
  await tick()
  assert.equal(calls.at(-1).url, '/live/api/jog/forward+turn-left')
  assert.deepEqual(JSON.parse(calls.at(-1).options.body),{token,phase:'renew'})
  fire('keyup','KeyZ')
  await tick()
  assert.deepEqual(JSON.parse(calls.at(-1).options.body),{token,revision:2,direction:'forward'})
  fire('keydown','KeyZ')
  fire('keyup','KeyW')
  await tick()
  assert.deepEqual(JSON.parse(calls.at(-1).options.body),{token,revision:4,direction:'turn-left'})
  fire('keyup','KeyZ')
  await tick()
  const movement = calls.filter(c=>c.url.includes('/jog/'))
  assert.deepEqual(movement.map(c=>c.url),['/live/api/jog/forward','/live/api/jog/forward+turn-left','/live/api/jog/turn-left'])
  assert.deepEqual(JSON.parse(movement.at(-1).options.body),{phase:'stop',token})
})

test('rapid changes coalesce behind start, releasing before the reply discards a pending turn', async () => {
  for (const release of [false,true]) {
    const {el,calls,fire} = setup(true)
    await tick()
    el('consent').checked = true
    await el('enable').onclick()
    await tick()
    fire('keydown','KeyW')
    fire('keydown','KeyA')
    fire('keydown','KeyC')
    if (release) for (const key of ['KeyC','KeyA','KeyW']) fire('keyup',key)
    await tick()
    const changes = calls.filter(c=>c.url.endsWith('/steer'))
    assert.equal(changes.length,release ? 0 : 1)
    if (!release) assert.equal(JSON.parse(changes[0].options.body).direction,'forward+left+turn-right')
    fire('blur')
    await tick()
    assert.equal(calls.filter(c=>c.url.includes('/jog/')&&JSON.parse(c.options.body).phase==='stop').length,1)
  }
})

test('two touch contacts steer independently, cancellation never becomes a tap', async () => {
  const {el,calls,button,runTimers} = setup(true,{allowed:['forward','turn-left']})
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  const w = button('forward'), z = button('turn-left')
  const first = {pointerId:11,button:0,isPrimary:true}, second = {pointerId:12,button:0,isPrimary:false}
  w.onpointerdown(first)
  z.onpointerdown(second)
  runTimers(90)
  await tick()
  assert.equal(JSON.parse(calls.at(-1).options.body).direction,'forward+turn-left')
  w.onpointerup(first)
  w.onlostpointercapture(first)
  w.onclick({detail:1})
  await tick()
  assert.equal(JSON.parse(calls.at(-1).options.body).direction,'turn-left')
  z.onpointercancel(second)
  z.onpointerup(second)
  z.onclick({detail:1})
  await tick()
  assert.deepEqual(calls.filter(c=>c.url.includes('/jog/')).map(c=>JSON.parse(c.options.body).phase),['start','stop'])
})

test('opposing keys cancel all held axes and cannot resume on release', async () => {
  const {el,calls,fire} = setup(true)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  fire('keydown','KeyW')
  await tick()
  fire('keydown','KeyZ')
  await tick()
  fire('keydown','KeyS')
  await tick()
  fire('keyup','KeyS')
  fire('keydown','KeyW',{repeat:true})
  fire('keyup','KeyW')
  fire('keyup','KeyZ')
  await tick()
  assert.deepEqual(calls.filter(c=>c.url.includes('/jog/')).map(c=>JSON.parse(c.options.body).phase),['start','stop'])
  assert.equal(calls.filter(c=>c.url.endsWith('/steer')).length,1)
})

async function attitudePanel() {
  const data = {allowed:['pitch-up','pitch-down','yaw-left','yaw-right',
    'euler-neutral','body-reset','forward','raise-body'], acknowledged:true}
  const panel = setup(true,data)
  await tick()
  panel.el('consent').checked = true
  await panel.el('enable').onclick()
  await tick()
  const commands = () => panel.calls.filter(c=>c.url.includes('/api/command/') || c.url === '/live/attitude')
    .map(c => {
      if (c.url !== '/live/attitude') return c.url.split('/').at(-1)
      const {pitch,yaw} = JSON.parse(c.options.body)
      return [pitch,yaw]
    })
  return {...panel, data, commands}
}

test('V remaps WASD to pitch and yaw, keeps combinations, and blocks all driving', async () => {
  const {el,fire,button,calls,commands,data,poll} = await attitudePanel()
  data.allowed.push('back','left','right','turn-left','turn-right')
  await poll()
  fire('keydown','KeyV',{shiftKey:true})
  fire('keydown','KeyV',{isComposing:true})
  assert.equal(button('forward').disabled,false)
  fire('keydown','KeyV')
  fire('keydown','KeyV',{repeat:true})
  assert.equal(el('device-controls').dataset.mode,'pose')
  assert.equal(button('forward').disabled,true)
  assert.deepEqual(commands(),[])
  for (const code of ['KeyZ','KeyC']) {
    fire('keydown',code)
    fire('keyup',code)
  }
  fire('keydown','KeyW')
  fire('keydown','KeyA')
  await tick()
  fire('keydown','KeyV')
  el('mode-walk').click()
  assert.equal(el('device-controls').dataset.mode,'pose')
  fire('keyup','KeyW')
  await tick()
  fire('keyup','KeyA')
  await tick()
  fire('keydown','KeyD')
  fire('keydown','KeyS')
  await tick()
  fire('keyup','KeyD')
  await tick()
  fire('keyup','KeyS')
  await tick()
  assert.deepEqual(commands(),[[-3,0],[-3,3],[0,3],[0,0],[0,-3],[3,-3],[3,0],[0,0]])
  assert.equal(calls.some(c => c.url.includes('/jog/')),false)
})

test('mode changes wait for released keys, including a pending pointer tap', async () => {
  const {el,button,fire,commands,calls} = await attitudePanel()
  const w = button('forward')
  w.onpointerdown({button:0,pointerId:4})
  el('mode-pose').click()
  assert.equal(w.disabled,false)
  w.onpointercancel({pointerId:4})
  fire('keydown','KeyW')
  fire('keydown','KeyV')
  await tick()
  fire('keyup','KeyW')
  await tick()
  assert.equal(w.disabled,false)
  el('mode-pose').click()
  assert.equal(el('device-controls').dataset.mode,'pose')
  fire('keydown','KeyW',{repeat:true})
  fire('keyup','KeyW')
  await tick()
  assert.deepEqual(commands(),[])
  assert.deepEqual(calls.filter(c=>c.url.includes('/jog/')).map(c=>JSON.parse(c.options.body).phase),['start','stop'])
})

test('exiting Euler via V or R requires confirmed reset and never sends a movement', async () => {
  for (const code of ['KeyV','KeyR']) {
    const {el,fire,calls,data,poll,commands} = await attitudePanel()
    el('mode-pose').click()
    data.state = {fsm_id:15,process_state:0}
    await poll()
    assert.equal(el('mode-walk').textContent,'复位后切回行走')
    data.confirmed = false
    fire('keydown',code)
    fire('keydown','KeyW')
    await tick()
    assert.equal(el('device-controls').dataset.mode,'pose')
    data.confirmed = true
    fire('keydown',code)
    await tick()
    assert.equal(el('device-controls').dataset.mode,'walk')
    assert.deepEqual(commands(),['body-reset','body-reset'])
    assert.equal(calls.some(c=>c.url.includes('/jog/')),false)
  }
})

test('normal and brisk pose ramps are bounded, lock during use and reset on page exit', async () => {
  const {fire,el,runTimers,commands,button} = await attitudePanel()
  fire('keydown','KeyV')
  assert.equal(el('pose-picker').hidden,false)
  assert.equal(el('pose-limit').textContent,'每轴 ±6.9°')
  fire('keydown','KeyW')
  await tick()
  assert.equal(el('pose-brisk').disabled,true)
  el('pose-brisk').click()
  for (let i=0;i<5;i++) { runTimers(50); await tick() }
  fire('keyup','KeyW')
  await tick()
  el('pose-brisk').click()
  assert.equal(el('pose-limit').textContent,'每轴 ±9.2°')
  assert.deepEqual(commands(),[[-3,0],[-6,0],[-9,0],[-12,0],[0,0]])
  button('yaw-right').onpointerdown({pointerId:1,button:0})
  await tick()
  for (let i=0;i<5;i++) { runTimers(45); await tick() }
  button('yaw-right').onpointerup({pointerId:1})
  await tick()
  assert.deepEqual(commands().slice(5),[[0,-4],[0,-8],[0,-12],[0,-16],[0,0]])
  fire('pagehide')
  assert.equal(el('pose-limit').textContent,'每轴 ±6.9°')
})

test('fine WASD ramps independently, saturates, and sends no stale steps after release', async () => {
  const {fire,runTimers,commands,el} = await attitudePanel()
  const step = async () => { runTimers(70); await tick() }
  fire('keydown','KeyV')
  el('pose-fine').click()
  fire('keydown','KeyW')
  await tick()
  await step()
  await step()
  fire('keydown','KeyA')
  await tick()
  await step()
  assert.deepEqual(commands(),[[-1,0],[-2,0],[-3,0],[-3,1],[-4,2]])
  fire('keyup','KeyW')
  await tick()
  for (let i=0;i<12;i++) await step()
  assert.deepEqual(commands().slice(5),[[0,2],[0,3],[0,4],[0,5],[0,6],[0,7],[0,8]])
  fire('keyup','KeyA')
  await tick()
  await step()
  assert.deepEqual(commands().slice(12),[[0,0]])
})

test('a slow reply cannot queue ramp ticks, and stale input cancels the next tick', async () => {
  const {fire,runTimers,commands,data,poll} = await attitudePanel()
  fire('keydown','KeyJ')
  runTimers(70)
  fire('keydown','KeyU')
  fire('keyup','KeyU')
  fire('keyup','KeyJ')
  await tick()
  assert.deepEqual(commands(),[[-3,0],[0,0]])
  fire('keydown','KeyL')
  await tick()
  data.input_epoch = 1
  await poll()
  runTimers(100)
  await tick()
  assert.deepEqual(commands(),[[-3,0],[0,0],[3,0]])
})

test('pitch and yaw coalesce and return to zero on final release without leaving Euler', async () => {
  const {fire,button,commands} = await attitudePanel()
  fire('keydown','KeyJ')
  fire('keydown','KeyU')
  fire('keydown','KeyU',{repeat:true})
  await tick()
  assert.equal(button('forward').disabled,true)
  assert.equal(button('raise-body').disabled,true)
  assert.equal(button('yaw-right').disabled,false)
  fire('keyup','KeyJ')
  await tick()
  fire('keyup','KeyU')
  await tick()
  assert.deepEqual(commands(),[[-3,0],[-3,3],[0,3],[0,0]])
  assert.equal(button('body-reset').disabled,false)
})

test('attitude touch contacts compose, released axes do not reappear on delayed replies', async () => {
  const {button,commands} = await attitudePanel()
  const first = {pointerId:1,button:0}, second = {pointerId:2,button:0}
  const pitch = button('pitch-down'), yaw = button('yaw-right')
  yaw.onpointerdown(first)
  pitch.onpointerdown(second)
  await tick()
  yaw.onpointerup(first)
  yaw.onlostpointercapture(first)
  yaw.onclick({detail:1})
  pitch.onpointerup(second)
  await tick()
  assert.deepEqual(commands(),[[0,-3],[3,-3],[3,0],[0,0]])
})

test('R exits a held attitude and opposite keys center without reviving the old key', async () => {
  const {fire,commands} = await attitudePanel()
  fire('keydown','KeyU')
  fire('keydown','KeyO')
  await tick()
  fire('keyup','KeyO')
  fire('keyup','KeyU')
  fire('keydown','KeyJ')
  fire('keydown','KeyR')
  fire('keyup','KeyJ')
  await tick()
  assert.deepEqual(commands(),[[0,3],[0,0],[-3,0],'body-reset'])
})

test('blur drops queued attitude changes and late releases', async () => {
  const {fire,commands} = await attitudePanel()
  fire('keydown','KeyU')
  fire('keydown','KeyJ')
  fire('blur')
  await tick()
  fire('keyup','KeyU')
  fire('keyup','KeyJ')
  assert.deepEqual(commands(),[[0,3]])
})

test('background stop blocks new movement but keeps status and stop available', async () => {
  const data = {}
  const {el, calls, fire, poll, button} = setup(true, data)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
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
  const {el, calls, fire, poll, button} = setup(true, data)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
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
  const {el, calls, fire, button, poll} = setup(true, data)
  await tick()
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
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

test('live controls omit body translation and roll even with a valid lease', async () => {
  const {el, calls, fire, button} = setup(true)
  await tick()
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  assert.deepEqual(JSON.parse(calls.find(c => c.url === '/live/enable').options.body), {seat_only:false})
  for (const command of ['body-forward','body-back','body-left','body-right','roll-left','roll-right'])
    assert.equal(button(command), undefined)
  for (const code of ['KeyT','KeyG','KeyF','KeyH','KeyI','KeyK']) {
    fire('keydown', code)
    fire('keyup', code)
  }
  await tick()
  assert.equal(calls.some(c => c.url.includes('/api/')), false)
  fire('pagehide')
  await tick()
  assert.equal(el('consent').checked, false)
  assert.equal(button('forward').disabled, true)
})

test('Esc uses the current exit once while Space never stands the robot up', async () => {
  const data = {state: {fsm_id: 23, process_state: 0}, allowed:['exit-sit'],
    escape:{kind:'exit',mode:23,version:8,label:'退出坐姿',sdk:'Sit(False)'}}
  const {el, calls, fire, button} = setup(true, data)
  await tick()
  fire('keydown','Escape')
  assert.ok(!calls.some(c => c.url === '/live/escape'))
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  assert.equal(el('escape-label').textContent, '退出坐姿')
  assert.equal(button('emergency-stop').title, 'Sit(False)')
  fire('keydown','Space')
  fire('keydown','Escape',{repeat:true})
  fire('keydown','Escape',{target:{closest(){return true}}})
  assert.ok(!calls.some(c => c.url === '/live/escape' || c.url.endsWith('/command/stop')))
  fire('keydown','Escape')
  fire('keydown','Escape')
  await tick()
  const exits = calls.filter(c => c.url === '/live/escape')
  assert.equal(exits.length,1)
  assert.deepEqual(JSON.parse(exits[0].options.body), {mode:23,version:8})
  assert.equal(exits[0].options.headers['X-AS2-Lease'], 'test-key')
  assert.equal(calls.some(c => c.url.endsWith('/disable')),false)
  assert.equal(el('permission').textContent,'真机控制已启用')
})

test('Esc locks during gestures and stops walking, Space only stops walking', async () => {
  for (const [kind,key,stop,lock] of [['lock','Escape',false,true],['stop','Escape',true,false],['stop','Space',true,false]]) {
    const {el,calls,fire} = setup(true,{escape:{kind,label:'测试'}})
    await tick()
    el('consent').checked = true
    await el('enable').onclick()
    await tick()
    fire('keydown',key)
    await tick()
    assert.equal(calls.some(c => c.url.endsWith('/command/stop')),stop)
    assert.equal(calls.some(c => c.url.endsWith('/disable')),lock)
    assert.ok(!calls.some(c => c.url === '/live/escape'))
  }
})

test('a persistent sit exposes limited authorization and M takes the checked exit path', async () => {
  const data = {state:{fsm_id:23,process_state:1,sit_phase:'held'}, check_sit:true, allowed:['stop'], acknowledged:false,
    error:'坐姿查询超时（450 ms），未发送起身指令',
    seat_only:true, escape:{kind:'exit',mode:23,version:7,label:'退出坐姿',sdk:'Sit(False)'}}
  const {el,calls,fire,button} = setup(true,data)
  await tick()
  assert.equal(el('enable').textContent,'授权退出坐姿')
  el('consent').checked = true
  await el('enable').onclick()
  await tick()
  assert.equal(JSON.parse(calls.find(c=>c.url==='/live/enable').options.body).seat_only,true)
  assert.equal(button('forward').disabled,true)
  assert.equal(button('exit-sit').disabled,false)
  assert.equal(el('posture').textContent,'坐姿')
  assert.equal(el('live-warning').textContent, '')
  fire('keydown','KeyM')
  await tick()
  assert.equal(calls.filter(c=>c.url==='/live/escape').length,1)
  assert.match(el('notice').textContent,/坐姿查询超时/)
  assert.ok(!calls.some(c=>c.url==='/live/disable'))
  assert.equal(el('permission').textContent,'仅限退出坐姿')
  assert.equal(button('forward').disabled,true)
  data.acknowledged = true
  fire('keydown','KeyM')
  await tick()
  assert.equal(calls.filter(c=>c.url==='/live/escape').length,2)
  assert.ok(calls.some(c=>c.url==='/live/disable'))
  assert.ok(!calls.some(c=>c.url.endsWith('/command/stop')))
})

test('a held sit stays distinct from entering, unverified and exiting without automatic commands', async () => {
  const data = {state:{fsm_id:23,process_state:1,sit_phase:'entering'}, allowed:['stop']}
  const {el,calls,button,poll} = setup(true,data)
  await tick()
  assert.equal(el('posture').textContent,'坐下中')
  assert.equal(button('exit-sit').disabled,true)
  for (const [phase,label] of [['unverified','坐姿 · 待核实'],['held','坐姿'],['exiting','已请求退出坐姿']]) {
    data.state.sit_phase = phase
    await poll()
    assert.equal(el('posture').textContent,label)
  }
  assert.ok(calls.every(c=>c.url==='/live/status'))
})

test('sit and rise use separate keys and never invoke lie down', async () => {
  const data = {allowed: ['sit', 'stand-down']}
  const {el, calls, fire, button, poll} = setup(true, data)
  await tick()
  assert.equal(button('sit').disabled, true)
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
  assert.equal(button('sit').disabled, false)
  assert.equal(button('exit-sit').disabled, true)
  fire('keydown', 'KeyN')
  await tick()
  Object.assign(data, {allowed: ['exit-sit'], state: {fsm_id: 23, process_state: 0}})
  await poll()
  assert.equal(el('posture').textContent, '坐姿')
  assert.equal(button('sit').disabled, true)
  assert.equal(button('exit-sit').disabled, false)
  fire('keydown', 'Digit2')
  fire('keydown', 'KeyM')
  await tick()
  assert.deepEqual(calls.filter(c => c.url.includes('/api/')).map(c => c.url),
    ['/live/api/command/sit', '/live/api/command/exit-sit'])
  data.state.fsm_id = 1
  await poll()
  assert.equal(el('posture').textContent, '趴下')
})

test('offline keyboard never calls WebRTC', async () => {
  const {calls, fire} = setup(false)
  await tick()
  fire('keydown', 'Digit2')
  await tick()
  assert.deepEqual(calls.map(c => c.url), ['/api/status','/api/command/stand-down'])
})
