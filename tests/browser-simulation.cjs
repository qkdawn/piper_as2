// Run against a separately started loopback dashboard with --offline.
const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.argv[2] || 8875,
  allow: (method, path) => !path.startsWith('/live/') && (method !== 'POST' || path === '/api/simulation')
}, async (p, base) => {
  // Keep this test independent of the operator's resource store.
  const writes=[]
  await p.route(base+'/api/archive',route=>{
    if (route.request().method() === 'GET') return route.fallback()
    writes.push(route.request().postDataJSON())
    if(process.argv.includes('--isolated-store'))return route.continue()
    return route.fulfill({json:{}})
  })
  if(!process.argv.includes('--bench')){
    const feedback={connected:true,ip:'192.168.1.96',mode:3,rpy_deg:[1,2,3],joints_rad:Array(12).fill(.2)}
    await p.route('**/api/overview/live',route=>route.fulfill({json:feedback}))
    await p.goto(base+'/?settings')
    await p.locator('.preferences-modal').waitFor()
    await p.getByLabel('隐藏最近工作').check()
    assert.ok(await p.locator('.recent').isHidden())
    await p.getByLabel('隐藏最近工作').uncheck()
    await p.keyboard.press('Escape')
    await p.locator('#robot canvas').waitFor()
    await p.locator('#connection.online').waitFor()
    assert.equal(await p.locator('#legGrid span').count(),12)
    assert.equal(await p.innerText('#yaw'),'3.00°')
    await p.locator('#markers:enabled').waitFor()
    await p.click('#markers')
    assert.equal(await p.getAttribute('#markers','aria-pressed'),'true')
    await p.selectOption('#viewpoint',{index:2})
    await p.click('#homeView')
    assert.equal(await p.locator('#viewpoint').evaluate(el=>el.selectedIndex),0)
    await p.click('#enlarge')
    await p.waitForSelector('#twin.expanded')
    await p.keyboard.press('Escape')
    feedback.connected=false
    await p.locator('.legs').waitFor({state:'hidden'})
    assert.equal(await p.locator('#robot canvas').count(),1)
    await p.click('#ws-toggle')
    assert.equal(await p.getAttribute('#ws-toggle','aria-expanded'),'false')
    await p.click('#ws-focus')
    await p.keyboard.press('Escape')
    assert.equal(await p.getAttribute('#ws-focus','aria-pressed'),'false')
  }
  if(process.argv.includes('--bench')) await p.goto(base+'/simulation')
  else await p.click('.envSwitch [data-env=sim]')
  if(!process.argv.includes('--bench')){
    await p.waitForURL(base+'/simulation')
    await p.goto(base+'/lab?source=bookmark')
    await p.waitForSelector('.simDesk[data-task=nav]')
    await p.click('.rail [data-page=operate]')
    await p.waitForURL(base+'/simulation')
    assert.equal(await p.getAttribute('.rail [aria-current=page]','data-page'),'operate')
    assert.deepEqual(await p.locator('.pad [data-key]').evaluateAll(keys=>keys.map(k=>k.dataset.key)),['Z','W','C','A','S','D'])
    assert.equal(await p.locator('.pad [data-key]:enabled').count(),0)
    await p.click('.rail [data-page=collect]')
    await p.waitForSelector('.simDesk[data-task=capture]')
    assert.equal(await p.locator('[data-mode=onboard],#device-link').count(),0)
    await p.click('.rail .preferences')
    await p.click('.preferences-modal [aria-label="关闭"]')
    await p.waitForURL(base+'/simulation#capture')
    await p.click('.rail [data-page=map]')
    await p.waitForURL(base+'/simulation#nav')
    await p.selectOption('select[aria-label="导航场景"]','choose')
    await p.locator('#planMapChoice').waitFor()
    assert.equal(await p.getAttribute('.envSwitch [aria-pressed=true]','data-env'),'sim')
    await p.click('.rail [href="/simulation"]')
    await p.waitForURL(base+'/simulation')
    await p.click('.rail [data-page=map]')
    await p.selectOption('select[aria-label="导航场景"]','lab')
    await p.waitForURL(base+'/simulation#nav')
    await p.click('.rail [data-page=operate]')
    const origin=await p.evaluate(()=>performance.timeOrigin)
    for(let i=0;i<2;i++){
      const canvas=await p.waitForSelector('#three')
      await p.click('.rail [data-page=map]')
      await p.waitForURL(base+'/simulation#nav')
      assert.equal(await p.getAttribute('.rail [aria-current=page]','data-page'),'map')
      await p.click('#experiment')
      await p.waitForSelector('#robot canvas')
      await p.waitForFunction(el=>!el.isConnected&&el.getContext('webgl2').isContextLost(),canvas)
      await canvas.dispose()
      await p.click('.simTabs a[href="/simulation"]')
      await p.waitForSelector('.simDesk[data-task=operate]')
      assert.equal(await p.locator('#simActions .simActions').count(),1)
      assert.equal(await p.evaluate(()=>performance.timeOrigin),origin)
    }
  }
  await p.click('#experiment')
  const click=op=>p.locator('[data-op="'+op+'"]').click()
  const read=async()=>await (await p.request.get(base+'/api/simulation')).json()
  const waitPhase=async state=>p.locator('#phase[data-state="'+state+'"]').waitFor()
  if(!process.argv.includes('--bench')){
    await waitPhase('stopped')
    await click('start')
  }
  await waitPhase('paused')
  await p.locator('#robot canvas').waitFor()
  await p.waitForFunction(()=>document.getElementById('jointCount').textContent.includes('12 / 12'))
  const first=await read()
  if(process.argv.includes('--bench')){
    console.log('READY')
    process.stdin.resume()
    await new Promise(resolve=>process.stdin.once('end',resolve))
    return
  }
  assert.equal(writes.length,0)
  const level=p.getByLabel('录制内容')
  await level.selectOption({label:'完整录制'})
  await p.click('#capture')
  assert.ok(await level.isDisabled())
  await click('step')
  await p.waitForFunction(()=>document.getElementById('simFrame').textContent==='第 1 帧')
  assert.equal((await read()).frame,1)
  await click('slow')
  await waitPhase('running')
  await p.waitForFunction(()=>Number(document.getElementById('simTime').textContent)>.05)
  await click('pause')
  await waitPhase('paused')
  const freeze=await read()
  await p.screenshot({path:'.cache/sim-wide.png',fullPage:true})
  assert.equal((await read()).frame,freeze.frame)
  assert.ok(freeze.position_m[2]<first.position_m[2])
  await click('reset')
  await p.waitForFunction(()=>document.getElementById('simFrame').textContent==='第 0 帧')
  assert.notEqual((await read()).instance,first.instance)
  await p.getByText('仿真记录已保存').waitFor()
  assert.equal(writes[0].start,true)
  assert.equal(writes.at(-1).finish,true)
  assert.ok(writes.every(batch=>batch.id===writes[0].id&&batch.mode==='mujoco'&&batch.full))
  const frames=writes.flatMap(batch=>batch.frames)
  if(process.argv.includes('--isolated-store')){
    const saved=await p.evaluate(async id=>(await fetch('/sensors/simulation/read?id='+id)).json(),writes[0].id)
    assert.equal(saved.info.finished,true)
    assert.equal(saved.info.frames,frames.length)
    assert.deepEqual(saved.frames[0],frames[0])
  }
  assert.equal(frames[0].elapsed,0)
  assert.equal(frames[0].event,'开始实验')
  assert.equal(frames[0].angles.length,12)
  assert.ok(frames.length>=3&&frames.every((f,i)=>f.truth.length===3&&f.instance===first.instance&&
    (!i||f.elapsed>frames[i-1].elapsed)))
  await p.setViewportSize({width:390,height:844})
  await p.screenshot({path:'.cache/sim-narrow.png',fullPage:true})
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  await click('resume')
  await waitPhase('running')
  await p.waitForFunction(()=>Number(document.getElementById('simTime').textContent)>1)
  await click('stop')
  await waitPhase('stopped')
  assert.equal(await p.locator('#height').innerText(),'—')
  assert.equal((await read()).valid,false)
  // Simulate Nav2 feedback without starting ROS or issuing motion commands.
  writes.length=0
  let frame=0
  await p.route(base+'/api/state',route=>route.fulfill({json:{
    active:true,run:'test',revision:1,frame:++frame,t:frame/10,truth:[0,0,0],phase:'ready',
    scan:[],walls:[],cloud:[[0,0]],local:{},global:{},
  }}))
  await p.click('.simTabs a[href="/simulation"]')
  await p.setViewportSize({width:1360,height:840})
  await p.click('#capture')
  await p.click('.rail [data-page=map]')
  await p.waitForResponse(r=>r.url().endsWith('/api/state'))
  await p.waitForResponse(r=>r.url().endsWith('/api/state'))
  await p.click('#capture')
  await p.getByText('仿真记录已保存').waitFor()
  const samples=writes.flatMap(batch=>batch.frames)
  assert.equal(writes[0].mode,'manual')
  assert.equal(writes.at(-1).mode,'auto')
  assert.ok(samples.some(f=>f.event==='切换模式'))
  assert.ok(samples.every(f=>f.motion&&!('local' in f)&&!('global' in f)&&!('cloud' in f)))
  await p.click('#recent')
  await p.locator('#leave').waitFor()
  // A field-map rehearsal is a real archive of the planar controller, not
  // Nav2 feedback. It must retain the exact map fingerprint on every sample.
  writes.length=0
  const gridPath='/sensors/?replay=latest&env=sim#map/plan/room-test'
  await p.route(base+'/sensors/maps/list',r=>r.fulfill({json:[
    {id:'room-test',mode:'reference',name:'回归栅格',plannable:true},
  ]}))
  await p.route(base+'/sensors/maps/grid?id=room-test',r=>r.fulfill({json:{
    version:'b'.repeat(64),origin:[0,0],resolution:.1,width:40,height:40,
    pixels:Array(1600).fill(254),cells:{free:1600,occupied:0},
  }}))
  await p.goto(base+gridPath)
  const grid=p.locator('#routePlanner #map')
  const {width,height}=await grid.boundingBox()
  for(const x of [.44,.55])await grid.click({position:{x:width*x,y:height/2}})
  await p.click('#capture:enabled')
  await p.click('#routePlanner #go')
  await p.getByText('仿真记录已保存').waitFor()
  const poses=writes.flatMap(batch=>batch.frames)
  assert.equal(writes[0].mode,'grid')
  assert.ok(poses.length>=5&&poses.every(f=>f.mapId==='b'.repeat(64)&&f.mapFrame==='map'))
  assert.equal(poses.at(-1).phase,'arrived')
  if(process.argv.includes('--isolated-store')){
    const key=writes[0].id
    await p.goto(base+'/sensors/?replay=latest&env=sim#view/'+key)
    await p.locator('.traceFields').filter({hasText:'bbbbbbbb'}).waitFor()
    assert.equal(await p.locator('#takeover,#simEnable,#device-link,#bag,.mapLink').count(),0)
    await p.click('#showLibrary')
    await p.locator('.resource.sim[data-mode=grid][data-id="'+key+'"]').click()
    await p.locator('#quickView .runChart circle').waitFor()
  }
  console.log('PASS: offline navigation, WebGL, step, slow, pause, reset, resume, stop, 1360/390px')
})
