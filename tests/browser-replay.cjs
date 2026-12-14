// Uses only loopback and existing local test bags. Does not start a DDS participant.
const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.argv[2] || 8780,
  allow: method => method === 'GET'
}, async (p, base) => {
  const prefix = process.argv[3] || ""
  base += prefix
  let task={phase:'idle'}
  await p.route('**/slam',route=>route.fulfill({json:task}))
  if(prefix)await testMappingChannel(p,base)
  const state = {status:'connecting', source:'wifi', sources:['wifi'], rows:[], settings:{}}
  const endpoint = base + '/state'
  await p.route(endpoint, route => route.fulfill({json:state}))
  await p.goto(base + '/')
  await p.locator('#cloud canvas').waitFor({state:'attached'})
  await p.click('#openSettings')
  await p.locator('#link').filter({hasText:'连接中'}).waitFor()
  assert.doesNotMatch(await p.textContent('#runtime'), /已连接/)
  Object.assign(state, {status:'waiting', checks:{'雷达点云':'等待首帧','雷达 IMU':''}})
  await p.locator('#checks').filter({hasText:'等待首帧'}).waitFor()
  assert.match(await p.innerText('#checks'), /雷达 IMU\s+正常/)
  assert.equal(await p.innerText('#link'), '等待数据')
  Object.assign(state, {source:'',status:'offline',error:'请打开连接详情检查无线 DDS 路由',
                        checks:{'无线 DDS 路由':'缺少临时路由'}})
  await p.locator('#checks').filter({hasText:'缺少临时路由'}).waitFor()
  assert.equal(await p.innerText('#connect'), '连接')
  await p.keyboard.press('Escape')
  await p.click('#taskMode')
  await p.locator('#taskDesk').waitFor()
  await p.locator('#taskStart:enabled').waitFor()
  task={phase:'recording',frames:6,imu:400,seconds:2,limit:10}
  await p.locator('#taskStop').waitFor()
  assert.equal(await p.innerText('#taskFrames'),'6')
  task={phase:'syncing',size:100,received:50}
  await p.locator('#taskProgress').waitFor()
  assert.equal(await p.locator('#taskProgress').evaluate(node=>node.value),.5)
  await p.unroute(endpoint)
  const recording = () => p.waitForResponse(r => new URL(r.url()).pathname === prefix + '/replay',{timeout:45000})
  await p.goto(base+'/?replay=latest#library')
  await p.locator('.resource.bag canvas').first().waitFor()
  const bags=p.locator('.resource.bag')
  const count=await bags.count()
  const dataset=await bags.nth(1).locator('.resourceMain').getAttribute('title')
  await p.click('#resourceLayout [data-layout=list]')
  assert.equal(await p.getAttribute('#resourceList','data-layout'),'list')
  await p.fill('#resourceSearch',dataset)
  assert.equal(await bags.count(),1)
  assert.equal(await bags.locator('.resourceActions a').last().getAttribute('href'),'#map/offline/'+dataset)
  await p.fill('#resourceSearch','')
  await p.click('#resourceTypes [data-type=map]')
  assert.equal(await bags.count(),0)
  await p.click('#resourceTypes [data-type=all]')
  assert.equal(await bags.count(),count)
  let response = recording()
  await p.click('#showRecording')
  await p.locator('#jump').waitFor()
  for(const [i,width] of [1360,390].entries()){
    await p.setViewportSize({width,height:840})
    if(i){
      const value=await p.locator('#bag option').nth(i).getAttribute('value')
      response = recording()
      await Promise.all([p.waitForURL(base+'/?replay='+value),p.selectOption('#bag',value)])
    }
    await p.locator('#jump').click()
    assert.equal(await p.innerText('#play'),'播放')
    assert.match(await p.innerText('#continuity'),/不连续/)
    const {quality} = await (await response).json()
    const gap = quality.issues.find(i => i.stream === 'cloud' && i.reasons.includes('device_gap'))
    assert.ok(gap, 'Expected a recording with a point cloud timestamp gap')
    const delta = quality.cloud.frames[gap.index - 1].device_delta_ms
    const expected = '点云 #' + gap.index + '　设备间隔 ' + delta.toFixed(2) + ' ms'
    assert.ok((await p.innerText('#scanTime')).startsWith(expected), expected)
    await p.waitForFunction(()=>document.getElementById('scanTime').textContent.startsWith(
      '点云 #'+document.getElementById('cloud').dataset.frame+'　') &&
      document.getElementById('cloudInfo').textContent.includes('pts'))
    await p.evaluate(()=>window.scrollTo(0,0))
    await p.screenshot({path:'.cache/replay-'+width+'.png'})
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    console.log(width,await p.innerText('#coverage'),await p.innerText('#scanTime'))
    const frame=await p.innerText('#scanTime')
    await p.click('#nextScan')
    assert.notEqual(await p.innerText('#scanTime'),frame)
    await p.click('#previousScan')
    assert.equal(await p.innerText('#scanTime'),frame)
    await p.click('#inspectPlayback')
    await p.locator('#replayDiagnostics #search').waitFor()
    await p.keyboard.press('Escape')
    await p.click('#showLibrary')
    await p.locator('.resource.bag').first().waitFor()
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await p.click('#showRecording')
    assert.equal(await p.innerText('#scanTime'),frame)
  }
  await p.goto(base+'/?replay=latest#map/offline')
  await p.waitForFunction(()=>document.querySelector('#mapBag')?.options.length>=2)
  await p.locator('#mapStart').waitFor()
  // Exercise the real PCD decoder and planner even when no maps are installed.
  const walk=await p.locator('#mapChoice option[value="walk"]').count()
  await p.route(base+'/maps/list',r=>r.fulfill({json:[
    {id:'points',mode:'pcd',name:'离线测试'},
    {id:'walk',mode:'reference',name:'栅格地图'},
  ]}))
  await p.route(base+'/maps/cloud?id=points',r=>r.fulfill({
    contentType:'application/vnd.pointcloud.pcd',
    body:'VERSION 0.7\nFIELDS x y z\nSIZE 4 4 4\nTYPE F F F\nCOUNT 1 1 1\nWIDTH 2\nHEIGHT 1\nPOINTS 2\nDATA ascii\n0 0 0\n1 1 1\n',
  }))
  if(!walk)await p.route(base+'/maps/grid?id=walk',r=>r.fulfill({json:{
    version:'test',origin:[0,0],resolution:.1,width:40,height:40,
    pixels:Array(1600).fill(254),cells:{free:1600,occupied:0},
  }}))
  await p.goto(base+'/?replay=latest#map/points')
  await p.locator('#mapCloud canvas').waitFor()
  await p.locator('#mapStats b',{hasText:'2'}).waitFor()
  await p.click('#mapCut')
  assert.equal(await p.getAttribute('#mapCut','aria-pressed'),'true')
  await p.selectOption('#mapChoice','walk')
  await p.waitForURL(base+'/?replay=latest#map/walk')
  await p.click('[data-dim="2"]')
  for(let i=0;i<2;i++){
    await p.click('#mapPlan')
    await p.locator('#mapDesk.planning').waitFor()
    await p.locator('#routePlanner #inflate').uncheck()
    assert.equal(await p.locator('#routePlanner .legend.plain').count(),1)
    await p.click('#backMap')
    await p.locator('#mapPlan').waitFor()
    assert.equal(await p.locator('#routePlanner canvas').count(),0)
  }
})


// Two local Chrome peers. No signaling request can leave this page.
async function testMappingChannel(p,base){
  await p.route('**/live/status',route=>route.fulfill({json:{connected:false}}))
  await p.goto(new URL('/real',base).href)
  await p.locator('#live-form').waitFor({state:'attached'})
  await p.locator('.rail [data-page=collect]').click()
  await p.locator('#browserLink').waitFor({state:'attached'})
  const session=()=>p.evaluate(async()=>{
    // Inspect the same Pinia instance as the UI without adding a production test hook.
    const rtc=document.body.__vue_app__.config.globalProperties.$pinia._s.get('rtc')
    const remote=new RTCPeerConnection({iceServers:[]})
    const log=[]
    let finish, command
    const result=new Promise(resolve=>{finish=resolve})
    remote.ondatachannel=({channel})=>{
      channel.onopen=()=>channel.send(JSON.stringify({type:'validation',data:'test'}))
      channel.onmessage=({data})=>{
        const m=JSON.parse(data)
        log.push([m.type,m.topic])
        if(m.type==='heartbeat')channel.send(data)
        if(m.type==='validation')channel.send(JSON.stringify({type:'validation',data:'Validation Ok.'}))
        if(m.type==='msg')channel.send(JSON.stringify({type:'msg',topic:'rt/uslam/server_log',data:'AS2MAP {}'}))
      }
    }
    // Invalid SDP must fail on loopback before any device discovery or signaling.
    await new Promise((resolve,reject)=>{
      const socket=new WebSocket('ws://'+location.host+'/rtc')
      socket.onopen=()=>socket.send(JSON.stringify({sdp:'invalid'}))
      socket.onmessage=({data})=>JSON.parse(data).error?resolve():reject(Error('invalid offer accepted'))
      socket.onerror=reject
      socket.onclose=()=>reject(Error('missing signaling response'))
    })
    const original=window.WebSocket
    window.WebSocket=class {
      constructor(){queueMicrotask(()=>this.onopen())}
      close(){}
      async send(body){
      const req=JSON.parse(body)
      const reply=data=>this.onmessage({data:JSON.stringify(data)})
      if(req.sdp){
        await remote.setRemoteDescription({type:'offer',sdp:req.sdp})
        await remote.setLocalDescription(await remote.createAnswer())
        if(remote.iceGatheringState!=='complete')await new Promise(resolve=>{
          remote.onicegatheringstatechange=()=>{if(remote.iceGatheringState==='complete')resolve()}
        })
        return reply({answer:remote.localDescription.toJSON()})
      }
      if(req.challenge)return reply({response:'test'})
      if(req.validated){
        reply({connected:true})
        reply({time:Date.now(),frames:[{type:'subscribe',topic:'rt/uslam/server_log'}]})
        command=()=>reply({time:Date.now(),frames:[{type:'msg',topic:'rt/uslam/client_command',data:'as2map/status'}]})
      }
      if(req.frames?.some(f=>f.data==='AS2MAP {}'))finish('ready')
      }
    }
    const timeout=setTimeout(()=>finish('timeout'),12000)
    try{
      await rtc.connect()
      await rtc.play(new AudioBuffer({length:1600,sampleRate:16000}))
      rtc.stopAudio()
      const topic='rt/uslam/server_log', received=[]
      const off=rtc.subscribe(topic,()=>received.push('removed'))
      const stop=rtc.subscribe(topic,frame=>received.push(frame.data))
      off()
      command()
      const status=await result
      stop()
      async function wait(selector){
        const start=performance.now()
        while(!document.querySelector(selector)){
          if(performance.now()-start>5000)throw Error('missing '+selector)
          await new Promise(requestAnimationFrame)
        }
      }
      for(let i=0;i<2;i++){
        document.querySelector('.rail [data-page=replay]').click()
        await wait('#showLibrary')
        document.querySelector('.rail [data-page=collect]').click()
        await wait('#browserLink')
        if(!rtc.connected)throw Error('route switch dropped WebRTC')
      }
      return [status,log,received]
    }finally{
      clearTimeout(timeout)
      rtc.close()
      remote.close()
      window.WebSocket=original
    }
  })
  const seen=await session()
  assert.equal(seen[0],'ready')
  assert.deepEqual(seen[1].filter(([,topic])=>topic==='rt/uslam/server_log'),[['subscribe','rt/uslam/server_log']])
  assert.deepEqual(seen[2],['AS2MAP {}'])
  assert.equal((await session())[0],'ready')
  assert.ok(seen[1].filter(([type])=>type==='msg').every(([,topic])=>topic==='rt/uslam/client_command'))
}
