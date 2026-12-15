// Read only the isolated catalog seeded by test_patrol_store.py.
const assert=require('node:assert/strict')
const offlineBrowser=require('./offline-browser.cjs')
offlineBrowser({
  port:process.argv[2],
  allow:(method,path)=>method==='GET'&&!path.startsWith('/live/')
},async(p,base)=>{
  await p.goto(base+'/sensors/?replay=latest#library')
  await p.click('#patrolAssets')
  const desk=p.locator('#patrolDesk')
  await desk.locator('.patrolRow[data-id]').filter({hasText:'北巷巡检'}).click()
  const url=new URL(await desk.locator('#openPatrol').getAttribute('href'))
  assert.equal(url.pathname,'/simulation')
  assert.equal(url.hash,'#nav')
  assert.ok(url.searchParams.has('patrolRoute'))
  await desk.locator('.reference').filter({hasText:'巷道口'}).click()
  assert.equal(await desk.locator('.reference').count(),2)
  assert.ok(await desk.getByLabel('删除',{exact:true}).isDisabled())
  await desk.locator('[data-kind=results]').click()
  const trace=desk.locator('[aria-label=任务轨迹]')
  await trace.waitFor()
  assert.equal((await trace.locator('polyline').getAttribute('points')).split(' ').length,300)
  await desk.getByLabel('查看轨迹采样点').press('Home')
  assert.match(await desk.locator('figcaption').innerText(),/^1 \/ 300 点/)
  await p.click('#showLibrary')
  // Preserve the real saved route and vary only the map returned by its source.
  const grid={version:'b'.repeat(64),width:80,height:80,resolution:.1,origin:[0,0],
    pixels:Array(6400).fill(254),cells:{free:6400,occupied:0}}
  await p.route(base+'/sensors/maps/list',r=>r.fulfill({json:[
    {id:'test-floor',name:'室内地图',mode:'reference',plannable:true}
  ]}))
  await p.route(base+'/sensors/maps/grid?id=test-floor',r=>r.fulfill({json:grid}))
  await p.click('#patrolAssets')
  const floor=desk.locator('.patrolRow[data-id]').filter({hasText:'楼内巡检'})
  await floor.click()
  const id=await floor.getAttribute('data-id')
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
  console.log('PASS linked patrol assets, protected references and recorded trajectory')
})
