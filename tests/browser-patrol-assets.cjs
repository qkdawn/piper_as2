// Read only the isolated catalog seeded by test_patrol_store.py.
const assert=require('node:assert/strict')
const {readFile}=require('node:fs/promises')
const offlineBrowser=require('./offline-browser.cjs')
offlineBrowser({
  port:process.argv[2],
  allow:(method,path)=>method==='GET'&&!path.startsWith('/live/')
},async(p,base)=>{
  await p.route(base+'/sensors/patrols',r=>{
    const req=r.request()
    if(req.method()==='POST'&&req.postDataJSON().op==='export')return r.continue()
    return r.fallback()
  })
  async function exportItem(){
    const download=p.waitForEvent('download')
    await p.click('#resourceExport')
    await p.click('dialog[open] .dcPrimary')
    return JSON.parse(await readFile(await (await download).path(),'utf8'))
  }
  // Provide a deterministic archived scene grid, independently of installed mines.
  const scene={id:'slam-'+'a'.repeat(64),name:'铜矿',type:'map',mode:'slam',
    sceneId:'minexplore',version:'a'.repeat(64),frame:'map'}
  const layout={width:80,height:80,resolution:.1,origin:[0,0],
    pixels:Array(6400).fill(254),cells:{free:6400,occupied:0}}
  await p.route(base+'/sensors/scene-maps',r=>r.fulfill({json:{items:[scene]}}))
  await p.route(base+'/sensors/scene-maps?id='+scene.id,r=>r.fulfill({json:{...layout,version:scene.version}}))
  const data=base+'/sensors/?replay=latest'
  const desk=p.locator('#patrolDesk')
  async function open(type,name){
    await p.click('#resourceTypes [data-type='+(type==='result'?'sim':'patrol')+']')
    const row=p.locator('#resourceList article.'+type).filter({hasText:name})
    const id=await row.getAttribute('data-id')
    await row.click()
    await p.locator('#resourceDetail #detailName').filter({hasText:name}).waitFor()
    await row.dblclick()
    await desk.waitFor()
    return id
  }
  await p.goto(data+'#library')
  const route=await open('route','北巷巡检')
  const url=new URL(await desk.locator('#openPatrol').getAttribute('href'))
  assert.equal(url.pathname,'/simulation')
  assert.equal(url.hash,'#nav')
  assert.equal(url.searchParams.get('patrolRoute'),route)
  await desk.locator('canvas').waitFor()
  const bundle=await exportItem()
  assert.deepEqual(bundle.routes[0].stops.map(s=>s.pointId),bundle.points.map(point=>point.id))
  await desk.locator('.reference').filter({hasText:'巷道口'}).click()
  await desk.locator('[aria-label=巡检点位置]').waitFor()
  assert.equal(await desk.locator('.reference').filter({hasText:'巡检路线'}).count(),2)
  assert.ok(await desk.getByLabel('移入回收站',{exact:true}).isDisabled())
  await p.keyboard.press('Escape')
  await open('result','北巷巡检')
  const trace=desk.locator('[aria-label=任务轨迹]')
  await trace.waitFor()
  const paths=trace.locator('polyline')
  assert.equal((await paths.first().getAttribute('points')).split(' ').length,300)
  assert.equal((await paths.nth(1).getAttribute('points')).split(' ').length,2)
  await desk.getByLabel('初始计划').uncheck()
  assert.equal(await paths.count(),1)
  assert.match(await desk.locator('aside').innerText(),/0\.35 m\/s/)
  assert.match(await desk.locator('aside').innerText(),/0\.070 m/)
  assert.match(await desk.locator('aside').innerText(),/碰撞接触步数\s*2/)
  await desk.getByLabel('查看轨迹采样点').press('Home')
  assert.match(await desk.locator('figcaption').innerText(),/^1 \/ 300 点/)
  assert.match(await desk.locator('figcaption').innerText(),/0\.30 m\/s/)
  const {results:[saved]}=await exportItem()
  assert.equal(saved.routeId,route)
  assert.equal(saved.track.length,300)
  assert.equal(saved.plan.length,2)
  assert.equal(saved.telemetry.length,300)
  await p.goto(data+'#patrol/routes/'+route)
  await desk.locator('[aria-label=巡检站序示意]').waitFor()
  await p.keyboard.press('Escape')
  // Preserve the real saved route and vary only the map returned by its source.
  const grid={...layout,version:'b'.repeat(64)}
  await p.route(base+'/sensors/maps/list',r=>r.fulfill({json:[
    {id:'test-floor',name:'室内地图',mode:'reference',plannable:true}
  ]}))
  await p.route(base+'/sensors/maps/grid?id=test-floor',r=>r.fulfill({json:grid}))
  const id=await open('route','楼内巡检')
  await desk.locator('#openPatrol').click()
  const planner=p.locator('#routePlanner')
  await planner.locator('#savedRoute:enabled').waitFor()
  assert.equal(await planner.locator('#savedRoute').inputValue(),id)
  assert.equal(await planner.locator('#patrolLoops').inputValue(),'2')
  grid.version='c'.repeat(64)
  await p.reload()
  await planner.locator('.navCatalog [role=status]').filter({hasText:'不匹配'}).waitFor()
  assert.equal(await planner.locator('#savedPoint option:not([disabled])').count(),0)
  await planner.locator('#patrol').click()
  assert.equal(await planner.locator('#savedRoute option:not([disabled])').count(),0)
  console.log('PASS unified patrol list, protected references, route versions and trajectory review')
})
