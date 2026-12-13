// Run via script/test-lab.py with a fresh temporary scene store.
const {chromium}=require('../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const base='http://127.0.0.1:'+Number(process.argv[2])
async function test(){
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true
  })
  const errors=[]
  async function page(width){
    const p=await browser.newPage({viewport:{width,height:900}})
    p.setDefaultTimeout(8000)
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',route=>{
      const r=route.request(),u=new URL(r.url())
      if(u.origin!==base||(r.method()==='POST'&&u.pathname!=='/api/lab')){
        errors.push(u.pathname);return route.abort()
      }
      return route.continue()
    })
    await p.goto(base+'/kinematic-test')
    await p.waitForFunction(()=>document.querySelector('#identity').innerText.includes('观察中'))
    return p
  }
  try{
    const a=await page(1390),b=await page(390)
    const state=async()=>await (await a.request.get(base+'/api/lab')).json()
    const shows=(p,id,regex)=>p.locator('#'+id).filter({hasText:regex}).waitFor()
    const start=await state()
    assert.equal(start.versions.length,1)
    await a.click('#acquire')
    await shows(a,'identity','控制中')
    await shows(b,'operator','操作员')
    if(process.argv.includes('--nav2')){
      await a.locator('#rosMap').waitFor()
      const rect=await a.locator('#rosMap').boundingBox()
      await a.click('#rosMap',{position:{x:rect.width*.35,y:rect.height*.63}})
      await a.fill('#rosYaw','60')
      await a.click('#rosPlan')
      await shows(a,'rosStatus','正在本机')
      await a.waitForFunction(()=>document.querySelector('#rosStatus').textContent.startsWith('上次成功'),
                              null,{timeout:290000})
      const nav=await (await a.request.get(base+'/api/lab/nav2')).json()
      assert.ok(Math.abs(nav.preview.goal[2]-Math.PI/3)<1e-6)
      assert.deepEqual((await state()).pose,start.pose)
      await a.locator('#rosPanel').screenshot({path:'.cache/lab-nav2.png'})
      console.log('NavFn target, points',nav.preview.goal,nav.preview.points_m.length)
    }
    assert.ok(await b.isDisabled('#preview'))
    await a.click('#preview')
    await shows(b,'distance','离线 A*')
    assert.deepEqual((await state()).pose,start.pose)
    for(const [p,name] of [[a,'wide'],[b,'narrow']]){
      await p.screenshot({path:'.cache/lab-'+name+'.png',fullPage:true})
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    await a.click('#start')
    await shows(b,'reason','运动学模拟')
    await a.waitForFunction(s=>s!==document.querySelector('#position').innerText,await b.innerText('#position'))
    await a.click('#takeover')
    await shows(b,'reason','人工接管')
    await a.click('#handoff')
    await shows(b,'identity','控制中')
    await b.click('#resume')
    await shows(a,'reason','运动学模拟')
    assert.equal((await state()).plans,2)
    await b.click('#cancel')
    await shows(a,'reason','已取消')
    await b.click('#map',{position:{x:25,y:30}})
    await b.fill('#name','标定点')
    await b.fill('#yaw','45')
    await b.click('#save')
    await a.waitForFunction(()=>document.querySelector('#target').textContent.includes('标定点'))
    await b.selectOption('#tool','slow')
    await b.click('#map',{position:{x:29,y:32}})
    await b.click('#map',{position:{x:54,y:54}})
    await b.click('#save')
    await a.waitForFunction(()=>document.querySelector('#version').options.length===3)
    await b.selectOption('#version',start.map.id)
    await b.click('#loadMap')
    await a.waitForFunction(()=>!document.querySelector('#target').textContent.includes('标定点'))
    await b.click('#record')
    await shows(b,'count','录制中')
    await b.click('#sample')
    await shows(a,'tracking','右接合')
    await a.waitForFunction(()=>document.querySelector('#jaw').value<.8)
    await b.screenshot({path:'.cache/lab-quest.png',fullPage:true})
    await b.selectOption('#fault','both')
    await shows(a,'operator','空闲')
    await a.click('#review')
    await shows(a,'reviewInfo','只读回放')
    await a.click('#replay')
    await shows(a,'reviewInfo','quest')
    assert.equal((await state()).owner,null)
    await a.click('#acquire')
    await a.click('#release')
    await shows(a,'operator','空闲')
    // Drop only this tab's requests, leaving the observer and OS network untouched.
    await a.click('#acquire')
    await shows(a,'identity','控制中')
    const endpoint=base+'/api/lab'
    await a.route(endpoint,route=>route.abort())
    try{
      await shows(a,'identity','状态过期')
      await shows(b,'operator','空闲')
      assert.equal((await state()).owner,null)
    }finally{
      await a.unroute(endpoint)
    }
    await shows(a,'identity','观察中')
    assert.ok(await a.isDisabled('#preview'))
    assert.equal((await state()).owner,null)
    assert.deepEqual(errors,[])
    console.log('PASS: two clients, preview, motion, takeover, handoff, replan, maps, disconnect and reconnect')
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
