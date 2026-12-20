const assert = require('node:assert/strict')
const offlineBrowser = require('../fixtures/offline-browser.cjs')

offlineBrowser({port:process.argv[2],allow:method=>method==='GET'},async (p,base)=>{
  const url=base+'/sensors/?replay=latest'
  const original={id:'office',name:'办公室',mode:'import',origin:'real',surveyAvailable:true}
  const maps=[original],actions=[]
  let job={phase:'idle'}
  await p.route('**/maps/list',r=>r.fulfill({json:maps}))
  await p.route('**/maps/grid?*',r=>r.fulfill({json:{
    version:'test',origin:[0,0],resolution:.1,width:40,height:40,
    pixels:Array(1600).fill(254),cells:{free:1600,occupied:0},
  }}))
  await p.route('**/maps/status',r=>r.fulfill({json:job}))
  await p.route('**/maps/action',r=>{
    const body=r.request().postDataJSON()
    actions.push(body)
    if(body.op==='survey')job={id:'candidate',phase:'running',mode:'survey',parent:body.id,kind:body.kind}
    if(body.op==='save')maps.push(job={...job,phase:'saved',revision:2,name:body.name})
    if(body.op==='stop')job={...job,phase:'error',message:'已放弃'}
    return r.fulfill({json:job})
  })
  await p.goto(url+'&env=sim#map/office')
  await p.locator('#mapCaption').waitFor()
  assert.equal(await p.locator('#surveyForm').count(),0)
  await p.goto(url+'#map/office')
  await p.selectOption('#surveyKind','patch')
  await p.fill('#surveyRadius','2.5')
  await p.fill('#surveySeconds','5')
  await p.click('#surveyForm button')
  await p.locator('#mapEnd').waitFor()
  assert.deepEqual(actions[0],{op:'survey',id:'office',kind:'patch',radius:2.5,seconds:5})
  job={...job,phase:'ready',frames:10,points:333,score:.783,alternative:.661,observedCells:123}
  await p.reload()
  await p.getByText('保存前请核对雷达位置和墙体是否与底图对齐。').waitFor()
  for(const value of ['0.783','0.661','123 格'])await p.locator('#mapStats b').filter({hasText:value}).waitFor()
  await p.fill('#mapName','会议室补扫')
  await p.click('#mapSave')
  await p.waitForURL(url+'#map/candidate')
  assert.equal(actions[1].parent,'office')
  assert.equal(actions[1].id,'candidate')
  await p.selectOption('#mapChoice','office')
  await p.selectOption('#surveyKind','extend')
  await p.selectOption('#surveyStart','manual')
  for(const [i,v] of ['1','-2','90'].entries())await p.fill('#surveyPose'+i,v)
  await p.click('#surveyForm button')
  await p.click('#mapEnd')
  await p.getByText('已放弃',{exact:true}).waitFor()
  assert.deepEqual(actions[2].initialPose,[1,-2,Math.PI/2])
  assert.equal(actions[2].kind,'extend')
  assert.equal(actions[2].radius,undefined)
  assert.equal(actions[3].op,'stop')
})
