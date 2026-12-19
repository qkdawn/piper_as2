// Production UI with mock responses by default; --ros uses the isolated ROS
// simulator through the production HTTP adapter. Never connects to a robot.
const assert = require('node:assert/strict')
const run = require('./offline-browser.cjs')

run({port:process.argv[2],allow:method=>method==='GET'},async(original,base)=>{
  const real=process.argv.includes('--ros')
  const catalog=process.argv.includes('--catalog')
  const context=await original.context().browser().newContext({viewport:{width:1440,height:1000}})
  const requests=[],errors=[]
  const mapId=real?(await (await fetch(base+'/api/navigation/state')).json()).mapId:
    catalog?(await (await fetch(base+'/sensors/maps/list')).json()).find(map=>map.source==='offline-fixture').id:'a'.repeat(32)
  let state={epoch:'browser-probe',mapId,frame:'map',phase:'idle',available:true,connected:true,
    pose:[0,0,0],waypoints:[],completed:0,path:[],freeHeading:true}
  context.on('page',page=>page.on('pageerror',error=>errors.push(error.message)))
  await context.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname
    if(url.origin!==base){errors.push(request.url());return route.abort()}
    if(path==='/live/status')return route.fulfill({json:{connected:false,armed:false}})
    if(path==='/api/navigation/state')return real?route.continue():route.fulfill({json:state})
    if(path==='/sensors/maps/list'&&!catalog)return route.fulfill({json:[{id:mapId,name:'浏览器验证地图',hasGrid:true}]})
    if(path==='/sensors/maps/grid'&&!catalog)return route.fulfill({json:{width:4,height:4,resolution:1,origin:[0,0],pixels:Array(16).fill(254)}})
    if(path==='/api/navigation/control'){
      const data=request.postDataJSON()
      requests.push(data)
      if(real)return route.continue()
      if(data.op==='start')state={...state,pending:'browser-command',phase:'running',waypoints:data.waypoints,loops:data.loops||1,total:data.waypoints.length*(data.loops||1),completed:0}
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
    await page.locator('#driver').waitFor()
    assert.equal(await page.locator('.live-navigation').count(),0)
    await page.locator('.rail [data-page=map]').click()
    await page.getByRole('link',{name:'真机巡检',exact:true}).click()
    let panel=page.getByRole('region',{name:'真机导航巡检',exact:true})
    await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
    if(catalog){
      await panel.locator('canvas[width="3"][height="2"]').waitFor()
      assert.equal(await panel.getByLabel('巡检地图',{exact:true}).inputValue(),mapId)
    }
    await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
    await panel.getByLabel(real?'第1站 Y':'第1站 X',{exact:true}).fill(real?'0.85':'1')
    await panel.getByLabel('第2站 Y',{exact:true}).fill(real?'1.65':'2')
    await panel.getByLabel('第2站朝向',{exact:true}).fill('90')
    await panel.getByRole('checkbox').uncheck()
    await panel.getByRole('button',{name:'开始巡检',exact:true}).click()
    if(!real){
      const acknowledgement=panel.getByText('指令已发送，等待机载确认',{exact:true})
      await acknowledgement.waitFor()
      const diagnostics=panel.getByRole('region',{name:'速度诊断'})
      await diagnostics.getByText('当前机载版本未提供速度诊断').waitFor()
      const sample={age:.1,count:12,nonzero:9,v:[.12,0,0]}
      const motion={nav:sample,smooth:sample,output:{...sample,v:[0,0,0]},published:null,
        drive:{age:.1,enabled:true,matched:true},collision:{age:4,zone:'CheckBase',action:'stop'}}
      state={...state,motion,age:.1,bodyVelocity:{age:.1,v:[.002,0,null]},
        lastMotion:{...motion,phase:'stopped',completedAt:'2026-01-02T10:20:30Z'}}
      await diagnostics.getByText('防碰撞后当前为零').waitFor()
      assert.match(await diagnostics.innerText(),/停车 · CheckBase/)
      assert.match(await diagnostics.innerText(),/9\/12/)
      state={...state,motion:{...motion,collision:{...motion.collision,age:.1}}}
      await diagnostics.getByText(/近期停车事件 CheckBase/).waitFor()
      state={...state,age:5}
      await diagnostics.getByText('机载快照已过期').waitFor()
      assert.match(await diagnostics.innerText(),/0\.002/)
      await diagnostics.getByRole('button',{name:'上次快照'}).click()
      assert.match(await diagnostics.innerText(),/冻结快照/)
      assert.doesNotMatch(await diagnostics.innerText(),/机身实测/)
      state={...state,age:.1}
      assert.equal(await panel.locator('[role=alert]').count(),0)
      await page.reload()
      await acknowledgement.waitFor()
      assert.equal(requests.length,1)
      state={...state,pending:undefined,ack:'browser-command'}
      await acknowledgement.waitFor({state:'hidden'})
    }
    await panel.getByRole('region',{name:'执行端巡检路线'}).waitFor()
    assert.deepEqual(requests,[{op:'start',mapId,waypoints:real?[[0,.85,null],[0,1.65,Math.PI/2]]:[[1,0,null],[0,2,Math.PI/2]]}])
    await page.close()
    // Observe executor progress while no browser page exists. Only mock mode
    // advances the fixture here; ROS mode waits for the independent simulator.
    if(real){
      const deadline=Date.now()+45000
      let progress
      do{
        progress=await (await fetch(base+'/api/navigation/state')).json()
        if(Date.now()>deadline)throw Error('Executor did not progress with browser closed: '+JSON.stringify(progress))
        if(progress.completed<1)await new Promise(resolve=>setTimeout(resolve,100))
      }while(progress.completed<1)
      assert.equal(progress.completed,1)
      assert.equal(progress.phase,'running')
    }else state={...state,completed:1}
    page=await context.newPage()
    await page.goto(base+'/real#patrol')
    panel=page.getByRole('region',{name:'真机导航巡检',exact:true})
    const execution=panel.getByRole('region',{name:'执行端巡检路线'})
    await execution.getByText('执行端路线 · 已完成 1 / 2 站',{exact:true}).waitFor({timeout:60000})
    assert.ok(await panel.getByRole('button',{name:'返航',exact:true}).isDisabled())
    assert.ok(await panel.getByRole('button',{name:'停止',exact:true}).isEnabled())
    assert.equal(await execution.locator('[aria-current=step]').count(),1)
    assert.match(await execution.locator('[aria-current=step]').innerText(),real?/2\. 0\.00, 1\.65/:/2\. 0\.00, 2\.00/)
    assert.equal(requests.length,1)
    await panel.getByRole('button',{name:'暂停',exact:true}).click()
    const resume=panel.getByRole('button',{name:'继续',exact:true})
    await resume.waitFor()
    if(real)await page.waitForFunction(async()=>!(await (await fetch('/api/navigation/state')).json()).cancelling)
    await resume.click()
    assert.deepEqual(requests.map(request=>request.op),['start','pause','resume'])
    if(!real){assert.equal(state.completed,1);state={...state,phase:'arrived',completed:2}}
    await execution.getByText('执行端路线 · 已完成 2 / 2 站',{exact:true}).waitFor({timeout:60000})
    assert.equal(await execution.locator('[aria-current=step]').count(),0)
    if(!real){
      await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
      await panel.getByRole('button',{name:'添加巡检点',exact:true}).click()
      await panel.getByRole('checkbox').uncheck()
      await panel.getByLabel('巡检圈数',{exact:true}).fill('1.5')
      await panel.getByRole('button',{name:'开始巡检',exact:true}).click()
      await panel.getByRole('alert').getByText('巡检圈数必须为正整数',{exact:true}).waitFor()
      assert.equal(requests.length,3)
      await panel.getByLabel('巡检圈数',{exact:true}).fill('2')
      await panel.getByRole('button',{name:'开始巡检',exact:true}).click()
      await execution.getByText('执行端路线 · 已完成 0 / 4 站',{exact:true}).waitFor()
      assert.equal(requests.at(-1).loops,2)
      assert.equal(requests.at(-1).waypoints.length,2)
    }
    assert.deepEqual(errors,[])
    console.log('Production browser UI: submit, close/reopen, executor progress, pause/resume passed ('+(real?'real isolated Nav2 simulation':'mock device responses')+')')
  }finally{await context.close()}
})
