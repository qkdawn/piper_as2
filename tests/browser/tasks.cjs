const scenario=require('./scenario.cjs')
const assert=require('node:assert/strict')

scenario({port:process.argv[2]||18876},async(page,base,capture)=>{
  let task={phase:'idle'}
  await page.route(base+'/task-status',route=>{
    if(route.request().method()!=='GET')return route.fallback()
    return route.fulfill({json:task})
  })
  for(const width of [1360,390]){
    await page.setViewportSize({width,height:840})
    await page.goto(base+'/')
    await page.waitForSelector('#captureDesk[data-view="cloud"]')
    await page.click('#captureDesk button[data-view="robot"]')
    await page.waitForSelector('#captureDesk[data-view="robot"]')
    await page.goto(base+'/?replay=latest#map/live')
    await page.waitForSelector('#mapRecordHint')
    await page.click('[data-mode="onboard"]')
    await page.waitForSelector('#mapSeconds')
    await page.waitForSelector('#mapStart:enabled')
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
    await capture('task-'+width)
    task={phase:'running',mode:'live',recording:true,frames:8}
    await page.waitForSelector('.task-indicator:visible')
    await page.click('.task-indicator')
    await page.waitForSelector('#mapRecordHint')
    task={phase:'idle'}
  }
  console.log('Task navigation OK')
}).catch(e=>{console.error(e);process.exitCode=1})
