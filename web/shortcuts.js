'use strict'

// Shift shortcuts only exist on the real AS2 page. The server owns the key list.
window.as2Shortcuts = ({live, request, showNotice, postureNames, control}) => {
  const el = id => document.getElementById('sdk-' + id)
  const bindings = JSON.parse(el('panel').dataset.bindings)
  const dialog = el('dialog'), form = el('form'), fields = el('fields')
  const {h, render, Fragment} = Vue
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
  const operation = Vue.shallowReactive({pending:'', draft:null})
  const byCode = new Map()
  const rows = groups.map(([letters, title]) => {
    const methods = Object.keys(bindings).filter(method => letters.includes(bindings[method][0]))
    for (const method of methods) {
      const key = bindings[method][0]
      byCode.set((/\d/.test(key) ? 'Digit' : 'Key') + key, method)
    }
    return {title, methods}
  })
  const modeId = Vue.computed(() => control.result.state?.fsm_id)
  const blocked = Vue.computed(() => Boolean(control.input || control.busy || control.stopping || live.stopping || operation.pending))
  function shortcut(method) {
    const [key, name, kind, mode] = bindings[method]
    const unsupported = live.unsupportedKeys.includes(method)
    const busy = operation.pending === method || live.runningKey === method
    const disabled = !live.enabled || unsupported || !live.shortcuts.includes(method) ||
      (method !== 'PlayStop' && blocked.value) || busy
    const label = kind === 'stance' && modeId.value === mode ? '退出' + name : name
    return {key, kind, label, unsupported, busy, disabled}
  }
  function button(method) {
    const {key, kind, label, unsupported, busy, disabled} = shortcut(method)
    return h('button', {
      key:method, type:'button', class:'sdk-key', disabled, onClick:() => choose(method),
      'data-kind':kind, 'data-sdk':method, 'data-blocked':String(unsupported),
      'aria-keyshortcuts':'Shift+' + key, 'aria-busy':String(busy),
      title:method + '()' + (unsupported ? ' · 设备未实现' : kind === 'flip' ? ' · WebRTC 支持待确认' : ''),
    }, [h('kbd', 'Shift + ' + key), h('span', label)])
  }
  const ShortcutPanel = () => h(Fragment, rows.map(({title, methods}) =>
    h('div', {class:'sdk-row'}, [h('h3', title), h('div', {class:'sdk-group'}, methods.map(button))])))
  render(h(ShortcutPanel), el('rows'))
  Vue.onScopeDispose(() => render(null, el('rows')))
  Vue.watchSyncEffect(() => {
    const {draft} = operation
    if (draft && (shortcut(draft.method).disabled || draft.mode !== modeId.value)) cancel()
  })

  function cancel() {
    operation.draft = null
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
    const {disabled, label} = shortcut(method)
    if (operation.draft || disabled || document.hidden || !document.hasFocus()) return
    const [key, , kind, mode] = bindings[method]
    if (kind === 'read' || kind === 'stop') return send(method, {})
    fields.replaceChildren()
    el('error').textContent = ''
    el('title').textContent = label
    el('method').textContent = 'Shift + ' + key + '  ·  ' + method
    el('description').textContent = instructions[method] || instructions[kind] || ''
    const moving = ['stance', 'jump', 'flip', 'gesture'].includes(kind)
    dialog.dataset.motion = String(moving)
    el('apply').textContent = moving ? '确认' + label : '确认发送'
    const args = {}
    if (kind === 'stance') args.enter = modeId.value !== mode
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
    operation.draft = {method, args, mode: modeId.value}
    dialog.showModal()
  }

  // Decode locally. Only the sample count goes to the control lease check.
  async function pcm(file) {
    if (!file || file.size > 16 * 1024 * 1024) throw Error('请选择不超过 16 MB 的音频文件。')
    const decoder = new OfflineAudioContext(1, 1, 16000)
    const decoded = await decoder.decodeAudioData(await file.arrayBuffer())
    if (!decoded.length || decoded.length > 480000) throw Error('音频不能超过 30 秒。')
    return decoded
  }

  form.onsubmit = async event => {
    event.preventDefault()
    const selected = operation.draft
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
      if (selected !== operation.draft || !document.hasFocus() || shortcut(method).disabled) return
      cancel()
      send(method, payload)
    } catch (error) {
      if (operation.draft === selected) el('error').textContent = error.message || '无法读取音频'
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

  let audioEpoch = 0
  async function send(method, data) {
    const label = shortcut(method).label
    const stream = method === 'PlayStream'
    const rtc = window.as2RTC
    const session = stream && rtc.stream
    const headers = {'X-AS2-Confirm': method, 'Content-Type': 'application/json'}
    if (method === 'PlayStop') {
      audioEpoch++
      rtc.stopAudio()
    }
    const epoch = audioEpoch
    if (method !== 'PlayStop') operation.pending = method
    el('result').textContent = label + ' · 等待回执'
    try {
      const {response, result} = await request('/api/shortcut/' + method, {
        method: 'POST', headers, body: JSON.stringify(stream ? {samples:data.length} : data),
      }, 55000)
      if (stream && response.ok) {
        if (!result.authorized || epoch !== audioEpoch || session !== rtc.stream || !document.hasFocus()) return
        await rtc.play(data)
      }
      el('result').textContent = label + ' · ' + (response.ok ? describe(method, result.value) : result.error)
    } catch {
      el('result').textContent = label + ' · 未收到回执，请核对设备状态'
    } finally {
      if (operation.pending === method) operation.pending = ''
      showNotice(el('result').textContent)
      await live.poll()
    }
  }

  return {
    cancel,
    get editing() { return Boolean(operation.draft) },
    get pending() { return Boolean(operation.pending) },
    has: code => byCode.has(code),
    press: code => choose(byCode.get(code)),
  }
}
