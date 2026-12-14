'use strict'

window.as2Live = (() => {
  const el = id => document.getElementById(id)
  let ui, polling = false, epoch = 0
  const panel = Vue.shallowReactive({lease:'', current:{}, pending:'', feedback:'', consent:false})
  let inputEpoch = 0
  let background = false, resetInput = false
  let stopRevision = 0, stopTimer
  const headers = () => ({'X-AS2-Lease': panel.lease, 'X-AS2-Time': String(Date.now()),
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

  function telemetry() {
    const data = Vue.computed(() => panel.current)
    const low = Vue.computed(() => data.value.lowstate)
    const valid = Vue.computed(() => !low.value?.paused && low.value?.fresh)
    const degrees = v => Number.isFinite(v) ? v.toFixed(2) + '°' : '—'
    const age = ms => ms == null ? '—' : ms + ' ms 前'
    const interruptions = Vue.computed(() => {
      const gaps = data.value.timing?.interruptions_60s
      return data.value.connected && Number.isFinite(gaps) ? gaps + ' 次' : '—'
    })
    return {data, low, valid, panel, degrees, age, interruptions}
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
    panel.current = Vue.shallowReactive(data)
    ui.applyResult(data)
    const low = data.lowstate
    const device = data.connected && data.ip
    const source = device && !low?.paused && device + '/' + (low?.source || 'webrtc')
    panel.sportRate = sportRate(data.sport_frames, data.age_ms, device, data.age_ms > 650)
    panel.lowRate = lowRate(low?.frames, low?.age_ms, source, !low?.fresh)
  }

  function bindAccess() {
    const {current, lease, pending, feedback} = panel
    const connection = el('connection')
    const connected = Boolean(current.connected)
    const enabled = Boolean(lease && !current.paused)
    connection.textContent = current.retrying ? '正在重试' : !connected ? '未连接'
      : current.paused ? '已连接 · 动作暂停' : enabled ? (current.seat_only ? '仅限退出坐姿' : '控制已启用') : '已连接 · 已锁定'
    connection.dataset.state = current.retrying ? '' : connected ? 'online' : 'offline'
    el('live').dataset.connected = String(connected)
    el('live').dataset.armed = String(enabled)
    el('live').dataset.paused = String(Boolean(current.paused))
    el('live').dataset.retrying = String(Boolean(current.retrying))
    el('link-state').textContent = current.retrying ? '正在重试' : connected ? '已连接' :
      pending === 'connect' ? '连接中' : '未连接'
    el('robot-address').hidden = !connected
    el('robot-address').textContent = connected ? current.ip || el('target').value : ''
    el('disconnect').hidden = !connected
    el('disconnect').disabled = Boolean(pending || lease)
    el('disconnect').title = lease ? '请先锁定控制再断开连接' : ''
    el('disconnect').textContent = pending === 'disconnect' ? '断开中…' : '断开连接'
    el('telemetry').hidden = !connected
    // The permission badge already shows interrupted input. Keep explicit
    // failures and outstanding stop requests visible.
    const pausedInput = current.paused && !current.stop_pending && !current.retrying
    el('live-warning').textContent = pausedInput ? '' : current.warning || (current.stop_pending ? '正在停止移动' : feedback)
  }

  function lock() {
    ++epoch
    background = false
    resetInput = false
    if (panel.current.paused) panel.current.paused = false
    panel.consent = el('consent').checked = false
    if (panel.lease) {
      ui.cancelInput()
      ui.resetDriveSpeed()
      post('/live/disable').catch(() => ui.showNotice('锁定请求无回执，请确认设备已停止。'))
      panel.lease = ''
    }
  }

  function pause() {
    if (panel.pending === 'enable') ++epoch
    if (!panel.lease || background) return
    ++epoch
    background = true
    panel.current.paused = true
    ui.cancelInput()
    // Repeat the cancellation with the next poll in case the
    // browser suspended this request. Both target the same input epoch.
    resetInput = true
    post('/live/pause').catch(() => {})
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
    panel.current.stop_pending = true
  }

  async function poll() {
    if (polling || panel.pending || document.hidden) return
    clearTimeout(stopTimer)
    polling = true
    const generation = epoch
    const revision = stopRevision
    try {
      const data = await post('/live/status', {}, 900)
      if (generation !== epoch || revision !== stopRevision) return
      resetInput = false
      if (background && panel.lease && data.armed) data.paused = true
      updateStatus(data)
      if (panel.current.ip) el('target').value = panel.current.ip
      if (panel.lease && (data.paused || data.armed)) {
        const nextEpoch = data.input_epoch ?? 0
        const interrupted = inputEpoch !== nextEpoch
        inputEpoch = nextEpoch
        if (interrupted || data.paused) ui.cancelInput()
      } else if (panel.lease) {
        lock()
        ui.showNotice(data.connected ? '真机控制已锁定，恢复后请重新启用。' :
          data.warning || '真机已断开，请重新连接。')
      }
      if (!data.state && !panel.lease) panel.consent = el('consent').checked = false
    } catch {
      if (generation !== epoch || revision !== stopRevision) return
      // Losing a status response does not mean WebRTC disconnected. Cancel
      // input now and let the next server response confirm tab ownership.
      updateStatus({connected: panel.current.connected, retrying: true, paused: Boolean(panel.lease),
        warning: '控制台状态暂不可用，正在重试。'})
      if (panel.lease) {
        resetInput = true
        ui.cancelInput()
      }
    } finally {
      polling = false
      if (generation !== epoch && panel.lease && !background) poll()
      else if (panel.current.stop_pending && !panel.current.stop_failed) stopTimer = setTimeout(poll, 80)
    }
  }

  async function operate(action) {
    if (panel.pending) return
    if (action === 'enable' && panel.lease) return lock()
    const generation = ++epoch
    panel.pending = action
    panel.feedback = ''
    try {
      if (action === 'enable') {
        if (!focused() || !el('consent').checked) return
        const data = await post('/live/enable', {seat_only: Boolean(panel.current.check_sit)})
        inputEpoch = 0
        panel.lease = data.lease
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
        if (action === 'check') panel.feedback = data.ip + ' 已响应'
        else {
          updateStatus(data)
          panel.consent = el('consent').checked = false
        }
      }
    } catch (error) {
      panel.feedback = error.name === 'TimeoutError' ? '操作超时，请刷新状态。' : error.message
      ui.showNotice(panel.feedback)
    } finally {
      panel.pending = ''
      poll()
    }
  }

  function start(callbacks) {
    ui = callbacks
    const host = el('live')
    const connected = Vue.computed(() => Boolean(panel.current.connected))
    const busy = Vue.computed(() => connected.value || Boolean(panel.pending))
    const ready = Vue.computed(() => connected.value && panel.current.can_enable &&
      !panel.current.warning && !panel.current.stop_pending)
    const mount = (target, render, setup) => {
      target.replaceChildren()
      Vue.render(Vue.h({render, setup}), target)
      Vue.onScopeDispose(() => Vue.render(null, target))
    }
    mount(host, AS2Views.liveAccess, () => ({panel, connected, busy, ready, operate}))
    mount(el('telemetry'), AS2Views.telemetry, telemetry)
    el('target').value = host.dataset.ip || ''
    el('source').value = host.dataset.source || ''
    Vue.watchSyncEffect(bindAccess)
    Vue.watchSyncEffect(() => window.as2Camera?.setConnected(Boolean(panel.current.connected), panel.current.timing))
    window.as2Cockpit?.(panel)
    el('disconnect').onclick = () => operate('disconnect')
    window.addEventListener('blur', pause)
    window.addEventListener('focus', resume)
    window.addEventListener('pagehide', lock)
    document.addEventListener('visibilitychange', () => document.hidden ? pause() : resume())
    poll()
    const timer = setInterval(poll, 350)
    Vue.onScopeDispose(() => {
      ++epoch
      clearInterval(timer)
      clearTimeout(stopTimer)
    })
  }

  return {
    start, headers, lock, poll, trackStop,
    get escape() { return panel.current.escape },
    get seatOnly() { return Boolean(panel.current.seat_only) },
    get stopping() { return Boolean(panel.current.stop_pending) },
    get connected() { return Boolean(panel.current.connected) },
    get blocked() { return Boolean(panel.current.stop_pending || panel.current.paused || panel.current.retrying) },
    get canDrive() { return this.connected && this.enabled && !this.blocked && !this.seatOnly },
    get canSteer() { return this.canDrive && panel.current.can_steer },
    get shortcuts() { return panel.current.shortcuts || [] },
    get unsupportedKeys() { return panel.current.shortcut_unsupported || [] },
    get runningKey() { return panel.current.shortcut_busy },
    get enabled() { return Boolean(panel.lease && !panel.current.paused) },
  }
})()
