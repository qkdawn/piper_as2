import test from 'node:test'
import * as Vue from '../frontend/node_modules/vue/index.mjs'
import assert from 'node:assert/strict'
import {useTeleop} from '../frontend/src/composables/useTeleop.js'

test('manual takeover coalesces input while navigation is busy',async t=>{
  const win=new EventTarget(),doc=new EventTarget(),tasks=[],moves=[]
  const button={dataset:{key:'W'},setPointerCapture(){}}
  const scope=Vue.effectScope()
  globalThis.window=win
  globalThis.document=doc
  t.after(()=>{scope.stop();delete globalThis.window;delete globalThis.document})
  const tick=t.mock.method(globalThis,'setInterval',()=>{})
  const controls=scope.run(()=>useTeleop({ui:{pace:5,gait:"walk"},available:()=>true,act:task=>tasks.push(task),takeover(){},
    drive:async value=>{moves.push(value);return true}}))
  const press=()=>controls.pointer({currentTarget:button,button:0,pointerId:1})
  press()
  await Vue.nextTick()
  tick.mock.calls[0].arguments[0]()
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.equal(moves[0].vx,.5)
  controls.release('W')
  press()
  controls.release('W')
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.deepEqual(moves.map(m=>m.vx),[.5,0])
})
