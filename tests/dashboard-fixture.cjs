const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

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
  for (const file of ['navigation/input.js', ...(real ? ['live.js','shortcuts.js'] : []), 'as2.js']) {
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

async function enable(el) {
  el('consent').checked = true
  el('consent').onchange()
  await el('enable').onclick()
  await tick()
}

async function enabledPanel(...options) {
  const panel = setup(true, ...options)
  await tick()
  await enable(panel.el)
  return panel
}

module.exports = {setup, tick, enable, enabledPanel}
