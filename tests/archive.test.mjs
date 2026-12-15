import test from 'node:test'
import assert from 'node:assert/strict'
import {alignmentIssue,pairFor,sampleAt,sourceLabel,stepTime} from '../frontend/src/sensors/archive.js'

test('library defaults to two available runs and honors explicit selection',()=>{
  const bag={type:'bag',id:'b',name:'真机测试'},sim={type:'sim',id:'s',origin:'sim'}
  const real={...bag,id:'a',origin:'real'}
  const rows=[{...real,id:'deleted',deleted:1},{id:'map',type:'map'},bag,sim,real]
  assert.equal(sourceLabel(bag),'未标明')
  assert.deepEqual(pairFor(rows,[]),['a','s'])
  assert.deepEqual(pairFor(rows,[bag,sim]),['b','s'])
  assert.deepEqual(pairFor(rows,[sim]),['s','a'])
  assert.deepEqual(pairFor([],[]),[undefined,undefined])
})

const series={mapId:'a'.repeat(64),frameId:'map',duration:200,
  samples:[{ms:30,pose:[1,0,0]},{ms:200,pose:[2,0,0]}]}

test('overlay requires a full matching fingerprint, reference frame and two trajectories',()=>{
  for(const change of [{mapId:null},{mapId:'b'.repeat(64)},{frameId:'odom'},{frameId:''},
    {samples:[{ms:0,wz:1}]},{samples:[series.samples[0]]}])
    assert.ok(alignmentIssue(series,{...series,...change}))
  const missing={...series,mapId:undefined}
  assert.ok(alignmentIssue(missing,missing))
  assert.equal(alignmentIssue(series,{...series}),'')
})

test('the shared cursor never extrapolates past either recording or predicts an earlier sample',()=>{
  assert.equal(sampleAt(series,29),undefined)
  assert.equal(sampleAt(series,80).ms,30)
  assert.equal(sampleAt(series,200).ms,200)
  assert.equal(sampleAt(series,201),undefined)
  assert.equal(stepTime([0,30,45,200],30,1),45)
  assert.equal(stepTime([0,30,45,200],30,-1),0)
})
