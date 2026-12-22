const assert = require('node:assert/strict')
const run = require('../fixtures/offline-browser.cjs')

run({port:process.argv[2], allow:method => method === 'GET'}, async (page, base) => {
  // No traffic to a device or a control endpoint. Exercise the production router,
  // transport, camera and keyboard with a deterministic local peer.
  await page.addInitScript(() => {
    const trace = window.trace = {opened:0, closed:0, videos:[], actions:[], moves:[], activities:[], armed:false}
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
      static OPEN = 1
      constructor(url) {
        this.path = new URL(url).pathname
        this.readyState = 0
        queueMicrotask(() => {
          if (this.readyState !== 0) return
          this.readyState = 1
          this.onopen?.()
        })
      }
      send(body) {
        if (this.path === '/api/capture/cloud') {
          if (body !== 'next') throw Error('Unexpected cloud request')
          return
        }
        if (JSON.parse(body).sdp !== 'offline') return
        trace.opened++
        this.onmessage({data:JSON.stringify({connected:true, ip:'192.0.2.1'})})
      }
      close() { this.readyState = 3 }
    }
    trace.epoch = 0
    const get = window.fetch
    window.fetch = (url, options) => {
      if (['./state','./start','./stop','./rtc'].includes(url)) trace.previewRequested = true
      if (options?.method !== 'POST') return get(url, options)
      if (url === '/sensors/activities') {
        trace.activities.push(JSON.parse(options.body).item)
        return Promise.resolve(Response.json({}))
      }
      if (url === './slam') {
        const {action,build} = JSON.parse(options.body)
        if (action === 'start') {
          trace.recording = true
          trace.build = build
        }
        if (action === 'stop') trace.recording = false
        return Promise.resolve(Response.json(trace.recording ?
          {phase:'recording',captureOptions:true,build:trace.build,preview:'A'.repeat(trace.armed ? 32 : 16)} : {phase:'idle',captureOptions:true}))
      }
      const lease = options.headers['X-AS2-Lease']
      const payload = JSON.parse(options.body || '{}')
      if (url !== '/live/status') trace.actions.push([url,payload.phase,lease])
      if (url.startsWith('/live/api/command/') && trace.reply) {
        const reply=Response.json(trace.reply,{status:trace.reply.error?502:200})
        if (trace.holdMode) return new Promise(resolve=>{trace.releaseMode=()=>resolve(reply)})
        return Promise.resolve(reply)
      }
      if (payload.phase==='start'||payload.phase==='tap') trace.moves.push(payload.speeds)
      if (url === '/live/enable') {trace.armed = true; trace.epoch = 0}
      if ((url === '/live/pause' || options.headers['X-AS2-Reset-Input']) &&
          options.headers['X-AS2-Input-Epoch'] === String(trace.epoch)) trace.epoch++
      if (url === '/live/disable') trace.armed = false
      return Promise.resolve(Response.json({
        connected:trace.opened > trace.closed && url !== '/disconnect',
        ip:'192.0.2.1', input_epoch:trace.epoch, lease:'offline-lease', armed:trace.armed && lease === 'offline-lease',
        can_enable:true, allowed:['forward','gait-walk','gait-run','gait-climb','speed-low','speed-high'],
        state:{fsm_id:trace.fsm??3,process_state:0,speed_level:trace.speedLevel}, acknowledged:true,
      }))
    }
  })
  await page.goto(base + '/')
  await page.waitForURL(base+'/real')
  assert.equal(await page.getAttribute('.envSwitch [aria-pressed=true]','data-env'),'real')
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
  assert.deepEqual(await page.evaluate(() => trace.activities), [])
  assert.ok(await page.isDisabled('#device-link'))
  assert.ok(await page.isDisabled('.envSwitch [data-env=sim]'))
  const pad=()=>page.locator('.motionPad [data-command]').evaluateAll(rows=>rows.map(b=>b.dataset.command))
  const commands=await pad()
  assert.deepEqual(commands,['left','forward','right','turn-left','back','turn-right','stop'])
  await page.keyboard.down('w')
  await page.waitForFunction(() => trace.actions.some(([,phase]) => phase === 'start'))
  for (let i=0; i<4; i++) {
    await page.click('.rail .platform-logo')
    await page.waitForSelector('.overview-grid')
    await page.keyboard.up('w')
    await page.keyboard.press('w')
    assert.deepEqual(await page.locator('.rail nav a').allTextContents(), ['运动控制','采集建图','自主导航','数据管理','机载管理'])
    await page.click('.rail [href="/real"]')
    await page.waitForSelector('#consent:enabled')
    assert.equal(await page.isChecked('#consent'), false)
    await page.keyboard.press('w')
  }
  const log = await page.evaluate(() => trace)
  assert.equal(log.opened, 1)
  assert.equal(log.closed, 0)
  assert.equal(log.armed, false)
  assert.equal(log.activities.length, 1)
  assert.equal(log.activities[0].mode, 'manual')
  assert.equal(log.activities[0].origin, 'real')
  assert.equal(log.activities[0].speedMax, undefined)
  assert.ok(!JSON.stringify(log.activities).includes('offline-lease'))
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
  // The outgoing operation page has its own dialog until the capture route mounts.
  await page.waitForSelector('#taskDesk')
  await page.click('#device-link')
  assert.equal(await page.inputValue('#target'),'192.0.2.1')
  await page.click('#connect')
  await page.waitForSelector('#device-link.online')
  await page.click('.rail [href="/real"]')
  await page.waitForSelector('#consent:enabled')
  assert.deepEqual(await page.evaluate(() => [trace.opened, trace.closed, trace.armed]), [2,1,false])
  await page.setViewportSize({width:1360,height:768})
  const setting = command => page.locator('[data-mode-command="'+command+'"]')
  assert.equal(await setting('gait-run').isDisabled(),true)
  await page.check('#consent')
  await page.click('#enable')
  await page.locator('[data-mode-command=gait-run]:enabled').waitFor()
  assert.equal(await setting('gait-walk').getAttribute('aria-pressed'),'true')
  assert.ok(await page.locator('#brake').evaluate(e=>e.getBoundingClientRect().bottom<innerHeight))
  await page.evaluate(()=>{trace.reply={error:'设备拒绝切换步态',acknowledged:false}})
  await setting('gait-run').click()
  await page.locator('.motionReceipt').filter({hasText:'切换失败'}).waitFor()
  assert.match(await page.innerText('.motionReceipt'),/设备拒绝/)
  assert.equal(await setting('gait-walk').getAttribute('aria-pressed'),'true')
  await page.evaluate(()=>{trace.reply={acknowledged:true,confirmed:false}})
  await page.keyboard.press('7')
  await page.locator('.motionReceipt').filter({hasText:'步态未确认'}).waitFor()
  assert.equal(await setting('gait-run').getAttribute('aria-pressed'),'false')
  await page.evaluate(()=>{trace.fsm=4})
  await page.locator('[data-mode-command="gait-run"][aria-pressed=true]').waitFor()
  assert.equal(await page.locator('.speed-values,.speedInputs').count(),0)
  assert.equal(await page.locator('#edit-speeds').innerText(),'高级设置')
  await page.evaluate(()=>{trace.reply={};trace.holdMode=true})
  await setting('speed-high').click()
  await page.locator('.motionReceipt').filter({hasText:'已发送'}).waitFor()
  assert.ok(await setting('speed-high').isDisabled())
  await page.keyboard.press('0')
  assert.equal(await page.evaluate(()=>trace.actions.filter(([path])=>path.endsWith('/speed-high')).length),1)
  await page.evaluate(()=>{trace.holdMode=false;trace.releaseMode()})
  await page.locator('[data-mode-command=speed-high]:enabled').waitFor()
  assert.match(await page.innerText('.motionReceipt'),/已发送/)
  await page.evaluate(()=>{trace.reply={acknowledged:true,confirmed:false}})
  await page.keyboard.press('0')
  await page.locator('.motionReceipt').filter({hasText:'档位未回读'}).waitFor()
  assert.equal(await setting('speed-high').getAttribute('aria-pressed'),'false')
  assert.equal(await setting('speed-low').getAttribute('aria-pressed'),'false')
  assert.equal(await page.locator('.speed-values').count(),0)
  await page.evaluate(()=>{trace.speedLevel=1})
  await page.locator('[data-mode-command="speed-high"][aria-pressed=true]').waitFor()
  await page.locator('.motionReceipt').filter({hasText:'已确认'}).waitFor()
  const beforeEdit=await page.evaluate(()=>trace.actions.length)
  await page.click('#edit-speeds')
  assert.deepEqual(await page.locator('.speed-values b').allTextContents(),['0.12','0.08','14.3'])
  await page.fill('#set-vx','0.20')
  await page.click('#apply-speeds')
  assert.equal(await page.locator('.speedInputs,.speed-values').count(),0)
  assert.match(await page.innerText('#edit-speeds'),/已自定义/)
  assert.equal(await setting('speed-high').getAttribute('aria-pressed'),'true')
  await page.click('#edit-speeds')
  assert.equal(await page.inputValue('#set-vx'),'0.2')
  await page.getByRole('button',{name:'恢复默认',exact:true}).click()
  await page.click('#apply-speeds')
  assert.equal(await page.innerText('#edit-speeds'),'高级设置')
  assert.equal(await page.evaluate(()=>trace.actions.length),beforeEdit)
  assert.equal(await page.evaluate(()=>trace.moves.length),1)
  await page.click('#edit-speeds')
  await page.fill('#set-vx','0.20')
  await page.click('#apply-speeds')
  const grants=await page.evaluate(()=>trace.actions.filter(([url])=>url==='/live/enable').length)
  await page.keyboard.down('w')
  await page.waitForFunction(()=>trace.moves.length===2)
  await page.click('.rail [data-page=collect]')
  await page.waitForSelector('.motionAccess:enabled')
  await page.keyboard.down('w') // autorepeat from the old surface
  await page.keyboard.up('w')
  assert.equal(await page.innerText('.motionAccess'),'结束控制')
  assert.deepEqual(await page.evaluate(()=>[trace.armed,trace.epoch,trace.moves.length,
    trace.actions.filter(([,phase])=>phase==='stop').length]),[true,1,2,2])
  await page.click('.rail [href="/real"]')
  await page.waitForSelector('#live[data-armed=true]')
  await page.click('.rail [data-page=collect]')
  await page.waitForSelector('.motionKeys [data-command=forward]:enabled')
  assert.deepEqual(await page.evaluate(()=>[trace.epoch,trace.actions.filter(([url])=>url==='/live/enable').length]),[3,grants])
  assert.ok(await page.isEnabled('#captureDuration'))
  await page.click('#edit-speeds')
  assert.equal(await page.inputValue('#set-vx'),'0.2')
  await page.click('#edit-speeds')
  await page.waitForSelector('#taskDesk')
  assert.equal(await page.locator('#captureMode,#preview-toggle,#captureDesk').count(),0)
  assert.deepEqual(await page.evaluate(() => [trace.opened, trace.closed]), [2,1])
  assert.deepEqual(await pad(),commands)
  assert.equal(await page.locator('#buildMap').count(),0)
  await page.click('#taskStart:enabled')
  await page.waitForSelector('.reconstruction canvas')
  assert.equal(await page.evaluate(()=>trace.build),false)
  await page.waitForSelector('.motionKeys [data-command=forward]:enabled')
  assert.ok(await page.isEnabled('.motionAccess'))
  assert.ok(await page.isDisabled('.envSwitch [data-env=sim]'))
  assert.equal(await page.locator('.motionSegments button:enabled').count(),5)
  assert.equal(await setting('speed-high').getAttribute('aria-pressed'),'true')
  const requests=await page.evaluate(()=>trace.actions.length)
  await page.click('#edit-speeds')
  await page.fill('#set-vx','0.49')
  assert.ok(await page.isDisabled('#apply-speeds'))
  await page.fill('#set-vx','0.23')
  await page.fill('#set-vy','-0.03')
  assert.ok(await page.isDisabled('#apply-speeds'))
  await page.fill('#set-vy','0.11')
  await page.fill('#set-yaw','48.8')
  assert.ok(await page.isDisabled('#apply-speeds'))
  await page.fill('#set-yaw','25.5')
  await page.click('#apply-speeds')
  assert.match(await page.innerText('#edit-speeds'),/已自定义/)
  assert.equal(await page.evaluate(()=>trace.actions.length),requests)
  assert.ok(await page.locator('#brake').evaluate(e=>e.getBoundingClientRect().bottom<innerHeight))
  await page.keyboard.press('1')
  await page.keyboard.down('w')
  await page.waitForFunction(() => trace.actions.filter(([,phase]) => phase === 'start').length === 3)
  const [vx,vy,yaw]=await page.evaluate(()=>trace.moves.at(-1))
  assert.deepEqual([vx,vy],[.23,.11])
  assert.ok(Math.abs(yaw-25.5*Math.PI/180)<1e-12)
  assert.ok(await page.isDisabled('#edit-speeds'))
  await page.getByTitle('回传中 · 2 点').waitFor()
  assert.equal(await page.isDisabled('#device-link'), true)
  await page.keyboard.up('w')
  await page.waitForFunction(() => trace.actions.filter(([,phase]) => phase === 'stop').length === 3)
  assert.ok(!await page.evaluate(() => trace.previewRequested))
  await page.click('#taskStop')
  await page.waitForSelector('#taskStart:enabled')
  await page.click('.motionAccess')
  await page.waitForFunction(() => !trace.armed)
  await page.check('.captureMotion input:enabled')
  await page.click('.motionAccess')
  await page.waitForSelector('.motionPad [data-key=W]:enabled')
  await page.keyboard.down('w')
  await page.waitForSelector('.motionPad [data-key=W].pressed')
  await page.click('.rail [data-page=replay]')
  await page.keyboard.up('w')
  await page.waitForFunction(() => !trace.armed)
  await page.waitForSelector('#libraryPanel')
  assert.equal(await page.locator('.motionPad,#lockMotion').count(),0)
  await page.click('.rail [href="/real"]')
  await page.waitForFunction(() => !trace.armed)
  await page.click('#device-link')
  await page.getByText('192.0.2.1',{exact:true}).waitFor()
  await page.click('#disconnect')
  await page.waitForSelector('#device-link:not(.online):enabled')
  assert.equal(await page.evaluate(() => trace.closed), 2)
  console.log('Drive: shared manual control, router lease release, single video subscription and offline reconnection passed')
})
