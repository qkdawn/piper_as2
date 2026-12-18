// Production UI with deterministic device responses. No ROS, robot or movement.
const assert = require('node:assert/strict')
const run = require('./offline-browser.cjs')

run({port:process.argv[2],allow:method=>method==='GET'},async(original,base)=>{
  const context=await original.context().browser().newContext({viewport:{width:1440,height:1000}})
  const requests=[],errors=[]
  const mapId='a'.repeat(32)
  let state={epoch:'browser-probe',mapId,frame:'map',phase:'idle',available:true,connected:true,
    pose:[0,0,0],waypoints:[],completed:0,path:[],freeHeading:true}
  context.on('page',page=>page.on('pageerror',error=>errors.push(error.message)))
  await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname
    if(url.origin!==base){errors.push(request.url());return route.abort()}
    if(path==='/live/status')return route.fulfill({json:{connected:false,armed:false}})
    if(path==='/api/navigation/state')return route.fulfill({json:state})
    if(path==='/sensors/maps/list')return route.fulfill({json:[{id:mapId,name:'浏览器验证地图',hasGrid:true}]})
    if(path==='/sensors/maps/grid')return route.fulfill({json:{width:4,height:4,resolution:1,origin:[0,0],pixels:Array(16).fill(254)}})
    if(path==='/api/navigation/control'){
      const data=request.postDataJSON()
      requests.push(data)
      if(data.op==='start')state={...state,phase:'running',waypoints:data.waypoints,completed:0}
      else if(data.op==='pause')state={...state,phase:'paused'}
      else if(data.op==='resume')state={...state,phase:'running'}
      else if(data.op==='stop')state={...state,phase:'stopped',waypoints:[]}
      else {errors.push('unexpected navigation command '+data.op);return route.abort()}
      return route.fulfill({json:state})
    }
    if(request.method()==='GET')return route.continue()
    errors.push(request.method()+' '+path)
    return route.abort()
  })
  try{
    let page=await context.newPage()
    await page.goto(base+'/real')
    let panel=page.getByRole('region',{name:'真机导航巡检',exact:true})
    await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
    await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
    await panel.getByLabel('第1站 X',{exact:true}).fill('1')
    await panel.getByLabel('第2站 Y',{exact:true}).fill('2')
    await panel.getByLabel('第2站朝向',{exact:true}).fill('90')
    await panel.getByRole('checkbox').uncheck()
    await panel.getByRole('button',{name:'开始巡检',exact:true}).click()
    await panel.getByRole('region',{name:'执行端巡检路线'}).waitFor()
    assert.deepEqual(requests,[{op:'start',mapId,waypoints:[[1,0,null],[0,2,Math.PI/2]]}])
    await page.close()
    // The independent fake executor progresses while there is no browser page.
    state={...state,completed:1}
    page=await context.newPage()
    await page.goto(base+'/real')
    panel=page.getByRole('region',{name:'真机导航巡检',exact:true})
    const execution=panel.getByRole('region',{name:'执行端巡检路线'})
    await execution.getByText('执行端路线 · 已完成 1 / 2 站',{exact:true}).waitFor()
    assert.equal(await execution.locator('[aria-current=step]').count(),1)
    assert.match(await execution.locator('[aria-current=step]').innerText(),/2\. 0\.00, 2\.00/)
    assert.equal(requests.length,1)
    await panel.getByRole('button',{name:'暂停',exact:true}).click()
    await panel.getByRole('button',{name:'继续',exact:true}).click()
    assert.deepEqual(requests.map(request=>request.op),['start','pause','resume'])
    assert.equal(state.completed,1)
    state={...state,phase:'arrived',completed:2}
    await execution.getByText('执行端路线 · 已完成 2 / 2 站',{exact:true}).waitFor()
    assert.equal(await execution.locator('[aria-current=step]').count(),0)
    assert.deepEqual(errors,[])
    console.log('Production browser UI: submit, close/reopen, executor progress, pause/resume passed (mock device responses)')
  }finally{await context.close()}
})
