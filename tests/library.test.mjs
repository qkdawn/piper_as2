import test from 'node:test'
import assert from 'node:assert/strict'
import {catalogRows,category,filtered,details} from '../frontend/src/sensors/library.js'
import {alignmentIssue,taskTrace} from '../frontend/src/sensors/archive.js'

const sha='9'.repeat(64)
const binding={kind:'grid',id:'level',version:sha,frame:'map',name:'北巷'}
const bag={id:'data',type:'bag',name:'录包',created:12345,sceneId:'mine',scene:'北巷',origin:'real'}
const map={type:'map',mode:'offline',source:bag.id,sceneId:'mine',origin:'real',id:'level',version:sha,frame:'map'}
const point={id:'a',binding,name:'入口'}
const route={id:'b',binding,name:'双站',stops:[{pointId:point.id}]}
const result={id:'c',binding,routeId:'b',environment:'sim',completed:1,total:2}
const log={type:'activity',mode:'mapping',id:'job',mapId:'level',source:'data',origin:'unknown'}
const records={points:[point],routes:[route],results:[result]}

test('catalog connects raw, build, correct map revision, stations and the result in both directions',()=>{
  const rows=catalogRows([bag,map,{...map,id:'previous',source:null}],records,[log],[])
  const select=id=>rows.find(r=>r.id===id)
  for(const [a,b] of [['data','level'],['level','job'],['data','job'],['level','a'],['level','c'],['a','b'],['b','c']]){
    assert.ok(select(a).related.includes(b))
    assert.ok(select(b).related.includes(a))
  }
  assert.equal(select('previous').related,undefined)
  assert.equal(select('job').origin,'real')
  assert.equal(select('job').sceneId,'mine')
  assert.equal(select('c').origin,'sim')
  assert.equal(details(select('c')).接触计数,'不可用')
  assert.equal(filtered(rows,{origin:'sim',scene:'mine'})[0].id,'c')
  assert.deepEqual(filtered(rows,{origin:'real',scene:'mine',query:'北巷',time:'7'},12346).map(r=>r.id),['data'])
  assert.equal(filtered(rows,{time:'unknown'}).length,rows.length-1)
  assert.equal(bag.related,undefined)
})

test('missing scene or mismatched signature cannot turn a duplicate grid into an original',()=>{
  for(const mismatch of [{id:'copy'},{version:'8'.repeat(64)},{frame:'odom'}]){
    const rows=catalogRows([{...map,...mismatch}],records,[],[])
    const p=rows.find(r=>r.id==='a')
    assert.equal(p.missingMap,true)
    assert.equal(p.origin,'unknown')
    assert.ok(filtered(rows,{scene:'@none',origin:'unknown'}).includes(p))
  }
  const copy={...map,id:'copy'}
  const sim={type:'sim',mode:'grid',id:'s',mapId:sha,origin:'sim'}
  for(const files of [[map,copy,sim],[copy,{...sim,sourceMapId:'level'}]]){
    assert.equal(catalogRows(files,{},[],[]).at(-1).sceneId,undefined)
  }
})

test('recorded scans appear in two categories but share one ID and timeline',()=>{
  const scan={id:'frames',type:'sim',mode:'manual',origin:'sim',hasLidar:true}
  const rows=catalogRows([scan],{},[],[])
  for(const tab of ['all','bag','sim'])assert.equal(rows.filter(r=>category(r,tab)).length,1)
  assert.equal(category({...scan,hasLidar:false},'bag'),false)
})

test('comparison requires real sample times and compatible map frames',()=>{
  const item={binding,track:[[0,0],[1,2]],telemetry:[[0,null,null,0],[1.5,1.2,.1,1]]}
  const trace=taskTrace(item)
  assert.equal(trace.duration,1500)
  assert.equal(trace.samples[0].speed,null)
  assert.equal(trace.samples[1].sigma,.1)
  assert.equal(alignmentIssue(trace,trace),'')
  assert.equal(alignmentIssue(trace,{...trace,mapId:'1'.repeat(64)}),'地图指纹不同')
  for(const telemetry of [null,[[null],[1]],[[1],[0]],[[1],[1]],[[1]]])
    assert.throws(()=>taskTrace({...item,telemetry}))
})
