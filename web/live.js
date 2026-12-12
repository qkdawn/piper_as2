'use strict'

window.as2Live = (() => {
  const el = id => document.getElementById(id)
  let ui, lease = '', current = {}, pending = '', polling = false, epoch = 0
  let feedback = ''
  const headers = () => ({'X-AS2-Lease': lease, 'X-AS2-Time': String(Date.now())})
  const focused = () => !document.hidden && document.hasFocus()

  async function post(path, data = {}, timeout = 1500) {
    const response = await fetch(path, {
      method: 'POST', headers: {...headers(), 'Content-Type': 'application/json'},
      body: JSON.stringify(data), signal: AbortSignal.timeout(timeout),
      keepalive: path === '/live/disable',
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || '请求失败')
    return result
  }

  function render() {
    const connected = Boolean(current.connected)
    const ready = connected && current.state?.process_state === 0 && !current.warning
    el('live').dataset.armed = String(Boolean(lease))
    el('permission').textContent = lease ? '真机控制已启用' : '控制已锁定'
    for (const id of ['target', 'source', 'key', 'check', 'connect']) {
      el(id).disabled = Boolean(connected || pending)
    }
    el('check').hidden = el('connect').hidden = connected
    el('disconnect').hidden = !connected
    el('disconnect').disabled = Boolean(pending || lease)
    el('connect').textContent = pending === 'connect' ? '连接中…' : '连接 AS2'
    el('check').textContent = pending === 'check' ? '检测中…' : '检测地址'
    el('consent').disabled = Boolean(!ready || lease || pending)
    el('position').disabled = Boolean(el('consent').disabled || current.position_error)
    if (!current.state || current.position_error) el('position').checked = false
    el('source-details').hidden = connected
    el('consent-label').hidden = el('position-label').hidden = !connected || Boolean(lease)
    el('enable').hidden = !connected
    el('position-info').textContent = current.position_error ||
      (el('position').checked ? '机身平移无法确认实际位移' : '')
    el('enable').disabled = Boolean(pending || (!lease && (!ready || !el('consent').checked)))
    el('enable').textContent = lease ? '锁定控制' : '启用真机控制'
    el('freshness').textContent = current.state ? '运动状态 · ' + current.age_ms + ' ms 前' : ''
    if (current.state?.rpy_deg) {
      const [roll, pitch, yaw] = current.state.rpy_deg
      el('freshness').textContent += ` · 横滚 ${roll}° · 俯仰 ${pitch}° · 偏航 ${yaw}°`
    }
    const low = current.lowstate
    const parts = []
    if (connected && low) {
      parts.push('运动状态 ' + current.sport_frames + ' 帧', 'LowState ' + low.frames + ' 帧')
      if (!low.frames) parts.push('已订阅，尚未收到首帧')
      else if (!low.fresh) parts.push('底层数据已过期')
      else {
        parts.push(low.age_ms + ' ms 前', '关节角字段 ' + low.joint_positions + '/12')
        parts.push(low.rpy_deg ? '底层 IMU 横滚 / 俯仰 / 偏航 ' + low.rpy_deg.join('° / ') + '°' : '底层 IMU 无有效姿态')
      }
    }
    el('sensor-status').textContent = parts.join(' · ')
    el('live-warning').textContent = current.warning || feedback
  }

  function lock() {
    ++epoch
    el('consent').checked = false
    el('position').checked = false
    if (lease) {
      ui.cancelInput()
      post('/live/disable').catch(() => ui.showNotice('锁定请求无回执，请确认设备已停止。'))
      lease = ''
    }
    ui.render()
  }

  async function poll() {
    if (polling || pending || document.hidden) return
    polling = true
    const generation = epoch
    try {
      const data = await post('/live/status', {}, 900)
      if (generation !== epoch) return
      current = data
      if (current.ip) el('target').value = current.ip
      ui.applyResult(data)
      if (lease && !data.armed) {
        lock()
        ui.showNotice('真机控制已锁定，恢复后请重新启用。')
      }
      if (!data.state) el('consent').checked = false
    } catch {
      if (generation !== epoch) return
      current = {warning: '控制台通信中断，已锁定。'}
      ui.applyResult({})
      lock()
    } finally {
      polling = false
      ui.render()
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
        const data = await post('/live/enable', {position: el('position').checked})
        lease = data.lease
        if (epoch !== generation || !focused()) return lock()
        el('device-controls').focus({preventScroll: true})
      } else {
        const body = {target: el('target').value.trim(), source: el('source').value.trim()}
        if (action === 'connect') {
          body.key = el('key').value
          el('key').value = ''
        }
        const data = await post('/' + action, body, 35000)
        if (data.ip) el('target').value = data.ip
        if (action === 'check') feedback = data.ip + ' 已响应。已配置 .env 时可直接连接。'
        else {
          current = data
          ui.applyResult(data)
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
    el('consent').onchange = el('position').onchange = render
    el('target').oninput = () => { feedback = ''; render() }
    window.addEventListener('blur', lock)
    window.addEventListener('pagehide', lock)
    document.addEventListener('visibilitychange', () => { if (document.hidden) lock() })
    ui.render()
    poll()
    setInterval(poll, 350)
  }

  return {
    start, headers, lock, poll, render,
    get connected() { return Boolean(current.connected) },
    get enabled() { return Boolean(lease) },
    get unsupported() { return new Set(current.unsupported || ['body-forward', 'body-back', 'body-left', 'body-right']) },
  }
})()
