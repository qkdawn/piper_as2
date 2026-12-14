import test from 'node:test'
import * as Vue from '../.cache/sensors/assets/node_modules/vue/index.mjs'
import assert from 'node:assert/strict'
import {teleop} from '../web/navigation/teleop.js'

test('manual takeover coalesces input while navigation is busy',async t=>{
  const win=new EventTarget(),doc=new EventTarget(),tasks=[],moves=[]
  const button={dataset:{key:'W'},setPointerCapture(){},classList:{toggle(){}}}
  doc.querySelectorAll=()=>[button]
  doc.getElementById=id=>({value:id==='pace'?5:'walk'})
  globalThis.Vue=Vue
  const scope=Vue.effectScope()
  globalThis.window=win
  globalThis.document=doc
  t.after(()=>{scope.stop();delete globalThis.Vue;delete globalThis.window;delete globalThis.document})
  const tick=t.mock.method(globalThis,'setInterval',()=>{})
  scope.run(()=>teleop({available:()=>true,act:task=>tasks.push(task),takeover(){},
    drive:async value=>{moves.push(value);return true}}))
  const press=()=>button.onpointerdown({button:0,pointerId:1})
  press()
  await Vue.nextTick()
  tick.mock.calls[0].arguments[0]()
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.equal(moves[0].vx,.5)
  button.onlostpointercapture()
  press()
  button.onlostpointercapture()
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.deepEqual(moves.map(m=>m.vx),[.5,0])
})
