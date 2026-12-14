const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function setup(real, telemetry = {}) {
  const handlers = {}, elements = {}, buttons = [], calls = []
  let position = false
  const make = () => ({
    value: '', dataset: {}, classList: {add(){}, remove(){}, toggle(){}, contains(){return false}},
    append(){}, setAttribute(){}, focus(){}, addEventListener(){}, closest(){return null},
    querySelectorAll(){return buttons},
  })
  const el = id => elements[id] ??= make()
  const window = {addEventListener(key, fn) { (handlers[key] ??= []).push(fn) }}
  const document = {
    createElement(tag) {
      const element = make()
      if (tag === 'button') buttons.push(element)
      return element
    },
    querySelector(selector) { return selector === '#live' && !real ? null : el(selector.slice(1)) },
    getElementById: el, addEventListener(){}, hasFocus(){return true},
  }
  const ctx = vm.createContext({
    window, document, AbortSignal, AbortController, performance, setInterval(){}, setTimeout(){}, clearTimeout(){},
    async fetch(url, options = {}) {
      calls.push({url, options})
      if (url === '/live/enable') position = JSON.parse(options.body).position
      const data = url === '/live/enable' ? {lease: 'test-key'} : {
        connected: true, ip: '192.168.1.96', age_ms: 15,
        unsupported: position ? [] : ['body-forward', 'body-back', 'body-left', 'body-right'],
        state: {fsm_id: 3, process_state: 0}, allowed: ['forward','stand-down','body-forward'],
        armed: options.headers?.['X-AS2-Lease'] === 'test-key',
        ...telemetry,
      }
      return {ok: true, json: async () => data}
    },
  })
  for (const file of real ? ['live.js','as2.js'] : ['as2.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../web', file), 'utf8'), ctx)
  }
  const fire = (name, code) => handlers[name].forEach(fn =>
    fn({code, target: el('device-controls'), preventDefault(){}}))
  return {el, calls, fire, button: name => buttons.find(b => b.dataset.command === name)}
}
const tick = () => new Promise(resolve => setImmediate(resolve))

module.exports = {setup, tick}
