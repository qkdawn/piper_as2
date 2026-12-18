const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.env.NAV_PORT || 8765,
  viewport: {width:1440, height:930}, timeout: 13000, args: ['--disable-accelerated-2d-canvas'],
  allow: (method, path) => method !== 'POST' || path === '/api/control'
}, async (page, url) => {
  page.on('console', m => { if (m.type() === 'error') console.log(m.text().slice(0, 220)) })
  let last,owner
  page.on('request',req=>{
    const watch=req.headers()['x-simulation-watch']
    if(!watch)return
    const now=Date.now()
    if(owner===watch&&last&&now-last>600)console.log('watch gap ms',now-last)
    owner=watch
    last=now
  })
  const state=async()=>await (await page.request.get(url+'/api/state')).json()
  const initial=await state()
  const binding={kind:'scene',id:initial.scene,version:initial.mapId,frame:initial.mapFrame}
  const points=['outbound','return'].map(id=>({id,name:id,binding,x:0,y:.8,yaw:null}))
  await page.route(url+'/sensors/patrols',route=>route.fulfill({json:
    route.request().method()==='GET'?{points,routes:[],results:[],revision:0}:{id:'test'}}))
  const summaries=[]
  await page.route(url+'/sensors/activities',route=>{
    summaries.push(route.request().postDataJSON().item)
    return route.fulfill({json:{}})
  })
  await page.goto(url+(process.env.NAV_PATH||'/lab'))
  await page.waitForSelector('#space')
  assert.equal(await page.locator('#go,#plan,#replay,#map,#space').count(),5)
  assert.equal(await page.locator('#lease,#owner,#identity,#handoff,#acquire,#release,#other').count(),0)
  assert.equal(await page.getByText('合成地图').count(),0)
  assert.ok(await page.locator('#scrub').isHidden())
  await page.waitForFunction(()=>!document.querySelector('#space').disabled)
  await page.screenshot({path:'.cache/console-ready.png',fullPage:true})
  if(initial.replay_available){
    await page.click('#replay')
    await page.locator('#scrub').waitFor()
    await page.click('#play')
    const seek=page.locator('#seek')
    const navStart=Number(await seek.inputValue())
    if(await page.isVisible('#segment')){
      await page.selectOption('#segment','map')
      await page.locator('#phase[data-phase=mapping]').waitFor()
      await page.click('#play')
      await page.screenshot({path:'.cache/console-slam.png',fullPage:true})
      await page.selectOption('#segment','nav')
      await page.click('#play')
    }
    await seek.evaluate((e,start)=>{e.value=Math.floor(start+(e.max-start)*.52);e.dispatchEvent(new Event('input'))},navStart)
    await page.locator('#phase[data-phase=running]').waitFor()
    await page.waitForFunction(()=>!document.querySelector('#space').disabled)
    await page.screenshot({path:'.cache/console-wide.png',fullPage:true})
    await page.click('#space')
    await page.locator('#view #three').waitFor()
    await page.screenshot({path:'.cache/console-3d.png',fullPage:true})
    await page.click('#flat')
    await page.setViewportSize({width:390,height:844})
    await page.screenshot({path:'.cache/console-mobile.png',fullPage:true})
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await page.click('#leave')
    await page.setViewportSize({width:1440,height:930})
  }else{
    assert.ok(await page.isDisabled('#replay'))
  }
  const stops=page.locator('#patrolList [data-waypoint]')
  if(initial.map){
    await page.locator('[aria-label=巡检规划器]:visible').first().selectOption('Nav2')
    await page.click('#patrolMode')
    await page.click('#patrolExample')
    assert.equal(await stops.count(),2)
    assert.equal(await stops.locator('.stopYaw[data-auto="true"]').count(),2)
    assert.ok(await page.isEnabled('#go'))
    await stops.last().locator('.move-up').click()
    assert.match(await stops.first().innerText(),/1\.65/)
    await stops.first().locator('.remove-stop').click()
    assert.ok(await page.isDisabled('#plan'))
    await page.click('#patrolClear')
    assert.equal(await stops.count(),0)
    // Two named stops can share a pose but have different uses and references.
    if(initial.mapId&&await page.locator('.rail').count()){
      await page.selectOption('#savedPoint','return')
      await page.selectOption('#savedPoint','outbound')
      assert.deepEqual(await stops.locator('.stopPosition').allTextContents(),['return','outbound'])
      await stops.last().locator('.move-up').click()
      assert.deepEqual(await stops.locator('.stopPosition').allTextContents(),['outbound','return'])
      await page.click('#patrolClear')
    }
    const rect=await page.locator('#map').boundingBox()
    const x=rect.x+rect.width*.5,y=rect.y+rect.height*.275
    await page.mouse.click(x,y)
    assert.equal(await stops.count(),1)
    await page.click('#singleMode')
    await page.click('.navAdvanced summary')
    await page.check('#showLocal')
    await page.uncheck('#showPrediction')
    assert.ok(await page.isChecked('#showPlan'))
    await page.check('#showPrediction')
    const diagnostics=page.locator('.navAdvanced .navDiagnostics')
    assert.equal(await diagnostics.locator('tbody tr').count(),4)
    await diagnostics.locator('select').selectOption('evaluation')
    assert.match(await diagnostics.innerText(),/跟踪 RMSE/)
    await diagnostics.locator('select').selectOption('commands')
    await diagnostics.scrollIntoViewIfNeeded()
    await page.screenshot({path:'.cache/console-diagnostics.png',fullPage:true})
    await page.click('.navAdvanced summary')
    await page.mouse.click(x,y)
    assert.equal(await page.inputValue('#yaw'),'')
    await page.mouse.move(x,y)
    await page.mouse.down()
    await page.mouse.move(x+25,y+25)
    await page.mouse.up()
    assert.equal(await page.inputValue('#yaw'),'-45')
    assert.equal(await page.inputValue('#goal'),'custom')
    // A status refresh must not overwrite the operator's uncommitted heading.
    await page.fill('#yaw','-27')
    await page.waitForResponse(r=>r.url().endsWith('/api/state'))
    await page.locator('#showFeedback').evaluate(button=>button.click())
    await page.locator('#feedback').waitFor()
    assert.equal(await page.inputValue('#yaw'),'-27')
    await page.click('#closeFeedback')
    await page.selectOption('#goal','5,0,90')
    assert.equal(await page.inputValue('#yaw'),'90')
  }else{
    await page.locator('.navEmpty button').waitFor()
    assert.ok(await page.isHidden('#go'))
    assert.ok(await page.isDisabled('#plan'))
    assert.equal(await page.innerText('#launch'),'启动仿真')
  }
  assert.equal(summaries.length,0,'read-only replay and planning do not generate activity logs')
  if(process.argv.includes('--run')){
    assert.ok(initial.map,'Run the explicit indoor mapping demo before testing navigation')
    await page.click('#plan')
    const phase=async (name,timeout=30000)=>{
      try{
        await page.locator(`#phase[data-phase="${name}"]`).waitFor({timeout})
        console.log(name)
      }catch(e){
        console.log(await page.locator('#phase').innerText(),await page.locator('#message').innerText())
        throw e
      }
    }
    await phase('preview',150000)
    const s=await state()
    assert.ok(s.travel<.001&&s.path.length>60&&s.local&&s.global)
    await page.click('#go');await phase('running')
    await page.waitForFunction(()=>Number(document.querySelector('#travel').textContent)>.32)
    if(await page.locator('.rail').count()){
      const active=await state()
      for(const mode of ['operate','collect','map']){
        await page.click('.rail [data-page='+mode+']')
        await phase('paused')
        const paused=await state()
        assert.equal(paused.run,active.run)
        assert.equal(paused.mapId,active.mapId)
        assert.equal(paused.phase,'paused')
        assert.deepEqual(paused.goal,active.goal)
      }
    }else{
      await page.click('#go');await phase('paused')
    }
    await page.click('#go');await phase('running')
    await page.waitForFunction(()=>Number(document.querySelector('#travel').textContent)>2.8||
      document.querySelector('#phase').dataset.phase!=='running',null,{timeout:25000})
    const midway=await state()
    console.log('midway',midway.phase,midway.note,midway.travel,await page.locator('#message').innerText())
    assert.ok(midway.travel>2.7)
    await phase('arrived',45000)
    // Full-page capture can block software WebGL longer than the motion watchdog.
    await page.screenshot({path:'.cache/console-live.png',fullPage:true})
    const f=await state()
    console.log('arrival',f.truth,f.travel,f.contacts,f.registrations,f.replans)
    assert.ok(f.contacts===0&&Math.hypot(f.truth[0]-5,f.truth[1])<.3&&f.travel>5.2)
    await page.click('#power')
    await phase('offline',25000)
    await page.click('#patrolMode')
    await page.click('#patrolExample')
    await page.click('#plan')
    await phase('preview',150000)
    const preview=await state()
    assert.equal(preview.waypoints.length,2)
    if(!preview.networkActive)assert.deepEqual(preview.route_ids,[])
    assert.deepEqual(preview.auto_yaw,[true,true])
    assert.ok(preview.waypoints.every(p=>Math.abs(p[2]-Math.PI/2)<.25))
    assert.deepEqual([preview.body.length,preview.body.width,preview.body.height],[.72,.378,.457])
    assert.equal(preview.completed,0)
    assert.ok(preview.path.length>5&&preview.travel<.001)
    await page.screenshot({path:'.cache/console-patrol.png',fullPage:true})
    await stops.first().locator('.move-down').click()
    assert.ok(await page.isEnabled('#go'))
    await stops.last().locator('.move-up').click()
    await page.click('#go')
    await phase('running')
    // A new page can observe but cannot keep the previous owner's motion alive.
    await page.reload()
    await phase('paused')
    assert.equal((await state()).completed,0)
    await page.click('#go')
    await phase('running')
    await page.locator('#patrolProgress[data-completed="1"]').waitFor({timeout:25000})
    await page.click('#go')
    await phase('paused')
    assert.equal((await state()).completed,1)
    assert.equal(await stops.last().getAttribute('aria-current'),'step')
    await page.click('#go')
    await phase('arrived',30000)
    const final=await state()
    assert.equal(final.completed,2)
    assert.equal(final.contacts,0)
    assert.ok(Math.hypot(final.truth[0],final.truth[1]-1.65)<.3)
    console.log('patrol',final.route_ids,final.completed,final.truth,final.travel,final.contacts)
    await page.screenshot({path:'.cache/console-patrol-complete.png',fullPage:true})
    await page.click('#plan')
    await phase('preview')
    await page.click('#cancel')
    await phase('ready')
    assert.deepEqual((await state()).waypoints,[])
    await page.click('#power')
    await phase('offline',25000)
  }
  console.log('PASS navigation console')
})
