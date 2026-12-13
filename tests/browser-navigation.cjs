const {chromium}=require('../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const url='http://127.0.0.1:'+Number(process.env.NAV_PORT||8766)
async function test(){
 const browser=await chromium.launch({headless:true,
   executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
   args:['--enable-unsafe-swiftshader','--use-angle=swiftshader','--disk-cache-size=10485760']})
 try{
   const page=await browser.newPage({viewport:{width:1440,height:930}})
   const errors=[]
   page.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
   page.on('console',m=>{if(m.type()==='error')console.log(m.text().slice(0,220))})
   await page.route('**/*',r=>{
      const u=new URL(r.request().url())
      if(u.origin!==url||r.request().method()==='POST'&&u.pathname!=='/api/control'){
        errors.push(u.href);return r.abort()
      }
      return r.continue()
   })
   page.setDefaultTimeout(13000)
   await page.goto(url+(process.env.NAV_PATH||'/'))
   assert.equal(await page.locator('#lease,#owner,#identity,#handoff,#acquire,#other').count(),0)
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
   await page.selectOption('#goal','5,0,90')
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
     await page.screenshot({path:'.cache/console-live.png',fullPage:true})
     await phase('arrived',45000)
     const f=await state()
     console.log('arrival',f.truth,f.travel,f.contacts,f.amcl,f.replans)
     assert.ok(f.contacts===0&&Math.hypot(f.truth[0]-5,f.truth[1])<.3&&f.travel>5.2)
     await page.click('#power')
     await phase('offline',25000)
   }
   assert.deepEqual(errors,[])
   console.log('PASS navigation console')
 }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
