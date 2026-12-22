// All device traffic is intercepted. No SSH or real recording operations.
const assert = require('node:assert/strict')
const run = require('../fixtures/offline-browser.cjs')
run({port:process.argv[2],allow:(method,path)=>method==='GET' || path==='/api/storage/scan/local'},async(page,base)=>{
  const key='record-123456abcdef',version='1'.repeat(64)
  const actions=[]
  let removed=false
  await page.route('**/api/storage/**',route=>{
    const path=new URL(route.request().url()).pathname
    if(path==='/api/storage/scan/local')return route.fulfill({json:{free:500,total:1000,rows:[],details:{},groups:{}}})
    if(path==='/api/storage/scan/orin')return route.fulfill({json:{
      channel:'rtc',total:10000000,free:8000000,groups:{},rows:removed?[]:[[1000,key,'PARTIAL']],
      details:{[key]:{version}}
    }})
    actions.push([path,route.request().postDataJSON()])
    if(path==='/api/storage/delete-selected')removed=true
    return route.fulfill({json:{removed:key}})
  })
  await page.goto(base+'/storage')
  await page.waitForURL(base+'/sensors/?replay=latest#onboard')
  const onboard=page.getByRole('button',{name:'机载电脑',exact:true})
  const local=page.getByRole('button',{name:'本机存储',exact:true})
  await page.getByRole('button',{name:key,exact:true}).waitFor()
  await page.locator('#device-link').waitFor()
  await page.getByText('WebRTC',{exact:true}).waitFor()
  await local.click()
  await page.locator('#resourceTypes').waitFor()
  await page.locator('#resourceSearch').fill('test-query')
  await onboard.click()
  await page.getByLabel('选择 '+key,{exact:true}).check()
  await page.getByRole('button',{name:'下载到本机',exact:true}).click()
  await page.getByText(/还差 500 B/).waitFor()
  assert.deepEqual(actions,[])
  const del=page.getByRole('button',{name:'删除机载数据',exact:true})
  await del.click()
  const confirm=page.getByRole('dialog',{name:'确认删除机载录包'})
  assert.match(await confirm.innerText(),/未找到副本/)
  await confirm.getByRole('button',{name:'取消'}).click()
  assert.deepEqual(actions,[])
  await del.click()
  await confirm.getByRole('button',{name:'永久删除机载原件'}).click()
  await page.getByText('没有符合条件的录包',{exact:true}).waitFor()
  assert.deepEqual(actions,[['/api/storage/delete-selected',{key,channel:'rtc',version,confirm:'permanently-delete-onboard'}]])
  await local.click()
  assert.equal(await page.locator('#resourceSearch').inputValue(),'test-query')
  await page.locator('#trash').click()
  await page.waitForURL('**#trash')
  console.log('Data management: redirect, source switch, selection, cancel, mocked deletion, filter retention and trash passed')
})
