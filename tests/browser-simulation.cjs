// Run against a separately started loopback dashboard with --offline.
const {chromium}=require('../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const base='http://127.0.0.1:'+Number(process.argv[2]||8875)
async function test(){
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']
  })
  try{
    const p=await browser.newPage({viewport:{width:1360,height:840}})
    p.setDefaultTimeout(15000)
    const errors=[],unexpected=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',route=>{
      const r=route.request(),u=new URL(r.url())
      if(u.origin!==base||u.pathname.startsWith('/live/')||
        (r.method()==='POST'&&u.pathname!=='/api/simulation')){
        unexpected.push(u.pathname)
        return route.abort()
      }
      return route.continue()
    })
    await p.goto(base+'/simulation')
    await p.locator('a[href="/simulation?mode=mujoco"]').click()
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
      assert.deepEqual(errors,[])
      assert.deepEqual(unexpected,[])
      return
    }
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
    assert.deepEqual(errors,[])
    assert.deepEqual(unexpected,[])
    console.log('PASS: offline navigation, WebGL, step, slow, pause, reset, resume, stop, 1360/390px')
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
