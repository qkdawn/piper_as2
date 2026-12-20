const assert = require('node:assert/strict')
const offlineBrowser = require('../fixtures/offline-browser.cjs')

offlineBrowser({port:process.argv[2] || 8780, allow:method=>method==='GET'}, async (p,base)=>{
  await p.route('**/live/status',r=>r.fulfill({json:{connected:false}}))
  await p.goto(base+'/real')
  const camera=p.locator('#drive-stage #live-camera')
  const model=p.locator('#drive-model')
  const divider=p.getByRole('separator',{name:'前置相机高度'})
  await divider.waitFor()
  for(const width of [1360,390]){
    await p.setViewportSize({width,height:840})
    const top=await camera.boundingBox(), bottom=await model.boundingBox()
    assert.ok(top.height>0 && Math.abs(top.height-bottom.height)<=1 && top.y+top.height<bottom.y)
    await divider.press('ArrowDown')
    assert.ok((await camera.boundingBox()).height>top.height)
    await divider.dblclick()
    assert.equal(await divider.getAttribute('aria-valuenow'),'50')
  }
  await p.setViewportSize({width:1360,height:840})
  for(const view of ['model','video']){
    await p.getByTitle(view==='model'?'放大三维姿态':'放大前置相机').click()
    assert.equal(await camera.isVisible(),view!=='model')
    assert.equal(await model.isVisible(),view!=='video')
    await p.getByTitle('恢复上下布局').click()
    assert.ok(await divider.isVisible())
  }
})
