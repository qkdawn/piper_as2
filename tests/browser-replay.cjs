// Uses only loopback and existing local test bags. Does not start a DDS participant.
const assert = require('node:assert/strict')
const offlineBrowser = require('./offline-browser.cjs')

offlineBrowser({
  port: process.argv[2] || 8780,
  allow: method => method === 'GET'
}, async (p, base) => {
  const state = {status:'connecting', source:'bridge', sources:['bridge'], rows:[], settings:{}}
  const endpoint = base + '/state'
  await p.route(endpoint, route => route.fulfill({json:state}))
  await p.goto(base + '/')
  await p.click('#openSettings')
  await p.locator('#link').filter({hasText:'连接中'}).waitFor()
  assert.doesNotMatch(await p.textContent('#runtime'), /已连接/)
  Object.assign(state, {status:'waiting', checks:{'雷达点云':'等待首帧','雷达 IMU':''}})
  await p.locator('#checks').filter({hasText:'等待首帧'}).waitFor()
  assert.match(await p.innerText('#checks'), /雷达 IMU\s+正常/)
  assert.equal(await p.innerText('#link'), '等待数据')
  Object.assign(state, {wireless_bridge:true, checks:{'无线 DDS 发现':'等待设备回应'}})
  await p.locator('#checks').filter({hasText:'等待设备回应'}).waitFor()
  assert.equal(await p.innerText('#source option:checked'), 'Zenoh Bridge（无线）')
  assert.match(await p.textContent('#note'), /等待设备回应/)
  Object.assign(state, {source:'',status:'offline',error:'请打开连接详情检查无线 DDS 路由',
                        checks:{'无线 DDS 路由':'缺少临时路由'}})
  await p.locator('#checks').filter({hasText:'缺少临时路由'}).waitFor()
  assert.equal(await p.innerText('#connect'), '连接')
  state.task={phase:'idle',free:10*2**30}
  await p.locator('#taskDesk').waitFor()
  assert.equal(await p.isEnabled('#taskStart'),true)
  state.task={phase:'recording',frames:6,imu:400,seconds:2,limit:10}
  await p.locator('#taskStop').waitFor()
  assert.equal(await p.innerText('#taskFrames'),'6')
  state.task={phase:'syncing',size:100,received:50}
  await p.locator('#taskProgress').waitFor()
  assert.equal(await p.locator('#taskProgress').evaluate(node=>node.value),.5)
  await p.unroute(endpoint)
  const recording = () => p.waitForResponse(r => new URL(r.url()).pathname === '/replay')
  let response = recording()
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
      response = recording()
      await Promise.all([p.waitForURL(base+'/?replay='+value),p.selectOption('#bag',value)])
    }
    await p.locator('#jump').click()
    assert.equal(await p.innerText('#play'),'播放')
    assert.match(await p.innerText('#continuity'),/不连续/)
    const {quality} = await (await response).json()
    const gap = quality.issues.find(i => i.stream === 'cloud' && i.reasons.includes('device_gap'))
    assert.ok(gap, 'Expected a recording with a point cloud timestamp gap')
    const delta = quality.cloud.frames[gap.index - 1].device_delta_ms
    const expected = '点云 #' + gap.index + '　设备间隔 ' + delta.toFixed(2) + ' ms'
    assert.ok((await p.innerText('#scanTime')).startsWith(expected), expected)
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
})
