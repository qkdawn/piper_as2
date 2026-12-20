// Intercept simulation frames only. Editing must not send any control commands.
const assert=require('node:assert/strict')
const run=require('../fixtures/offline-browser.cjs')
run({port:process.argv[2],allow:m=>m==='GET'},async(page,base)=>{
 let state={navProfile:'onboard',scene:'arena',phase:'ready',run:'offline',revision:1,frame:1,t:0,active:true,localized:true,
  mapId:'c'.repeat(64),mapSaved:true,mapFrame:'map',mapName:'Test',map:{x:-4,y:-4,w:100,h:100,res:.1,cells:Buffer.alloc(10000).toString('base64')},
  pose:[0,0,0],cmd:[0,0,0],speed:0,path:[],scan:[],waypoints:[],body:{width:.4,length:.8,height:.5,mass:20}}
 await page.route('**/api/scenes',r=>r.fulfill({json:{scenes:[]}}))
 await page.route('**/api/state',r=>r.fulfill({json:state}))
 await page.route('**/api/scene-maps*',r=>r.fulfill({json:{items:[]}}))
 await page.route('**/sensors/patrols',r=>r.fulfill({json:{points:[],routes:[],revision:1}}))
 await page.goto(base+'/simulation#nav')
 await page.getByRole('button',{name:'多点巡检',exact:true}).click()
 assert.equal(await page.getByLabel('巡检规划器').count(),0)
 await page.locator('#patrolExample').click()
 await page.getByRole('button',{name:'精确坐标',exact:true}).click()
 const rows=page.locator('#patrolList li')
 const coordinates=()=>rows.evaluateAll(items=>items.map(li=>Array.from(li.querySelectorAll('input'),i=>i.value).join(',')))
 const initial=await coordinates()
 assert.equal(initial.length,2)
 assert.notEqual(initial[0],initial[1])
 await page.getByLabel('上移第2站').click()
 assert.deepEqual(await coordinates(),initial.slice().reverse())
 await page.getByLabel('删除第1站').click()
 assert.deepEqual(await coordinates(),initial.slice(0,1))
 await page.getByLabel('第1站朝向').fill('45')
 await page.getByLabel('第1站朝向').blur()
 assert.equal(await page.getByLabel('第1站朝向').inputValue(),'45')
 await page.locator('#patrolClear').click()
 assert.equal(await rows.count(),0)
 const map=await page.locator('#view #map').boundingBox()
 for(let i=0;i<24;i++){
   await page.mouse.click(map.x+map.width/2+(i%6-3)*40,map.y+map.height/2+(Math.floor(i/6)-2)*40)
 }
 assert.equal(await rows.count(),24)
 assert.ok(await page.locator('#nameRoute').isEnabled())
 await page.locator('#patrolClear').click()
 state={...state,revision:2,frame:2,phase:'running',goal:[1,2,0],waypoints:[[0,.85,.3],[0,1.65,0]],completed:3,loops:3,loop:2,waypoint_index:1,auto_yaw:[true,false]}
 await page.getByText('执行端路线 · 已完成 3 / 6 站',{exact:true}).waitFor()
 assert.match(await page.locator('.routeExecution [aria-current=step]').innerText(),/1.65/)
 state={...state,run:'restart',revision:1,frame:1,sceneVersion:'new',completed:1,loop:1}
 await page.getByText('执行端路线 · 已完成 1 / 6 站',{exact:true}).waitFor()
 console.log('Simulation editor and executor progress passed')
})
