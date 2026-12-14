// Run against a separately started loopback dashboard with --offline.
const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.argv[2] || 8875,
  allow: (method, path) => !path.startsWith('/live/') && (method !== 'POST' || path === '/api/simulation')
}, async (p, base) => {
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
  console.log('PASS: offline navigation, WebGL, step, slow, pause, reset, resume, stop, 1360/390px')
})
