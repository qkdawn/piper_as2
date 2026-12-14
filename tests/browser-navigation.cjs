const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.env.NAV_PORT || 8765,
  viewport: {width:1440, height:930}, timeout: 13000, args: ['--disable-accelerated-2d-canvas'],
  allow: (method, path) => method !== 'POST' || path === '/api/control'
}, async (page, url) => {
  page.on('console', m => { if (m.type() === 'error') console.log(m.text().slice(0, 220)) })
  let last
  page.on('request',req=>{
    if(!req.headers()['x-simulation-watch'])return
    const now=Date.now()
    if(last&&now-last>600)console.log('watch gap ms',now-last)
    last=now
  })
  await page.goto(url+(process.env.NAV_PATH||'/lab'))
  await page.waitForSelector('#space')
  assert.equal(await page.locator('#go,#plan,#replay,#map,#space').count(),5)
  assert.equal(await page.locator('#lease,#owner,#identity,#handoff,#acquire,#release,#other').count(),0)
  assert.equal(await page.getByText('合成地图').count(),0)
  assert.ok(await page.locator('#scrub').isHidden())
  await page.waitForFunction(()=>!document.querySelector('#space').disabled)
  await page.screenshot({path:'.cache/console-ready.png',fullPage:true})
  await page.click('#replay')
  await page.locator('#scrub').waitFor()
  await page.click('#play')
  const seek=page.locator('#seek')
  const navStart=Number(await seek.inputValue())
  if(await page.isVisible('#segment')){
    await page.selectOption('#segment','map')
    await page.locator('#phase[data-phase=mapping]').waitFor()
    await page.click('#play')
    await page.screenshot({path:'.cache/console-slam.png',fullPage:true})
    await page.selectOption('#segment','nav')
    await page.click('#play')
  }
  await seek.evaluate((e,start)=>{e.value=Math.floor(start+(e.max-start)*.52);e.dispatchEvent(new Event('input'))},navStart)
  await page.locator('#phase[data-phase=running]').waitFor()
  await page.waitForFunction(()=>!document.querySelector('#space').disabled)
  await page.screenshot({path:'.cache/console-wide.png',fullPage:true})
  await page.click('#space')
  await page.locator('#view #three').waitFor()
  await page.screenshot({path:'.cache/console-3d.png',fullPage:true})
  await page.click('#flat')
  await page.setViewportSize({width:390,height:844})
  await page.screenshot({path:'.cache/console-mobile.png',fullPage:true})
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  await page.click('#leave')
  await page.setViewportSize({width:1440,height:930})
  await page.click('#layers');await page.check('#showLocal');await page.click('#layers')
  const rect=await page.locator('#map').boundingBox()
  await page.mouse.move(rect.x+rect.width*.5,rect.y+rect.height*.275)
  await page.mouse.down()
  await page.mouse.move(rect.x+rect.width*.5+25,rect.y+rect.height*.275+25)
  await page.mouse.up()
  assert.equal(await page.inputValue('#yaw'),'-45')
  assert.equal(await page.inputValue('#goal'),'custom')
  // A status refresh must not overwrite the operator's uncommitted heading.
  await page.fill('#yaw','-27')
  await page.waitForResponse(r=>r.url().endsWith('/api/state'))
  await page.locator('#showFeedback').evaluate(button=>button.click())
  await page.locator('#feedback').waitFor()
  assert.equal(await page.inputValue('#yaw'),'-27')
  await page.click('#closeFeedback')
  await page.selectOption('#goal','5,0,90')
  assert.equal(await page.inputValue('#yaw'),'90')
  if(process.argv.includes('--run')){
    await page.click('#plan')
    const phase=async (name,timeout=30000)=>{
      try{
        await page.waitForFunction(n=>document.querySelector('#phase').dataset.phase===n,name,{timeout})
        console.log(name)
      }catch(e){
        console.log(await page.locator('#phase').innerText(),await page.locator('#message').innerText())
        throw e
      }
    }
    await phase('preview',150000)
    const state=async()=>await (await page.request.get(url+'/api/state')).json()
    const s=await state()
    assert.ok(s.travel<.001&&s.path.length>60&&s.local&&s.global)
    await page.click('#go');await phase('running')
    await page.waitForFunction(()=>Number(document.querySelector('#travel').textContent)>.32)
    await page.click('#go');await phase('paused')
    await page.click('#go');await phase('running')
    await page.waitForFunction(()=>Number(document.querySelector('#travel').textContent)>2.8||
      document.querySelector('#phase').dataset.phase!=='running',null,{timeout:25000})
    const midway=await state()
    console.log('midway',midway.phase,midway.note,midway.travel,await page.locator('#message').innerText())
    assert.ok(midway.travel>2.7)
    await phase('arrived',45000)
    // Full-page capture can block software WebGL longer than the motion watchdog.
    await page.screenshot({path:'.cache/console-live.png',fullPage:true})
    const f=await state()
    console.log('arrival',f.truth,f.travel,f.contacts,f.amcl,f.replans)
    assert.ok(f.contacts===0&&Math.hypot(f.truth[0]-5,f.truth[1])<.3&&f.travel>5.2)
    await page.click('#power')
    await phase('offline',25000)
  }
  console.log('PASS navigation console')
})
