'use strict'

// Shift shortcuts only exist on the real AS2 page. The server owns the key list.
window.as2Shortcuts = ({live, request, showNotice, postureNames, render}) => {
  const el = id => document.getElementById('sdk-' + id)
  const bindings = JSON.parse(el('panel').dataset.bindings)
  const dialog = el('dialog'), form = el('form'), fields = el('fields')
  const byCode = new Map(), buttons = new Map()
  const groups = [
    ['1234567890', '特殊步态、跳跃与控制设置'],
    ['QWERTYUIO', '互动动作与状态'],
    ['ASDFGHJKL', '音频、音量与头灯'],
    ['ZXCVBN', '唤醒词与语音指令'],
  ]
  const modeNames = ['', '唤醒词', '按键说话', '关闭']
  const instructions = {
    stance: '切换支撑姿态可能失去平衡。请确认已停稳，地面平整、周围无人、电量充足且无外加载荷。再次使用同一组合键可退出。',
    jump: '机器狗会腾空。请确认已经停稳，起落区域和上方空间充足，地面防滑且无人靠近。',
    flip: '当前 WebRTC 固件可能不支持空翻。请先确认机型与固件支持，场地满足厂家要求，机器狗未负载且周围无人。',
    gesture: '请确认机器狗已停稳，周围留有动作空间。停止移动键无法保证中断此动作。',
    SetAutoRecovery: '开启后机器狗跌倒时可能自行翻滚起身。有外加载荷时请勿开启。',
    SwitchJoystick: '关闭会屏蔽物理及虚拟摇杆输入。开启前请确认摇杆回中，无人操作遥控器。',
    SetOfflineVoiceEnable: '开启后可能响应附近的语音指令。请确认现场安全，设置会保留到下次开机。',
  }
  let state, pending = '', draft = null
  // The driving workspace exposes the same shortcuts in its expandable panel.
  for (const [letters, title] of groups) {
    const row = document.createElement('div'), group = document.createElement('div')
    const heading = document.createElement('h3')
    row.className = 'sdk-row'
    group.className = 'sdk-group'
    heading.textContent = title
    for (const [method, [key, name, kind]] of Object.entries(bindings)) {
      if (!letters.includes(key)) continue
      const code = (/\d/.test(key) ? 'Digit' : 'Key') + key
      const button = document.createElement('button'), cap = document.createElement('kbd')
      const label = document.createElement('span')
      button.type = 'button'
      button.disabled = true
      button.className = 'sdk-key'
      button.dataset.kind = kind
      button.dataset.sdk = method
      button.setAttribute('aria-keyshortcuts', 'Shift+' + key)
      cap.textContent = 'Shift + ' + key
      label.textContent = name
      button.append(cap, label)
      button.onclick = () => choose(method)
      byCode.set(code, button)
      buttons.set(method, {button, label})
      group.append(button)
    }
    row.append(heading, group)
    el('rows').append(row)
  }

  function update(next, blocked) {
    state = next
    for (const [method, {button, label}] of buttons) {
      const [, name, kind, mode] = bindings[method]
      const unsupported = live.unsupportedKeys.includes(method)
      const leaving = kind === 'stance' && state?.fsm_id === mode
      const busy = pending === method || live.runningKey === method
      button.disabled = !live.enabled || unsupported || !live.shortcuts.includes(method) ||
        (method !== 'PlayStop' && (blocked || Boolean(pending))) || busy
      button.dataset.blocked = String(unsupported)
      button.setAttribute('aria-busy', String(busy))
      const text = leaving ? '退出' + name : name
      if (label.textContent !== text) label.textContent = text
      button.title = method + '()' + (unsupported ? ' · 设备未实现' :
        kind === 'flip' ? ' · WebRTC 支持待确认' : '')
    }
    if (draft && (buttons.get(draft.method).button.disabled || draft.mode !== state?.fsm_id)) cancel()
  }

  function cancel() {
    draft = null
    if (dialog.open) dialog.close()
  }

  function field(name, title, type, options = {}) {
    const label = document.createElement('label')
    const control = document.createElement(type === 'select' ? 'select' : 'input')
    if (type === 'select') {
      control.add(new Option('请选择', ''))
      for (const [value, text] of options) control.add(new Option(text, value))
    } else {
      control.type = type
      Object.assign(control, options)
    }
    control.required = type !== 'checkbox' ? !['cn', 'en'].includes(name) : true
    control.name = name
    label.append(title, control)
    fields.append(label)
    return control
  }

  function choose(method) {
    const {button, label} = buttons.get(method)
    if (draft || button.disabled || document.hidden || !document.hasFocus()) return
    const [key, , kind, mode] = bindings[method]
    if (kind === 'read' || kind === 'stop') return send(method, {})
    fields.replaceChildren()
    el('error').textContent = ''
    el('title').textContent = label.textContent
    el('method').textContent = 'Shift + ' + key + '  ·  ' + method
    el('description').textContent = instructions[method] || instructions[kind] || ''
    const moving = ['stance', 'jump', 'flip', 'gesture'].includes(kind)
    dialog.dataset.motion = String(moving)
    el('apply').textContent = moving ? '确认' + label.textContent : '确认发送'
    const args = {}
    if (kind === 'stance') args.enter = state?.fsm_id !== mode
    if (kind === 'volume') field('volume', '音量', 'number', {min: 0, max: 100, step: 1})
    if (kind === 'speech') {
      field('text', '朗读内容', 'text', {maxLength: 200})
      field('speaker', '语言', 'select', [[0, '中文'], [1, '英语']]).value = '0'
    }
    if (kind === 'wav') field('path', '机载 WAV 路径', 'text', {maxLength: 240})
    if (kind === 'led') {
      for (const [key, title, value] of [['r', '红', 25], ['g', '绿', 118], ['b', '蓝', 255]]) {
        field(key, title + ' (0–255)', 'number', {min: 0, max: 255, value})
      }
    }
    if (kind === 'toggle' || kind === 'switch')
      field('enabled', '目标状态', 'select', [[1, '开启'], [0, '关闭']])
    if (kind === 'vui') field('mode', '语音模式', 'select', [[1, modeNames[1]], [2, modeNames[2]], [3, modeNames[3]]])
    if (kind === 'wake') {
      field('cn', '中文唤醒词', 'text', {maxLength: 40})
      field('en', '英文唤醒词', 'text', {maxLength: 40})
    }
    if (kind === 'pcm') {
      const file = el('file').files[0]
      if (!file) {
        const panel = document.getElementById('more-settings')
        if (panel) panel.open = true
        el('file').focus()
        showNotice('请先在组合键下方选择本机音频。')
        return
      }
      el('description').textContent = file.name
    }
    if (moving) field('safe', '我已确认现场条件，允许本次动作', 'checkbox')
    draft = {method, args, mode: state?.fsm_id}
    dialog.showModal()
  }

  // Convert locally so the controller receives bounded, headerless mono PCM only.
  async function pcm(file) {
    if (!file || file.size > 16 * 1024 * 1024) throw Error('请选择不超过 16 MB 的音频文件。')
    const decoder = new OfflineAudioContext(1, 1, 16000)
    const decoded = await decoder.decodeAudioData(await file.arrayBuffer())
    if (!decoded.length || decoded.length > 480000) throw Error('音频不能超过 30 秒。')
    const output = new OfflineAudioContext(1, decoded.length, 16000)
    const source = output.createBufferSource()
    source.buffer = decoded
    source.connect(output.destination)
    source.start()
    const samples = (await output.startRendering()).getChannelData(0)
    const data = new DataView(new ArrayBuffer(samples.length * 2))
    samples.forEach((s, i) => data.setInt16(2 * i, Math.round(32767 * Math.max(-1, Math.min(1, s))), true))
    return data.buffer
  }

  form.onsubmit = async event => {
    event.preventDefault()
    const selected = draft
    if (!selected || el('apply').disabled) return
    const {method, args} = selected
    el('apply').disabled = true
    try {
      for (const [key, value] of new FormData(form)) {
        if (key === 'safe') continue
        args[key] = ['r', 'g', 'b', 'volume', 'mode', 'enabled', 'speaker'].includes(key) ? Number(value) : value.trim()
      }
      if (method === 'SetWakeupName' && !args.cn && !args.en) throw Error('请至少填写一个唤醒词。')
      const payload = method === 'PlayStream' ? await pcm(el('file').files[0]) : args
      if (selected !== draft || !document.hasFocus() || buttons.get(method).button.disabled) return
      cancel()
      send(method, payload)
    } catch (error) {
      if (draft === selected) el('error').textContent = error.message || '无法读取音频'
    } finally {
      el('apply').disabled = false
    }
  }
  el('cancel').onclick = cancel
  dialog.oncancel = cancel

  function describe(method, value) {
    if (method === 'PlayStream') return '已加入播放队列'
    if (method === 'TtsMaker') return '已加入朗读队列'
    if (bindings[method][2] !== 'read') return '已收到回执'
    if (value == null) return '设备未返回数据'
    if (method === 'GetVolume') return value.volume == null ? '未知' : value.volume + '%'
    if (method === 'GetVuiMode') return modeNames[value] || '未知'
    if (method === 'GetWakeupName') return [value.cn_name, value.en_name].filter(Boolean).join(' / ') || '未设置'
    if (method === 'GetState') {
      return [postureNames[value.fsm_id] || value.fsm_name || '姿态未知',
        ['低速档', '高速档'][value.speed_level], ['自动起身关', '自动起身开'][value.auto_recovery_switch],
        ['空闲', '动作进行中'][value.process_state]].filter(Boolean).join(' · ')
    }
    return ['已关闭', '已开启'][value] || '未知'
  }

  async function send(method, data) {
    const label = buttons.get(method).label.textContent
    const stream = method === 'PlayStream'
    const headers = {'X-AS2-Confirm': method,
      'Content-Type': stream ? 'application/octet-stream' : 'application/json'}
    if (method !== 'PlayStop') pending = method
    el('result').textContent = label + ' · 等待回执'
    render()
    try {
      const {response, result} = await request('/api/shortcut/' + method, {
        method: 'POST', headers, body: stream ? data : JSON.stringify(data),
      }, 55000)
      el('result').textContent = label + ' · ' + (response.ok ? describe(method, result.value) : result.error)
    } catch {
      el('result').textContent = label + ' · 未收到回执，请核对设备状态'
    } finally {
      if (pending === method) pending = ''
      showNotice(el('result').textContent)
      await live.poll()
      render()
    }
  }

  return {
    update, cancel,
    get editing() { return Boolean(draft) },
    get pending() { return Boolean(pending) },
    has: code => byCode.has(code),
    press: code => byCode.get(code)?.click(),
  }
}
