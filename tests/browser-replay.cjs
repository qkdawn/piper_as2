// Uses only loopback and existing local test bags. Does not start a DDS participant.
const {chromium}=require('../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const base='http://127.0.0.1:'+Number(process.argv[2]||8780)
async function test(){
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']
  })
  try{
    const p=await browser.newPage({viewport:{width:1360,height:840}})
    p.setDefaultTimeout(15000)
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',route=>{
      const r=route.request()
      if(new URL(r.url()).origin!==base||r.method()!=='GET'){
        errors.push(r.method()+' '+r.url())
        return route.abort()
      }
      return route.continue()
    })
    await p.goto(base+'/?replay=latest#library')
    await p.locator('.resource.bag canvas').first().waitFor()
    const bags=p.locator('.resource.bag')
    const count=await bags.count()
    const dataset=await bags.nth(1).locator('.resourceMain').getAttribute('title')
    await p.click('#resourceLayout [data-layout=list]')
    assert.equal(await p.getAttribute('#resourceList','data-layout'),'list')
    await p.fill('#resourceSearch',dataset)
    assert.equal(await bags.count(),1)
    assert.equal(await bags.locator('.resourceActions a').last().getAttribute('href'),'#map/offline/'+dataset)
    await p.fill('#resourceSearch','')
    await p.click('#resourceTypes [data-type=map]')
    assert.equal(await bags.count(),0)
    await p.click('#resourceTypes [data-type=all]')
    assert.equal(await bags.count(),count)
    await p.click('#showRecording')
    await p.locator('#jump').waitFor()
    for(const [i,width] of [1360,390].entries()){
      await p.setViewportSize({width,height:840})
      if(i){
        const value=await p.locator('#bag option').nth(i).getAttribute('value')
        await Promise.all([p.waitForURL(base+'/?replay='+value),p.selectOption('#bag',value)])
      }
      await p.locator('#jump').click()
      assert.equal(await p.innerText('#play'),'播放')
      assert.match(await p.innerText('#continuity'),/不连续/)
      assert.match(await p.innerText('#scanTime'),/1400\./)
      await p.waitForFunction(()=>document.getElementById('scanTime').textContent.startsWith(
        '点云 #'+document.getElementById('cloud').dataset.frame+'　') &&
        document.getElementById('cloudInfo').textContent.includes('pts'))
      await p.evaluate(()=>window.scrollTo(0,0))
      await p.screenshot({path:'.cache/replay-'+width+'.png'})
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      console.log(width,await p.innerText('#coverage'),await p.innerText('#scanTime'))
      const frame=await p.innerText('#scanTime')
      await p.click('#nextScan')
      assert.notEqual(await p.innerText('#scanTime'),frame)
      await p.click('#previousScan')
      assert.equal(await p.innerText('#scanTime'),frame)
      await p.click('#inspectPlayback')
      await p.locator('#replayDiagnostics #search').waitFor()
      await p.keyboard.press('Escape')
      await p.click('#showLibrary')
      await p.locator('.resource.bag').first().waitFor()
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await p.click('#showRecording')
      assert.equal(await p.innerText('#scanTime'),frame)
    }
    await p.goto(base+'/?replay=latest#map/offline')
    await p.waitForFunction(()=>document.querySelector('#mapBag')?.options.length>=2)
    await p.locator('#mapStart').waitFor()
    if(await p.locator('#mapChoice option[value="walk"]').count()){
      await p.goto(base+'/?replay=latest#map/walk')
      await p.click('#mapPlan')
      await p.locator('#mapDesk.planning').waitFor()
      await p.click('#backMap')
      await p.locator('#mapPlan').waitFor()
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
