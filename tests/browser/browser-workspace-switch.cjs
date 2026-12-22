// Same-origin workspace transitions, without connecting to a device.
const assert = require('node:assert/strict')
const run = require('../fixtures/offline-browser.cjs')

run({port:process.argv[2], allow:method=>method==='GET'}, async (page,base)=>{
  let documents=0
  page.on('request', r=>{if(r.resourceType()==='document')documents++})
  await page.goto(base+'/sensors/?replay=latest#map/offline')
  const rail=page.locator('.rail')
  const toggle=page.locator('#ws-toggle')
  const width=async()=> (await rail.boundingBox()).width
  await page.locator('#libraryPanel').waitFor()
  assert.equal(new URL(page.url()).hash,'#library')
  for(const expanded of [true,false]){
    if(!expanded)await toggle.click()
    const before=await width()
    await rail.locator('[data-page=map]').click()
    await page.locator('.live-navigation').waitFor()
    assert.equal(await width(),before)
    assert.equal(await toggle.getAttribute('aria-expanded'),String(expanded))
    await page.goBack()
    await page.locator('#libraryPanel').waitFor()
    assert.equal(await width(),before)
  }
  await page.setViewportSize({width:800,height:760})
  await rail.waitFor({state:'hidden'})
  await toggle.click()
  await rail.locator('[data-page=map]').click()
  await page.locator('.live-navigation').waitFor()
  await rail.waitFor({state:'hidden'})
  assert.equal(documents,1)
})
