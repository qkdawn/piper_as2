import test from 'node:test'
import assert from 'node:assert/strict'
import {createSSRApp,h} from '../../frontend/node_modules/vue/index.mjs'
import {renderToString} from '../../frontend/node_modules/@vue/server-renderer/dist/server-renderer.esm-browser.js'
import NavigationExecution from '../../frontend/src/navigation/mission/NavigationExecution.js'

const snapshot={phase:'running',mapId:'robot-map',frame:'map',completed:1,
  waypoints:[[1,2,null],[3,4,Math.PI/2],[0,0,0]]}
const render=state=>renderToString(createSSRApp({render:()=>h(NavigationExecution,{state})}))

test('fresh page renders executor route and progress without an editor draft',async()=>{
  const first=await render(snapshot)
  const reopened=await render(JSON.parse(JSON.stringify(snapshot)))
  assert.equal(reopened,first)
  assert.match(first,/已完成 1 \/ 3 站/)
  assert.match(first,/robot-map/)
  assert.match(first,/自由朝向/)
  assert.match(first,/90\.00°/)
  assert.equal((first.match(/aria-current="step"/g)||[]).length,1)
  assert.match(first,/<li aria-current="step"[^>]*><span>2\. 3\.00, 4\.00/)
})

test('paused task retains route; completed task has no current station',async()=>{
  const paused=await render({...snapshot,phase:'paused'})
  assert.match(paused,/已完成 1 \/ 3 站/)
  assert.match(paused,/aria-current="step"/)
  const arrived=await render({...snapshot,phase:'arrived',completed:3})
  assert.match(arrived,/已完成 3 \/ 3 站/)
  assert.doesNotMatch(arrived,/aria-current/)
  assert.equal((arrived.match(/<span>已完成<\/span>/g)||[]).length,3)
  assert.doesNotMatch(await render({phase:'idle'}),/执行端巡检路线/)
})

test('compact route shows the current lap and a single final return',async()=>{
  const route={...snapshot,loops:3,returnHome:true,total:7}
  const next=await render({...route,completed:2})
  assert.match(next,/已完成 2 \/ 7 站/)
  assert.match(next,/第 2 \/ 3 圈/)
  assert.match(next,/aria-current="step"[^>]*><span>1\./)
  const home=await render({...route,completed:6})
  assert.match(home,/aria-current="step"[^>]*><span>3\./)
})

test('simulation uses reported lap, active stop and requested free heading',async()=>{
  const html=await render({...snapshot,loop:2,loops:3,completed:4,waypoint_index:1,
    auto_yaw:[false,true,false],frame:169,mapFrame:'map'})
  assert.match(html,/已完成 4 \/ 9 站/)
  assert.match(html,/第 2 \/ 3 圈/)
  assert.match(html,/robot-map · map/)
  assert.match(html,/aria-current="step"[^>]*><span>2\. 3\.00, 4\.00<\/span><span>自由朝向/)
  assert.equal((html.match(/<span>已完成<\/span>/g)||[]).length,1)
})
