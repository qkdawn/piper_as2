'use strict'

window.as2Live = (() => {
  const el = id => document.getElementById(id)
  let ui, lease = '', current = {}, pending = '', polling = false, epoch = 0
  let feedback = ''
  let inputEpoch = 0
  let background = false, resetInput = false
  let stopRevision = 0, stopTimer
  const headers = () => ({'X-AS2-Lease': lease, 'X-AS2-Time': String(Date.now()),
    'X-AS2-Input-Epoch': String(inputEpoch)})
  const focused = () => !document.hidden && document.hasFocus()

  async function post(path, data = {}, timeout = 1500) {
    const {response, result} = await ui.request(path, {
      method: 'POST', headers: {'Content-Type': 'application/json',
        ...(path === '/live/status' && background ? {'X-AS2-Background': '1'} : {}),
        ...(path === '/live/status' && resetInput ? {'X-AS2-Reset-Input': '1'} : {})},
      body: JSON.stringify(data),
      keepalive: path === '/live/disable' || path === '/live/pause',
    }, timeout, '')
    if (!response.ok) throw new Error(result.error || '请求失败')
    return result
  }

  function showAttitude(prefix, angles) {
    for (const [i, axis] of ['roll', 'pitch', 'yaw'].entries()) {
      const angle = angles?.[i]
      el(prefix + '-' + axis).textContent = Number.isFinite(angle) ? angle.toFixed(2) + '°' : '—'
    }
  }

  // Measure between distinct frame arrivals. A slow stream can span several polls.
  function rateMeter(windowMs) {
    const samples = []
    return (frames, age, source, stale) => {
      const available = source && Number.isFinite(age) && frames > 0
      if (!available || stale) {
        samples.length = 0
        return available ? '0 Hz' : '—'
      }
      const time = performance.now() - age
      const last = samples.at(-1)
      if (last && (last.source !== source || frames < last.frames || time - last.time > windowMs)) {
        samples.length = 0
      }
      if (!samples.length || frames > last.frames) {
        samples.push({time, frames, source})
        while (samples.length > 1 && time - samples[0].time > windowMs) samples.shift()
      }
      const first = samples[0]
      const elapsed = samples.at(-1).time - first.time
      if (elapsed < 200) return '—'
      return Number(((frames - first.frames) * 1000 / elapsed).toFixed(1)) + ' Hz'
    }
  }

  const sportRate = rateMeter(2000), lowRate = rateMeter(5000)
  function updateStatus(data) {
    current = data
    ui.applyResult(data)
    const low = data.lowstate
    const device = data.connected && data.ip
    const source = device && !low?.paused && device + '/' + (low?.source || 'webrtc')
    el('sport-rate').textContent = sportRate(data.sport_frames, data.age_ms, device, data.age_ms > 650)
    el('low-source').title = 'WebRTC'
    el('low-rate').textContent = lowRate(low?.frames, low?.age_ms, source, !low?.fresh)
    const gaps = data.timing?.interruptions_60s
    el('sport-interruptions').textContent = data.connected && Number.isFinite(gaps) ? gaps + ' 次' : '—'
  }

  function render() {
    const connection = el('connection')
    const connected = Boolean(current.connected)
    const enabled = Boolean(lease && !current.paused)
    connection.textContent = current.retrying ? '正在重试' : !connected ? '未连接'
      : current.paused ? '已连接 · 动作暂停' : enabled ? (current.seat_only ? '仅限退出坐姿' : '控制已启用') : '已连接 · 已锁定'
    connection.dataset.state = current.retrying ? '' : connected ? 'online' : 'offline'
    window.as2Camera?.setConnected(connected, current.timing)
    const ready = connected && current.can_enable && !current.warning && !current.stop_pending
    el('live').dataset.connected = String(connected)
    el('live').dataset.armed = String(enabled)
    el('live').dataset.paused = String(Boolean(current.paused))
    el('live').dataset.retrying = String(Boolean(current.retrying))
    el('live-form').hidden = connected
    el('access-controls').hidden = !connected
    el('link-state').textContent = current.retrying ? '正在重试' : connected ? '已连接' :
      pending === 'connect' ? '连接中' : '未连接'
    el('robot-address').hidden = !connected
    el('robot-address').textContent = connected ? current.ip || el('target').value : ''
    el('permission').textContent = !lease ? '控制已锁定' : current.paused ? '控制已保留 · 动作暂停'
      : current.seat_only ? '仅限退出坐姿' : '真机控制已启用'
    for (const id of ['target', 'source', 'key', 'check', 'connect']) {
      el(id).disabled = Boolean(connected || pending)
    }
    el('check').hidden = el('connect').hidden = connected
    el('disconnect').hidden = !connected
    el('disconnect').disabled = Boolean(pending || lease)
    el('disconnect').title = lease ? '请先锁定控制再断开连接' : ''
    el('disconnect').textContent = pending === 'disconnect' ? '断开中…' : '断开连接'
    el('connect').textContent = pending === 'connect' ? '连接中…' : '连接 AS2'
    el('check').textContent = pending === 'check' ? '检测中…' : '检测地址'
    el('consent').disabled = Boolean(!ready || lease || pending)
    el('source-details').hidden = connected
    el('consent-label').hidden = !connected || Boolean(lease)
    el('enable').hidden = !connected
    el('enable').disabled = Boolean(pending || (!lease && (!ready || !el('consent').checked)))
    el('enable').textContent = lease ? '锁定控制' : current.check_sit ? '授权退出坐姿' : '启用真机控制'
    const low = current.lowstate
    el('telemetry').hidden = !connected
    el('freshness').textContent = current.age_ms != null ? current.age_ms + ' ms 前' : '—'
    el('low-age').textContent = low?.paused ? '已暂停' : low?.age_ms != null ? low.age_ms + ' ms 前' : '—'
    showAttitude('sport', current.state?.rpy_deg)
    showAttitude('low', !low?.paused && low?.fresh && low.rpy_deg)
    el('joint-count').textContent = !low?.paused && low?.fresh && low.joint_positions != null ? low.joint_positions + '/12' : '—'
    // The permission badge already shows interrupted input. Keep explicit
    // failures and outstanding stop requests visible.
    const pausedInput = current.paused && !current.stop_pending && !current.retrying
    el('live-warning').textContent = pausedInput ? '' : current.warning || (current.stop_pending ? '正在停止移动' : feedback)
    window.as2Cockpit?.update(current)
  }

  function lock() {
    ++epoch
    background = false
    resetInput = false
    current.paused = false
    el('consent').checked = false
    if (lease) {
      ui.cancelInput()
      ui.resetDriveSpeed()
      post('/live/disable').catch(() => ui.showNotice('锁定请求无回执，请确认设备已停止。'))
      lease = ''
    }
    ui.render()
  }

  function pause() {
    if (pending === 'enable') ++epoch
    if (!lease || background) return
    ++epoch
    background = true
    current.paused = true
    ui.cancelInput()
    // Repeat the cancellation with the next poll in case the
    // browser suspended this request. Both target the same input epoch.
    resetInput = true
    post('/live/pause').catch(() => {})
    ui.render()
  }

  function resume() {
    if (!background || !focused()) return
    ++epoch
    background = false
    poll()
  }

  function trackStop() {
    // Discard polls started before the stop was accepted by the console.
    ++stopRevision
    current.stop_pending = true
    ui.render()
  }

  async function poll() {
    if (polling || pending || document.hidden) return
    clearTimeout(stopTimer)
    polling = true
    const generation = epoch
    const revision = stopRevision
    try {
      const data = await post('/live/status', {}, 900)
      if (generation !== epoch || revision !== stopRevision) return
      resetInput = false
      if (background && lease && data.armed) data.paused = true
      updateStatus(data)
      if (current.ip) el('target').value = current.ip
      if (lease && (data.paused || data.armed)) {
        const nextEpoch = data.input_epoch ?? 0
        const interrupted = inputEpoch !== nextEpoch
        inputEpoch = nextEpoch
        if (interrupted || data.paused) ui.cancelInput()
      } else if (lease) {
        lock()
        ui.showNotice(data.connected ? '真机控制已锁定，恢复后请重新启用。' :
          data.warning || '真机已断开，请重新连接。')
      }
      if (!data.state && !lease) el('consent').checked = false
    } catch {
      if (generation !== epoch || revision !== stopRevision) return
      // Losing a status response does not mean WebRTC disconnected. Cancel
      // input now and let the next server response confirm tab ownership.
      updateStatus({connected: current.connected, retrying: true, paused: Boolean(lease),
        warning: '控制台状态暂不可用，正在重试。'})
      if (lease) {
        resetInput = true
        ui.cancelInput()
      }
    } finally {
      polling = false
      ui.render()
      if (generation !== epoch && lease && !background) poll()
      else if (current.stop_pending && !current.stop_failed) stopTimer = setTimeout(poll, 80)
    }
  }

  async function operate(action) {
    if (pending) return
    if (action === 'enable' && lease) return lock()
    const generation = ++epoch
    pending = action
    feedback = ''
    ui.render()
    try {
      if (action === 'enable') {
        if (!focused() || !el('consent').checked) return
        const data = await post('/live/enable', {seat_only: Boolean(current.check_sit)})
        inputEpoch = 0
        lease = data.lease
        if (epoch !== generation || !focused()) return lock()
        el('device-controls').focus({preventScroll: true})
      } else {
        const body = {target: el('target').value.trim(), source: el('source').value.trim()}
        if (action === 'connect') {
          body.key = el('key').value
          el('key').value = ''
        }
        const data = action === 'connect' ? await window.as2RTC.connect(body) : await post('/' + action, body, 35000)
        if (action === 'disconnect') window.as2RTC.close()
        if (data.ip) el('target').value = data.ip
        if (action === 'check') feedback = data.ip + ' 已响应'
        else {
          updateStatus(data)
          el('consent').checked = false
        }
      }
    } catch (error) {
      feedback = error.name === 'TimeoutError' ? '操作超时，请刷新状态。' : error.message
      ui.showNotice(feedback)
    } finally {
      pending = ''
      ui.render()
      poll()
    }
  }

  function start(callbacks) {
    ui = callbacks
    el('key').oninvalid = () => el('key').setCustomValidity('请输入 32 位十六进制密钥')
    el('key').oninput = () => el('key').setCustomValidity('')
    el('live-form').onsubmit = event => {
      event.preventDefault()
      if (!current.connected) operate('connect')
    }
    for (const id of ['enable', 'disconnect', 'check']) el(id).onclick = () => operate(id)
    el('consent').onchange = render
    el('target').oninput = () => { feedback = ''; render() }
    window.addEventListener('blur', pause)
    window.addEventListener('focus', resume)
    window.addEventListener('pagehide', lock)
    document.addEventListener('visibilitychange', () => document.hidden ? pause() : resume())
    ui.render()
    poll()
    setInterval(poll, 350)
  }

  return {
    start, headers, lock, poll, render, trackStop,
    get escape() { return current.escape },
    get seatOnly() { return Boolean(current.seat_only) },
    get stopping() { return Boolean(current.stop_pending) },
    get connected() { return Boolean(current.connected) },
    get blocked() { return Boolean(current.stop_pending || current.paused || current.retrying) },
    get canDrive() { return this.connected && this.enabled && !this.blocked && !this.seatOnly },
    get canSteer() { return this.canDrive && current.can_steer },
    get shortcuts() { return current.shortcuts || [] },
    get unsupportedKeys() { return current.shortcut_unsupported || [] },
    get runningKey() { return current.shortcut_busy },
    get enabled() { return Boolean(lease && !current.paused) },
  }
})()
