const assert = require('node:assert/strict')
const run = require('./offline-browser.cjs')

run({port:process.argv[2], allow:method => method === 'GET'}, async (page, base) => {
  // No traffic to a device or a control endpoint. Exercise the production router,
  // transport, camera and keyboard with a deterministic local peer.
  await page.addInitScript(() => {
    const trace = window.trace = {opened:0, closed:0, videos:[], actions:[], armed:false}
    window.RTCPeerConnection = class {
      iceGatheringState = 'complete'
      createDataChannel() {
        return {
          readyState:'open', bufferedAmount:0,
          send(text) {
            const frame = JSON.parse(text)
            if (frame.type === 'vid') trace.videos.push(frame.data)
            if (frame.type === 'heartbeat') this.onmessage({data:text})
          },
        }
      }
      addTransceiver() {}
      createOffer() { return {sdp:'offline'} }
      setLocalDescription(offer) { this.localDescription = offer }
      getStats() { return new Map() }
      close() { trace.closed++ }
    }
    window.WebSocket = class {
      constructor() { queueMicrotask(() => this.onopen()) }
      send(body) {
        if (JSON.parse(body).sdp !== 'offline') return
        trace.opened++
        this.onmessage({data:JSON.stringify({connected:true, ip:'192.0.2.1'})})
      }
      close() {}
    }
    const get = window.fetch
    window.fetch = (url, options) => {
      if (['./state','./start','./stop','./rtc'].includes(url)) {
        if (url === './start') trace.preview = JSON.parse(options.body).source
        if (url === './stop') trace.preview = ''
        return Promise.resolve(Response.json({status:trace.preview?'waiting':'offline',
          source:trace.preview||'', sources:['rtc','wifi'],rows:[],settings:{}}))
      }
      if (options?.method !== 'POST') return get(url, options)
      if (url === './slam') {
        const {action} = JSON.parse(options.body)
        if (action === 'start') trace.recording = true
        if (action === 'stop') trace.recording = false
        return Promise.resolve(Response.json(trace.recording ?
          {phase:'recording',preview:'A'.repeat(trace.armed ? 32 : 16)} : {phase:'idle'}))
      }
      const lease = options.headers['X-AS2-Lease']
      const payload = JSON.parse(options.body || '{}')
      if (url !== '/live/status') trace.actions.push([url,payload.phase,lease])
      if (url === '/live/enable') trace.armed = true
      if (url === '/live/disable') trace.armed = false
      return Promise.resolve(Response.json({
        connected:trace.opened > trace.closed && url !== '/disconnect',
        ip:'192.0.2.1', lease:'offline-lease', armed:trace.armed && lease === 'offline-lease',
        can_enable:true, allowed:['forward'], state:{fsm_id:3}, acknowledged:true,
      }))
    }
  })
  await page.goto(base + '/')
  await page.click('#device-link')
  await page.click('#link-modes [title="AP"]')
  await page.waitForSelector('#ap-target')
  assert.ok(await page.locator('#link-modes').evaluate(el=>el.clientWidth>el.closest('dialog').clientWidth*.8))
  await page.click('#link-modes [title="STA-T"]')
  await page.waitForSelector('#cloud-email')
  await page.click('#link-modes [title="STA-L"]')
  await page.fill('#target','192.0.2.1')
  await page.fill('#key','a'.repeat(32))
  await page.click('#connect')
  await page.waitForSelector('#device-link.online')
  assert.equal(await page.inputValue('#key'),'')
  await page.click('.rail [href="/real"]')
  await page.waitForSelector('#consent:enabled')
  assert.equal(await page.locator('#device-link').count(),1)
  await page.check('#consent')
  await page.click('#enable')
  await page.waitForSelector('#live[data-armed=true]')
  assert.ok(await page.isDisabled('#device-link'))
  await page.keyboard.down('w')
  await page.waitForFunction(() => trace.actions.some(([,phase]) => phase === 'start'))
  for (let i=0; i<4; i++) {
    await page.click('.rail nav [href="/"]')
    await page.waitForSelector('.overview-grid')
    await page.keyboard.up('w')
    await page.keyboard.press('w')
    assert.deepEqual(await page.locator('.rail nav a').allTextContents(), ['工作台','真机控制','感知采集','地图导航','仿真实验','数据中心'])
    await page.click('.rail [href="/real"]')
    await page.waitForSelector('#consent:enabled')
    assert.equal(await page.isChecked('#consent'), false)
    await page.keyboard.press('w')
  }
  const log = await page.evaluate(() => trace)
  assert.equal(log.opened, 1)
  assert.equal(log.closed, 0)
  assert.equal(log.armed, false)
  assert.deepEqual(log.actions.filter(([,phase]) => phase !== 'renew').map(([url,phase,lease]) =>
    [url, phase, lease]), [
    ['/live/enable',undefined,''],
    ['/live/api/jog/forward','start','offline-lease'],
    ['/live/api/jog/forward','stop','offline-lease'],
    ['/live/disable',undefined,'offline-lease'],
  ])
  assert.deepEqual(log.videos, ['on','off','on','off','on','off','on','off','on'])
  await page.click('#device-link')
  await page.getByText('192.0.2.1',{exact:true}).waitFor()
  await page.click('#disconnect')
  await page.waitForSelector('#device-link:not(.online):enabled')
  await page.click('.rail [data-page=collect]')
  await page.click('#device-link')
  assert.equal(await page.inputValue('#target'),'192.0.2.1')
  await page.click('#connect')
  await page.waitForSelector('#device-link.online')
  await page.click('.rail [href="/real"]')
  await page.waitForSelector('#consent:enabled')
  assert.deepEqual(await page.evaluate(() => [trace.opened, trace.closed, trace.armed]), [2,1,false])
  await page.click('.rail [data-page=collect]')
  await page.click('#previewMode')
  await page.click('#preview-toggle')
  await page.waitForFunction(() => trace.preview === 'rtc')
  await page.getByRole('button',{name:'停止预览'}).click()
  await page.waitForFunction(() => trace.preview === '')
  assert.deepEqual(await page.evaluate(() => [trace.opened, trace.closed]), [2,1])
  await page.click('#taskMode')
  await page.click('#taskStart:enabled')
  await page.waitForSelector('.taskCloud canvas')
  await page.check('.captureMotion input:enabled')
  await page.click('.motionAccess')
  await page.waitForSelector('.motionKeys [data-command=forward]:enabled')
  await page.keyboard.press('1')
  await page.keyboard.down('w')
  await page.waitForFunction(() => trace.actions.filter(([,phase]) => phase === 'start').length === 2)
  await page.getByText('回传中 · 2 点').waitFor()
  assert.equal(await page.isDisabled('#device-link'), true)
  await page.keyboard.up('w')
  await page.waitForFunction(() => trace.actions.filter(([,phase]) => phase === 'stop').length === 2)
  await page.click('#taskStop')
  await page.waitForSelector('#taskStart:enabled')
  await page.click('.rail [href="/real"]')
  await page.waitForFunction(() => !trace.armed)
  await page.click('#device-link')
  await page.getByText('192.0.2.1',{exact:true}).waitFor()
  await page.click('#disconnect')
  await page.waitForSelector('#device-link:not(.online):enabled')
  assert.equal(await page.evaluate(() => trace.closed), 2)
  console.log('Drive: router lease release, single video subscription and offline reconnection passed')
})
