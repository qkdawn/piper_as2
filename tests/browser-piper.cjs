const assert=require('node:assert/strict')
const offlineBrowser=require('./offline-browser.cjs')

// Use a private dashboard from tests.as2_fixture.isolated_dashboard.
offlineBrowser({port:process.argv[2],timeout:35000,
  allow:(method,path)=>method==='GET'||path==='/api/simulation'
},async(page,base)=>{
  await page.goto(base+'/simulation?mode=mujoco')
  const action=async op=>{
    const response=page.waitForResponse(r=>r.url().endsWith('/api/simulation')&&r.request().method()==='POST')
    const [reply]=await Promise.all([response,page.click('[data-op='+op+']')])
    const result=await reply.json()
    assert.ok(!result.error,result.error)
    return result
  }
  await page.locator('#phase[data-state=stopped]').waitFor()
  const start=await action('start_piper')
  assert.equal(start.piper.joints.length,6)
  await page.locator('.piper').waitFor()
  await page.waitForFunction(()=>performance.getEntriesByType('resource').filter(r=>r.name.endsWith('.STL')&&r.decodedBodySize).length===10)
  const frozen=await action('pause')
  await page.selectOption('#viewpoint','3')
  await page.screenshot({path:'.cache/piper-panel.png'})
  const box=await page.locator('#robot canvas').boundingBox()
  const [x,y,z]=frozen.piper.target
  const scale=box.height/(2*Math.tan(24*Math.PI/180)*(2.05+.48-z))
  const px=box.x+box.width/2+(x-frozen.position_m[0]-.14)*scale
  const py=box.y+box.height/2-(y-frozen.position_m[1])*scale
  const response=page.waitForResponse(r=>r.url().endsWith('/api/simulation')&&r.request().method()==='POST')
  await page.mouse.move(px,py)
  await page.mouse.down()
  await page.mouse.move(px,py-24)
  await page.mouse.up()
  const moved=await (await response).json()
  assert.equal(moved.piper.mode,'WHOLE_BODY')
  assert.ok(moved.piper.target[1]>y+.01)
  assert.equal(moved.frame,frozen.frame)
  await action('resume')
  await page.waitForFunction(()=>document.querySelector('#phase').dataset.state==='running')
  await page.getByText('固定底盘',{exact:true}).first().click()
  await page.getByText('应用目标').click()
  await page.locator('.piper [role=status]').getByText('固定底盘').waitFor()
  await page.getByText('结束控制').click()
  await page.getByText('IDLE',{exact:true}).waitFor()
  await action('reset')
  await page.getByText('自动搬放',{exact:true}).click()
  await page.getByText('开始搬放',{exact:true}).click()
  await action('resume')
  await page.locator('.piper [role=status]').getByText('完成').or(page.locator('.piper [role=alert]')).waitFor({timeout:45000})
  assert.equal(await page.locator('.piper [role=alert]').count(),0,await page.locator('.piper').innerText())
  const result=await action('pause')
  assert.equal(result.piper.mode,'IDLE')
  assert.ok(Math.hypot(...result.piper.object.map((v,i)=>v-result.piper.place[i]))<.02)
  await action('stop')
})
