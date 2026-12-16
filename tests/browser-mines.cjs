// Run on an isolated loopback dashboard with the scene library installed.
// Only the offline scene selector may write. This check never launches ROS.
const assert=require('node:assert/strict')
const offlineBrowser=require('./offline-browser.cjs')

// Exercise the browser interlocks with synthetic supervisor feedback. Keep
// every command in this block inside Playwright, including the reset cycle.
async function manualMapping(page,url,state){
  const events=[]
  const summaries=[]
  let acknowledge
  const stopped=new Promise(resolve=>{acknowledge=resolve})
  const save=route=>{
    summaries.push(route.request().postDataJSON().item)
    return route.fulfill({json:{}})
  }
  const frame={...state,active:false,map:null,mapId:null,mapFrame:null,mapSaved:false,localized:false,phase:'offline',frame:0,age:0,speed:0,yaw_rate:0,revision:state.revision+1}
  // Old servers auto-scan on launch and lack independent localization status.
  delete frame.localized
  const status=route=>route.fulfill({json:{...frame,frame:++frame.frame,t:frame.frame/10}})
  const commands=async route=>{
    const op=route.request().postDataJSON().op
    events.push(op)
    if(op==='drive')await stopped
    if(op==='survey')Object.assign(frame,{active:true,run:'mock-survey',phase:'mapping',manualMapping:true})
    if(op==='save_map')Object.assign(frame,{manualMapping:false,saving:true})
    if(op==='store_map')Object.assign(frame,{mapSaved:true,mapName:route.request().postDataJSON().name})
    if(op==='shutdown')Object.assign(frame,{active:false,phase:'offline'})
    if(op==='launch')Object.assign(frame,{active:true,phase:'ready',run:'mock-reset'})
    return route.fulfill({json:{revision:++frame.revision}})
  }
  await page.route(url+'/api/state',status)
  await page.route(url+'/api/control',commands)
  await page.route(url+'/sensors/activities',save)
  try{
    await page.click('.rail [data-page=collect]')
    await page.locator('#surveyMethod').waitFor()
    assert.equal(await page.inputValue('#surveyMethod'),'survey')
    await page.waitForResponse(r=>r.url()===url+'/api/state')
    await page.click('#launch:enabled')
    await page.locator('#message').filter({hasText:'重启本机工作台'}).waitFor()
    assert.deepEqual(events,[])
    frame.localized=false
    await page.waitForResponse(r=>r.url()===url+'/api/state')
    await page.click('#capture:enabled')
    await page.locator('#capture.on:disabled').waitFor()
    assert.equal(await page.locator('#stand,#down').count(),0)
    const choice=page.locator('.sceneChoice select')
    assert.ok(await choice.isEnabled())
    await choice.selectOption('lab')
    await page.locator('#switchEffects').filter({hasText:'放弃本次未完成的建图'}).waitFor()
    await page.click('#keepCurrent')
    assert.equal(await choice.inputValue(),state.scene)
    assert.deepEqual(events,['survey'])
    frame.map=state.map||{w:4,h:4,x:-2,y:-2,res:1,cells:Buffer.alloc(16).toString('base64')}
    frame.radius=.48
    await page.click('#simEnable:enabled')
    await page.locator('.pad [data-key=W]:enabled').waitFor()
    await Promise.all([
      page.waitForRequest(r=>r.url()===url+'/api/control'&&r.postDataJSON().op==='drive'),
      page.keyboard.down('w')
    ])
    // Stop while the drive is in flight. An accepted command still belongs in history.
    await page.keyboard.press('Space')
    acknowledge()
    await page.keyboard.up('w')
    await page.locator('.pad [data-key=W]:enabled').waitFor()
    assert.equal(events.at(-1),'pause')
    await page.click('#capture.on:enabled')
    await page.waitForFunction(()=>document.querySelector('#capture')?.textContent.includes('生成地图'))
    await page.locator('#phase[data-phase=mapping]').waitFor()
    if(events.at(-1)!=='save_map')await page.waitForResponse(r=>r.url()===url+'/api/control'&&r.request().postDataJSON().op==='save_map')
    assert.deepEqual(events.slice(-2),['pause','save_map'])
    Object.assign(frame,{phase:'ready',localized:true,saving:false})
    frame.mapId='d'.repeat(64)
    frame.mapFrame='map'
    await page.locator('#phase[data-phase=ready]').waitFor()
    assert.equal(await page.locator('.pad [data-key]:enabled').count(),0)
    await page.fill('#mapName','人工采集样例')
    await page.click('#mapSave:enabled')
    await page.locator('.mapSaveRow [role=status]').filter({hasText:'已保存'}).waitFor()
    assert.equal(await page.locator('#useSurveyMap,#mapPlan,#taskPlan').count(),0)
    assert.ok(page.url().endsWith('#capture'))
    assert.equal(events.at(-1),'store_map')
    await Promise.all([
      page.waitForResponse(r=>r.url()===url+'/api/control'&&r.request().postDataJSON().op==='launch'),
      page.click('#restart')
    ])
    assert.deepEqual(events.slice(-2),['shutdown','launch'])
    await page.locator('#phase[data-phase=ready]').waitFor()
    await page.click('#power')
    await page.locator('#launch').waitFor()
    assert.deepEqual(summaries.map(s=>s.mode),['manual','mapping'])
    assert.equal(summaries[1].sceneId,state.scene)
    assert.equal(summaries[1].version,frame.mapId)
    assert.equal(summaries[1].status,'completed')
    const sceneName=await choice.locator('option:checked').innerText()
    frame.mapName=sceneName+' · SLAM ddddddd'
    const item={mapId:frame.mapId,name:frame.mapName,created:1700000000000,resolution:.05,algorithm:'SLAM Toolbox'}
    const maps=route=>route.fulfill({json:{scene:frame.scene,items:[item,{...item,mapId:'e'.repeat(64),name:sceneName+' · 西巷'}]}})
    await page.route(url+'/api/scene-maps',maps)
    try{
      await page.click('.rail [data-page=map]')
      const menu=page.locator('#planMapChoice')
      await menu.locator('option[data-detail]').first().waitFor({state:'attached'})
      assert.deepEqual(await menu.locator('option').allTextContents(),['SLAM ddddddd','西巷'])
      assert.match(await menu.getAttribute('title'),/SLAM Toolbox · 5 cm/)
      await menu.click()
      await page.keyboard.press('Escape')
      assert.equal(await menu.inputValue(),'@scene')
      assert.equal(events.at(-1),'shutdown')
    }finally{await page.unroute(url+'/api/scene-maps',maps)}
  }catch(e){
    console.error(events.join(' '),await page.locator('#phase,#message,#saveMap,#simPermission').allTextContents())
    throw e
  }finally{
    acknowledge()
    await page.unroute(url+'/api/control',commands)
    await page.unroute(url+'/sensors/activities',save)
    await page.unroute(url+'/api/state',status)
  }
}

offlineBrowser({
  port:process.argv[2],viewport:{width:1440,height:900},timeout:30000,
  allow:(method,path)=>method==='GET'&&!path.startsWith('/live/'),
},async (page,url)=>{
  const errors=[]
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text())})
  const get=async endpoint=>(await page.request.get(url+'/api/'+endpoint)).json()
  const initial=await get('state')
  assert.equal(initial.active,false,'Use an idle, isolated dashboard')
  const {scenes}=await get('scenes')
  const ids=scenes.map(s=>s.id)
  for(const id of ['arena','minexplore','persephone','niosh-ex','niosh-sr'])assert.ok(ids.includes(id),id)
  const choice=page.getByRole('combobox',{name:'导航场景'})
  const option=id=>id==='arena'?'lab':id
  await page.route(url+'/api/control',route=>{
    if(route.request().postDataJSON().op==='scene')return route.continue()
    return route.fallback()
  })
  await page.goto(url+'/simulation')
  const select=async id=>{
    const start=performance.now()
    await choice.selectOption(option(id))
    await page.locator('.simDesk[data-scene="'+id+'"] #three[data-scene="'+id+'"]').waitFor()
    const state=await get('state')
    assert.equal(state.scene,id)
    assert.equal(state.active,false)
    assert.equal(await choice.inputValue(),option(id))
    assert.equal(await page.locator('.sceneNotice').count(),0)
    console.log('Preview',id,Math.round(performance.now()-start),'ms')
  }
  try{
    for(const item of scenes.filter(s=>s.id!=='arena')){
      await select(item.id)
      await page.locator('#view #three').waitFor()
      assert.ok(await page.isEnabled('#launch'))
      if(process.argv.includes('--screens')&&['minexplore','persephone','niosh-ex','niosh-sr'].includes(item.id)){
        await page.screenshot({path:'.cache/mine-'+item.id+'.png'})
        await page.selectOption('#lens','first')
        await page.screenshot({path:'.cache/mine-'+item.id+'-first.png'})
        await page.selectOption('#lens','top')
        await page.screenshot({path:'.cache/mine-'+item.id+'-top.png'})
        await page.selectOption('#lens','follow')
      }
      await page.click('.rail [data-page=collect]')
      assert.equal(await choice.inputValue(),item.id)
      await page.click('.rail [data-page=map]')
      await page.locator('.simDesk[data-task=nav]').waitFor()
      assert.equal(await choice.inputValue(),item.id)
      assert.equal(await page.inputValue('#goal'),item.goal.join(','))
      if(!(await get('state')).mapId){
        await page.locator('.navEmpty button').waitFor()
        assert.ok(await page.isHidden('#go'))
        await page.click('.rail [data-page=operate]')
        continue
      }
      await page.click('#patrolMode')
      const stops=page.locator('#patrolList [data-waypoint]')
      assert.equal(await stops.count(),0)
      await page.click('#patrolExample')
      assert.equal(await stops.count(),item.patrol.length)
      assert.deepEqual(await stops.locator('.stopPosition').allTextContents(),
        item.patrol.map(p=>p.map(n=>n.toFixed(2)).join(', ')))
      await page.click('.rail [data-page=operate]')
    }
    await manualMapping(page,url,await get('state'))
    await page.reload()
    await select('arena')
    await page.click('.rail [data-page=map]')
    await page.locator('.simDesk[data-task=nav]').waitFor()
    assert.equal(await page.inputValue('#goal'),'5,0,90')
    assert.deepEqual(errors,[])
  }finally{
    if((await get('state')).scene!==initial.scene){
      await page.reload()
      await select(initial.scene)
    }
  }
  console.log('PASS underground scene selection, 3D previews, per-scene goals and patrols')
})
