const connection = document.querySelector('#connection')
const posture = document.querySelector('#posture')
const postureHint = document.querySelector('#posture-hint')
const refresh = document.querySelector('#refresh')
const emergencyStop = document.querySelector('#emergency-stop')
const notice = document.querySelector('#notice')
const controlArea = document.querySelector('#device-controls')
const keyboardMain = document.querySelector('#keyboard-main')
const livePanel = document.querySelector('#live')
const dashboard = Boolean(livePanel || document.querySelector('link[href="/dashboard.css"]'))
const live = livePanel ? window.as2Live : null
if (livePanel && !live) throw Error('真机模块加载失败')

const keyRows = [
  ['Escape', ...'1234567890'.split('').map(key => `Digit${key}`), 'Minus', 'Equal', 'Backspace'],
  ['Tab', ...'QWERTYUIOP'.split('').map(key => `Key${key}`), 'BracketLeft', 'BracketRight', 'Backslash'],
  ['CapsLock', ...'ASDFGHJKL'.split('').map(key => `Key${key}`), 'Semicolon', 'Quote', 'Enter'],
  ['ShiftLeft', ...'ZXCVBNM'.split('').map(key => `Key${key}`), 'Comma', 'Period', 'Slash', 'ShiftRight'],
  ['Space'],
]
const keyNames = {
  Escape: 'Esc', Minus: '−', Equal: '=', Backspace: '⌫', Tab: 'Tab',
  BracketLeft: '[', BracketRight: ']', Backslash: '\\', CapsLock: 'Caps',
  Semicolon: ';', Quote: "'", Enter: 'Enter', ShiftLeft: 'Shift', ShiftRight: 'Shift',
  Space: '空格', Comma: ',', Period: '.', Slash: '/',
}
const keyActions = {
  Escape: ['emergency-stop', live ? '停止移动' : '即停', 'gripper', 'StopMove()'],
  Digit1: ['stand-up', '站起', 'workflow', 'StandUp()'],
  Digit2: ['stand-down', '趴下', 'workflow', 'StandDown()'],
  KeyN: ['sit', '坐下', 'workflow', 'Sit(True)'],
  KeyM: ['exit-sit', '退出坐姿', 'workflow', 'Sit(False)'],
  Digit3: ['balance-stand', '平衡站立', 'workflow', 'BalanceStand()'],
  Digit4: ['recovery-stand', '恢复站立', 'workflow', 'RecoveryStand()'],
  Digit5: ['damp', '阻尼', 'gripper', 'Damp()'],
  Digit6: ['gait-walk', '普通步态', 'workflow', 'SwitchGait()'],
  Digit7: ['gait-run', '跑步步态', 'workflow', 'SwitchGait()'],
  Digit8: ['gait-climb', '攀爬步态', 'workflow', 'SwitchGait()'],
  Digit9: ['speed-low', live ? '设备低速' : '低速档', 'workflow', 'SpeedLevel()'],
  Digit0: ['speed-high', live ? '设备高速' : '高速档', 'workflow', 'SpeedLevel()'],
  KeyW: ['forward', '前进', 'translation', 'Move()'],
  KeyS: ['back', '后退', 'translation', 'Move()'],
  KeyA: ['left', '左移', 'translation', 'Move()'],
  KeyD: ['right', '右移', 'translation', 'Move()'],
  KeyZ: ['turn-left', '左转', 'translation', 'Move()'],
  KeyC: ['turn-right', '右转', 'translation', 'Move()'],
  KeyQ: ['raise-body', '高 34 cm', 'rotation', 'BodyHeight(0.34)'],
  KeyE: ['lower-body', '高 30 cm', 'rotation', 'BodyHeight(0.30)'],
  KeyR: ['body-reset', '机身复位', 'rotation', 'BalanceStand()'],
  KeyJ: ['pitch-up', '抬头', 'rotation', 'Euler()'],
  KeyL: ['pitch-down', '低头', 'rotation', 'Euler()'],
  KeyU: ['yaw-left', '机身左摆', 'rotation', 'Euler()'],
  KeyO: ['yaw-right', '机身右摆', 'rotation', 'Euler()'],
  Space: ['stop', '停止移动', 'gripper', 'StopMove()'],
}
if (!live) Object.assign(keyActions, {
  KeyT: ['body-forward', '机身前移', 'rotation', 'BodyPosition()'],
  KeyG: ['body-back', '机身后移', 'rotation', 'BodyPosition()'],
  KeyF: ['body-left', '机身左移', 'rotation', 'BodyPosition()'],
  KeyH: ['body-right', '机身右移', 'rotation', 'BodyPosition()'],
  KeyI: ['roll-left', '左横滚', 'rotation', 'Euler()'],
  KeyK: ['roll-right', '右横滚', 'rotation', 'Euler()'],
})
const jogAxes = [['forward', 'back'], ['left', 'right'], ['turn-left', 'turn-right']]
const jogCommands = new Set(jogAxes.flat())
const attitudeAxes = [['pitch-up', 'pitch-down'], ['yaw-left', 'yaw-right']]
const attitudeCommands = new Set(attitudeAxes.flat())
const postureNames = {
  0: '阻尼', 1: '趴下', 2: '站立', 3: '普通步态', 4: '跑步步态', 5: '攀爬步态',
  6: '左倾步态', 7: '右倾步态', 8: '前腿倒立', 9: '后腿站立', 10: '前空翻', 11: '后空翻',
  12: '恢复站立', 13: '机身高度控制', 14: '机身平移', 15: '机身姿态控制',
  16: '拜年', 17: '比心', 18: '开心', 19: '舞蹈一', 20: '舞蹈二', 21: '握手',
  22: '伸懒腰', 23: '坐姿', 24: '向前跳', 25: '俯卧撑', 26: '原地上跳',
}
const keys = new Map()
const keyButton = code => keys.get(code)?.button
const poseKeys = new Map([['KeyW','KeyJ'], ['KeyS','KeyL'], ['KeyA','KeyU'], ['KeyD','KeyO']])
let poseMode = false
let modeKey
function child(parent, tag, className = '', text = '') {
  const node = document.createElement(tag)
  node.className = className
  node.textContent = text
  parent.append(node)
  return node
}

// One key record owns its physical slot and the button that moves between views.
for (const row of keyRows) {
  const line = child(keyboardMain, 'div', row.includes('Space') ? 'keyboard-row space-row' : 'keyboard-row')
  for (const code of row) {
    const slot = child(line, 'div', 'keyboard-slot')
    const mode = live && code === 'KeyV'
    const action = keyActions[code]
    const label = keyNames[code] || code.replace(/^(Key|Digit)/, '')
    const button = child(slot, action || mode ? 'button' : 'span', 'keyboard-key')
    slot.dataset.code = button.dataset.code = code
    const cap = child(button, 'kbd', '', label)
    if (!mode && !action) {
      button.setAttribute('aria-hidden', 'true')
      continue
    }
    button.type = 'button'
    if (mode) {
      button.classList.add('rotation')
      button.setAttribute('aria-label', 'V：切换 WASD 模式')
      child(button, 'small', '', '切换模式')
      button.onclick = () => changeMode(!poseMode)
      modeKey = button
      continue
    }
    const [command, name, group, sdk] = action
    button.disabled = true
    button.classList.add(group)
    Object.assign(button.dataset, {command, sdk})
    button.setAttribute('aria-label', label + '：' + name)
    button.setAttribute('aria-pressed', 'false')
    if (!dashboard) button.title = sdk
    keys.set(code, {button, slot, cap, hint: child(button, 'small', '', name)})
  }
}

const buttons = new Set([...keys.values()].map(key => key.button))
for (const button of controlArea.querySelectorAll('.stop-button')) buttons.add(button)
const viewSwitch = document.getElementById('layout-switch')
const groupedPanel = document.getElementById('action-groups')
const groupView = document.getElementById('group-view')
const keyboardView = document.getElementById('keyboard-view')

// Reuse the actual key elements so both views share focus, state and listeners.
function setupLayouts() {
  const keyboard = keyboardMain.closest('.keyboard-scroll')
  const toolbar = controlArea.querySelector('.keyboard-toolbar')
  const paths = {
    KeyW: 'M12 20V4M5 11l7-7 7 7', KeyS: 'M12 4v16M5 13l7 7 7-7',
    KeyA: 'M20 12H4m7-7-7 7 7 7', KeyD: 'M4 12h16m-7-7 7 7-7 7',
    KeyZ: 'M4 5v6h6M4 11a8 8 0 1 1 2 7', KeyC: 'M20 5v6h-6m6 0a8 8 0 1 0-2 7',
  }
  const grids = groupedPanel.querySelectorAll('[data-keys]')
  for (const [code, d] of Object.entries(paths)) {
    keyButton(code).insertAdjacentHTML('afterbegin',
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + d + '"/></svg>')
  }
  function selectLayout(grouped) {
    // Keep the same buttons and their pointer handlers when WASD changes roles.
    for (const {button, slot} of keys.values()) slot.append(button)
    if (grouped) {
      for (const grid of grids) {
        const keys = poseMode ? grid.dataset.poseKeys ?? grid.dataset.keys : grid.dataset.keys
        if (keys) for (const code of keys.split(' ')) grid.append(keyButton(code))
      }
    } else if (poseMode) {
      for (const [code, alias] of poseKeys) keys.get(code).slot.append(keyButton(alias))
    }
    groupedPanel.hidden = !grouped
    keyboard.hidden = toolbar.hidden = grouped
    groupView.setAttribute('aria-pressed', String(grouped))
    keyboardView.setAttribute('aria-pressed', String(!grouped))
  }
  groupView.onclick = () => selectLayout(true)
  keyboardView.onclick = () => selectLayout(false)
  selectLayout(true)
  viewSwitch.hidden = false
  return () => selectLayout(!groupedPanel.hidden)
}
const refreshLayout = live && groupedPanel?.dataset.layout ? setupLayouts() : null
const HOLD_DELAY_MS = live ? 90 : 160
const RENEW_INTERVAL_MS = live ? 90 : 120
const TAP_SETTLE_MS = 330
let state = null
let allowed = new Set()
let busy = ''
let stoppingImmediately = false
let motion = null
let attitude = null
const pointers = new Map()
let noticeTimer
let tokenCounter = 0
const drivePanel = live && document.getElementById('drive-speed')
const profileButtons = []
// A running older server accepts only the original fine ramp.
let poseProfile = {step:1, limit:8, interval:70}
let driveProfile = 'fine'
let wasConnected = false
const walkModeButton = document.getElementById('mode-walk')
const poseModeButton = document.getElementById('mode-pose')
const modeToggle = document.getElementById('mode-toggle')

function setPoseMode(next) {
  if (poseMode === next) return
  poseMode = next
  controlArea.dataset.mode = next ? 'pose' : 'walk'
  walkModeButton.setAttribute('aria-pressed', String(!next))
  poseModeButton.setAttribute('aria-pressed', String(next))
  document.getElementById('pose-mapping').hidden = !next
  document.getElementById('pose-picker').hidden = !next || !resetPose
  document.getElementById('direction-title').textContent = next ? '机身调节' : '移动与控制'
  for (const [code, alias] of poseKeys) {
    const label = (next ? code : alias).slice(3)
    keyButton(code).hidden = next
    keys.get(alias).cap.textContent = label
    keys.get(alias).slot.dataset.alias = alias.slice(3)
    keyButton(alias).setAttribute('aria-label', label + '：' + keyActions[alias][1])
  }
  refreshLayout?.()
}

function needsBodyReset() {
  return live.enabled && [13, 15].includes(state?.fsm_id)
}

function changeMode(next) {
  if (modeToggle.disabled || pointers.size || next === poseMode) return
  controlArea.focus({preventScroll:true})
  if (!next && needsBodyReset()) return executeCommand(keyButton('KeyR'))
  setPoseMode(next)
  render()
}

if (live) {
  walkModeButton.onclick = () => changeMode(false)
  poseModeButton.onclick = () => changeMode(true)
  modeToggle.onclick = () => changeMode(!poseMode)
}

function bindProfile(prefix, data, initial, blocked, update) {
  const profiles = JSON.parse(data || '{}')
  const options = Object.keys(profiles).map(name => [name, document.getElementById(prefix + '-' + name)])
  if (!options.length) return null
  let selected
  function select(name) {
    selected = name
    for (const [key, button] of options) button.setAttribute('aria-pressed', String(key === name))
    update(name, profiles[name])
  }
  for (const [name, button] of options) {
    profileButtons.push(button)
    button.onclick = () => {
      if (button.disabled || pointers.size || blocked()) return
      select(name)
      controlArea.focus({preventScroll:true})
    }
  }
  select(initial)
  return () => { if (selected !== initial) select(initial) }
}

const resetPose = bindProfile('pose', drivePanel?.dataset.poses, 'normal',
  () => !poseMode || attitude, (_, profile) => {
    poseProfile = profile
    const degrees = (profile.limit / 100 * 180 / Math.PI).toFixed(1)
    document.getElementById('pose-limit').textContent = '每轴 ±' + degrees + '°'
  })
const resetSpeed = bindProfile('drive', drivePanel?.dataset.speeds, 'fine',
  () => motion, (name, [vx, vy, yaw]) => {
    driveProfile = name
    drivePanel.hidden = false
    document.getElementById('drive-vx').textContent = vx.toFixed(2)
    document.getElementById('drive-vy').textContent = vy.toFixed(2)
    document.getElementById('drive-yaw').textContent = (yaw * 180 / Math.PI).toFixed(1)
  })
function resetDriveSpeed() {
  resetSpeed?.()
  resetPose?.()
}

const shortcuts = live && window.as2Shortcuts?.({live, request, showNotice, postureNames, render})
const stickControl = live && window.bindDriveSticks?.({
  set: setStickDirections,
  pose: () => poseMode,
  ready: () => live.enabled && !live.stopping && !live.retrying && !live.seatOnly &&
    !busy && !stoppingImmediately && !shortcuts?.pending && !shortcuts?.editing &&
    !pointers.size && (!motion || motion.stick) && (!attitude || attitude.stick),
})

function escapeAction() {
  if (!live?.escape || !live.connected || live.stopping || live.paused || live.retrying || motion) {
    return {kind: 'stop', label: '停止移动'}
  }
  if (live.escape.kind === 'exit' && (!live.enabled || busy || shortcuts?.pending)) {
    return {kind: 'lock', label: live.enabled ? '锁定控制' : '控制已锁定'}
  }
  return live.escape
}

function render() {
  connection.textContent = state ? '已连接' : busy ? '查询中' : '未连接'
  connection.dataset.state = state ? 'online' : busy ? '' : 'offline'
  const pose = state && (postureNames[state.fsm_id] || state.fsm_name)
  if (live && state?.fsm_id === 23) {
    const labels = {entering:'坐下中', held:'坐姿', idle:'坐姿', exiting:'已请求退出坐姿', unverified:'坐姿 · 待核实'}
    posture.textContent = labels[state.sit_phase] || (state.process_state ? '坐姿 · 待核实' : pose)
  } else {
    posture.textContent = state ? pose + (state.process_state ? ' · 进行中' : '') : '—'
  }
  postureHint.hidden = dashboard || !(Number(state?.fsm_id) === 2 && allowed.has('balance-stand'))
  refresh.disabled = Boolean(busy || motion || stoppingImmediately)
  emergencyStop.setAttribute('aria-busy', String(stoppingImmediately))
  if (live) {
    connection.textContent = live.retrying ? '正在重试' : !live.connected ? '未连接'
      : live.paused ? '已连接 · 动作暂停' : live.enabled ? (live.seatOnly ? '仅限退出坐姿' : '控制已启用') : '已连接 · 已锁定'
    connection.dataset.state = live.retrying ? '' : live.connected ? 'online' : 'offline'
    const action = escapeAction()
    const esc = keyButton('Escape')
    document.getElementById('escape-label').textContent = keys.get('Escape').hint.textContent = action.label
    esc.setAttribute('aria-label', 'Esc：' + action.label)
    esc.dataset.sdk = emergencyStop.title = action.sdk || (action.kind === 'stop' ? 'StopMove()' : '保持姿态，锁定控制')
    emergencyStop.dataset.kind = esc.dataset.kind = action.kind
    emergencyStop.disabled = !live.connected || (action.kind === 'lock' && !live.enabled)
    live.render()
    if (wasConnected && !live.connected) {
      resetDriveSpeed()
      setPoseMode(false)
    }
    wasConnected = live.connected
    const inputBusy = Boolean(motion || attitude || busy || stoppingImmediately)
    const layoutLocked = inputBusy || Boolean(shortcuts?.pending)
    const speedLocked = layoutLocked || Boolean(live.stopping || live.paused || live.retrying)
    const resetOnExit = poseMode && needsBodyReset()
    const walkLabel = resetOnExit ? '复位后切回行走' : '行走'
    if (walkModeButton.textContent !== walkLabel) walkModeButton.textContent = walkLabel
    walkModeButton.disabled = poseModeButton.disabled = modeToggle.disabled = modeKey.disabled = speedLocked ||
      Boolean(live.runningKey || live.seatOnly || (resetOnExit && !allowed.has('body-reset')))
    for (const button of profileButtons) {
      if (button.disabled !== speedLocked) button.disabled = speedLocked
    }
    groupView.disabled = keyboardView.disabled = layoutLocked
    shortcuts?.update(state, inputBusy || Boolean(live.stopping))
    stickControl?.update()
  }
  const steering = canSteer()
  const held = new Set(motion && !motion.stopping ? motion.inputs.values() : [])
  if (attitude) for (const button of attitude.inputs.values()) held.add(button)
  for (const button of buttons) {
    const command = button.dataset.command
    const isActive = held.has(button)
    const canJoin = steering && jogCommands.has(command)
    let disabled = command !== 'emergency-stop'
      && (stoppingImmediately || shortcuts?.pending || (motion ? command !== 'stop' && !isActive && !canJoin : Boolean(busy)))
    if (live) {
      if (button.dataset.sdk && button.title !== button.dataset.sdk) button.title = button.dataset.sdk
      if (command === 'emergency-stop') disabled = emergencyStop.disabled
      else if (command === 'stop') disabled = !live.connected
      else if (poseMode && jogCommands.has(command)) disabled = true
      else if (attitude && (attitude.reset || (!attitudeCommands.has(command) && command !== 'body-reset'))) disabled = true
      else if (command === 'exit-sit' && live.escape?.mode === 23 && (live.seatOnly || state?.process_state))
        disabled = escapeAction().kind !== 'exit' || stoppingImmediately
      else if (!live.enabled || live.stopping || (!isActive && !canJoin && !allowed.has(command))) disabled = true
    }
    if (button.disabled !== Boolean(disabled)) button.disabled = Boolean(disabled)
    const pressed = isActive || busy === command
    button.classList.toggle('pressed', pressed)
    if (button.classList.contains('keyboard-key')) button.setAttribute('aria-pressed', String(pressed))
  }
}

function showNotice(message) {
  clearTimeout(noticeTimer)
  notice.textContent = message
  noticeTimer = setTimeout(() => { notice.textContent = '' }, 7000)
}

async function request(path, options, timeout = 12000) {
  if (live) {
    path = '/live' + path
    options = { ...options, headers: { ...options?.headers, ...live.headers() } }
  }
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  try {
    const response = await fetch(path, { cache: 'no-store', signal: controller.signal, ...options })
    return { response, result: await response.json() }
  } finally {
    clearTimeout(timer)
  }
}

function applyResult(result) {
  state = result.state || null
  allowed = new Set(result.allowed || [])
}

function refreshState() {
  if (live) return live.poll()
  if (!busy && !motion && !stoppingImmediately) return runCommand('status')
}

async function executeCommand(button) {
  const command = button.dataset.command
  if (live && command === 'stop') return stopWalking()
  if (command === 'emergency-stop') return handleEscape()
  if (attitude && command === 'body-reset' && !button.disabled) {
    attitude.reset = true
    return centerAttitude()
  }
  if (command === 'exit-sit' && live?.escape?.mode === 23 && (live.seatOnly || state?.process_state))
    return handleEscape()
  if (command === 'stop') {
    if (pointers.size || motion) cancelInput()
    if (motion) return
  }
  if (busy || motion || button.disabled) return
  return runCommand(command)
}

// render() derives both pressed and disabled state from the pending command.
async function runCommand(command) {
  const status = command === 'status'
  const unavailable = '无法读取机械狗状态。'
  busy = command
  render()
  try {
    const { response, result } = status ? await request('/api/status')
      : await request('/api/command/' + command, { method: 'POST' })
    if (!live) applyResult(result)
    if (!response.ok) showNotice(result.error || (status ? unavailable : '指令未完成。'))
    else if (status) return
    else if (result.confirmed) {
      if (live?.enabled && command === 'body-reset') setPoseMode(false)
      if (!dashboard) showNotice('已回读确认动作结果。')
    }
    else if (command === 'body-reset' && poseMode) showNotice('机身复位未确认，WASD 仍为姿态模式。')
    else if (!live && result.acknowledged) showNotice('SDK 已接受指令。')
  } catch {
    applyResult({})
    showNotice(status ? unavailable : '未能确认指令结果，请刷新状态。')
  } finally {
    busy = ''
    if (live) live.poll()
    render()
  }
}

function postJSON(path, data, timeout, keepalive = false) {
  return request(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data), keepalive,
  }, timeout)
}

function jogRequest(active, phase) {
  if (phase === 'steer') {
    const {token, revision, command} = active
    return postJSON('/steer', {token, revision, direction: command}, 400)
  }
  const direction = phase === 'stop' && active.command.includes('+') ? 'stop' : active.command
  const body = {phase, token: active.token}
  if (live && (phase === 'start' || phase === 'tap')) body.profile = active.profile
  return postJSON('/api/jog/' + direction, body, 2000, phase === 'stop')
}

function finishMotion(active) {
  clearTimeout(active.timer)
  if (motion !== active) return
  motion = null
  render()
  if (!document.hidden) refreshState()
}

function stopMotion(active) {
  if (!active || active.stopping) return
  if (active.stick) stickControl?.cancel()
  active.stopping = true
  clearPointers()
  clearTimeout(active.timer)
  render()
  jogRequest(active, 'stop').then(({ response, result }) => {
    if (live && (result.stop_pending || !response.ok)) live.trackStop()
    else if (live && result.acknowledged && motion === active && live.enabled && !live.stopping) {
      // A poll during a jog only allowed "stop". Use the acknowledged
      // release to restore direction keys without waiting for the next poll.
      for (const name of result.allowed || []) if (jogCommands.has(name)) allowed.add(name)
    }
    if (!response.ok) showNotice(result.error || '停止指令未确认，请检查机械狗。')
  }).catch(() => {
    if (live) live.trackStop()
    showNotice('停止指令未确认，请检查机械狗。')
  }).finally(() => finishMotion(active))
}

async function sendJog(active, phase) {
  if (motion !== active || active.stopping || active.sending) return
  active.sending = true
  const revision = active.revision
  const started = performance.now()
  try {
    const { response, result } = await jogRequest(active, phase)
    active.sending = false
    if (active.stopping || motion !== active) return
    if (!response.ok) {
      showNotice(result.error || '移动指令未确认。')
      stopMotion(active)
      return
    }
    // While the start or a renewal was in flight, keep only the latest
    // combination. Releasing the last input bypasses this path.
    if (active.revision !== revision) return sendJog(active, 'steer')
    const elapsed = performance.now() - started
    active.timer = phase === 'tap'
      ? setTimeout(() => finishMotion(active), TAP_SETTLE_MS)
      : setTimeout(() => sendJog(active, 'renew'), Math.max(0, RENEW_INTERVAL_MS - elapsed))
  } catch {
    if (active.stopping || motion !== active) return
    showNotice('移动指令未确认，请刷新状态。')
    stopMotion(active)
  }
}

function beginMotion(button, phase, source, stickInputs = null) {
  if (button.disabled || busy || document.hidden || !document.hasFocus()) return
  if (motion) {
    if (motion.stick || phase !== 'start' || !canSteer() || motion.inputs.has(source)) return
    motion.inputs.set(source, button)
    updateDirection(motion)
    return
  }
  motion = {
    inputs: stickInputs || new Map([[source, button]]), stick: Boolean(stickInputs),
    command: stickInputs ? combinedDirection(stickInputs, jogAxes) : button.dataset.command, held: phase === 'start',
    profile: driveProfile,
    revision: 0, sending: false,
    token: `${Date.now().toString(36)}-${++tokenCounter}-${Math.random().toString(36).slice(2)}`,
    stopping: false,
  }
  render()
  sendJog(motion, phase)
}

function canSteer() {
  return live?.enabled && motion?.held && !motion.stopping && !live.stopping && !live.retrying
    && !busy && !stoppingImmediately && !shortcuts?.pending
    && state && !state.process_state && [3, 4, 5].includes(state.fsm_id)
}

function releaseDirection(source) {
  if (!motion || motion.stopping || !motion.inputs.delete(source)) return
  if (!motion.inputs.size || !canSteer()) return stopMotion(motion)
  updateDirection(motion)
}

function combinedDirection(inputs, axes) {
  const held = new Set(Array.from(inputs.values(), button => button.dataset.command))
  if (axes.some(axis => axis.every(name => held.has(name)))) return null
  return axes.flat().filter(name => held.has(name)).join('+')
}

function updateDirection(active) {
  const direction = combinedDirection(active.inputs, jogAxes)
  if (!direction) {
    showNotice('方向相反，已请求停止。请松开后重新按键。')
    return stopMotion(active)
  }
  if (direction === active.command) return
  clearTimeout(active.timer)
  active.command = direction
  active.revision++
  render()
  sendJog(active, 'steer')
}

function pressAttitude(button, source, stickInputs = null) {
  if (!live.enabled || button.disabled || busy || motion || document.hidden || !document.hasFocus()) return
  if (attitude?.stick && !stickInputs) return
  if (!attitude && !allowed.has('euler-neutral')) {
    showNotice('当前无法使用姿态回正，请确认已更新控制台。')
    return
  }
  if (!attitude) attitude = {inputs: new Map(), levels: [0, 0], profile: poseProfile, sending: false, reset: false}
  if (attitude.reset || attitude.inputs.has(source)) return
  if (stickInputs) {
    attitude.stick = true
    attitude.inputs = stickInputs
  } else attitude.inputs.set(source, button)
  if (combinedDirection(attitude.inputs, attitudeAxes) === null) {
    showNotice('姿态方向相反，已取消组合并请求回正。')
    return centerAttitude()
  }
  syncAttitude(attitude)
}

function releaseAttitude(source) {
  if (attitude?.inputs.delete(source)) syncAttitude(attitude)
}

// Replace all axes together. Stick samples cannot start a second jog or take
// ownership of a held keyboard/pointer command.
function setStickDirections(codes) {
  if (!codes.length) {
    if (motion?.stick) stopMotion(motion)
    if (attitude?.stick) centerAttitude()
    return true
  }
  const inputs = new Map(codes.map(code => ['axis-'+code, keyButton(code)]))
  if ([...inputs.values()].some(button => !button || button.disabled)) return false
  const first = inputs.values().next().value
  if (poseMode) {
    if (motion || (attitude && (!attitude.stick || attitude.reset))) return false
    pressAttitude(first, 'stick', inputs)
    return Boolean(attitude?.stick)
  }
  if (attitude || (motion && (!motion.stick || !canSteer()))) return false
  if (motion) {
    motion.inputs = inputs
    updateDirection(motion)
  } else beginMotion(first, 'start', 'stick', inputs)
  return Boolean(motion?.stick && !motion.stopping)
}

function centerAttitude() {
  if (!attitude) return
  attitude.inputs.clear()
  syncAttitude(attitude)
}

async function syncAttitude(active, advance = false) {
  if (attitude !== active) return
  clearTimeout(active.timer)
  if (!advance) render()
  if (active.sending) return
  if (!live.enabled || live.stopping || live.retrying || document.hidden || !document.hasFocus())
    return cancelInput()
  if (active.reset) {
    attitude = null
    render()
    const reset = keyButton('KeyR')
    if (reset.disabled) return showNotice('暂时无法退出姿态，请待状态恢复后按 R。')
    return executeCommand(reset)
  }
  const held = new Set(Array.from(active.inputs.values(), button => button.dataset.command))
  const {step, limit, interval} = active.profile
  // The signs follow the AS2 Euler convention. A new axis starts at one
  // step without accelerating the other. Release always requests zero.
  const levels = attitudeAxes.map(([first, second], i) => {
    const sign = held.has(first) ? 1 : held.has(second) ? -1 : 0
    const direction = i === 0 ? -sign : sign
    if (!direction) return 0
    const previous = active.levels[i]
    if (Math.sign(previous) !== direction) return direction * step
    return direction * Math.min(limit, Math.abs(previous) + (advance ? step : 0))
  })
  if (levels.every((level, i) => level === active.levels[i])) {
    if (!active.inputs.size) {
      attitude = null
      render()
      live.poll()
    } else if (levels.some(level => level && Math.abs(level) < limit)) {
      // Schedule only after acknowledgement. Never catch up missed ticks.
      active.timer = setTimeout(() => syncAttitude(active, true),
        Math.max(0, active.nextAt - performance.now()))
    }
    return
  }
  active.sending = true
  active.nextAt = performance.now() + interval
  try {
    const {response, result} = await postJSON('/attitude', {pitch: levels[0], yaw: levels[1]}, 1200)
    if (attitude !== active) return
    if (!response.ok || !result.acknowledged) throw Error(result.error || '姿态指令未确认')
    active.levels = levels
    active.sending = false
    syncAttitude(active)
  } catch (error) {
    if (attitude !== active) return
    if (active.stick) stickControl?.cancel()
    attitude = null
    showNotice((error.message || '姿态指令未确认') + '，请检查姿态，必要时按 R 复位。')
    render()
    live.poll()
  }
}

function clearPointers() {
  for (const pending of pointers.values()) clearTimeout(pending.timer)
  pointers.clear()
}

function cancelInput() {
  stickControl?.cancel()
  shortcuts?.cancel()
  if (attitude) {
    clearTimeout(attitude.timer)
    attitude = null
    render()
  }
  clearPointers()
  stopMotion(motion)
}

function stopWalking() {
  stickControl?.cancel()
  if (attitude) return centerAttitude()
  if (motion) return cancelInput()
  if (live.escape && live.escape.kind !== 'stop' && !live.stopping && ![6,7,8,9].includes(state?.fsm_id)) {
    cancelInput()
    showNotice(state?.fsm_id === 23 ? '空格只停止行走，退出坐姿请用 Esc 或 M。' : '当前没有行走指令，保持原姿态。')
    return
  }
  return stopImmediately()
}

async function handleEscape() {
  const action = escapeAction()
  if (action.kind === 'stop') return stopImmediately()
  if (!live.enabled || stoppingImmediately) return
  cancelInput()
  if (action.kind === 'lock') {
    live.lock()
    showNotice('控制已锁定，未切换姿态。正在执行的动作可能继续。')
    return
  }
  if (document.hidden || !document.hasFocus()) return
  const limited = live.seatOnly
  stoppingImmediately = true
  render()
  try {
    const {response, result} = await postJSON('/escape', {mode: action.mode, version: action.version}, 6500)
    if (limited && result.acknowledged) live.lock()
    if (!response.ok || !result.acknowledged) showNotice(result.error || '退出动作未确认，请核对实际姿态。')
  } catch {
    showNotice('退出动作未确认，请核对实际姿态。')
  } finally {
    stoppingImmediately = false
    refreshState()
  }
}

async function stopImmediately() {
  if (stoppingImmediately || (live && !live.connected)) return
  stoppingImmediately = true
  // Retire the page's jog token as well, including a start still in flight.
  cancelInput()
  render()
  try {
    const { response, result } = await request('/api/command/stop', { method: 'POST', keepalive: true }, 2000)
    if (live && response.ok && result.stop_pending) {
      live.trackStop()
    } else if (!response.ok || !result.acknowledged) {
      showNotice(result.error || '停止指令未确认，请检查机械狗。')
    }
  } catch {
    showNotice('停止指令未确认，请检查机械狗。')
  } finally {
    stoppingImmediately = false
    render()
    if (!document.hidden) refreshState()
  }
}

function bindMotionButton(button) {
  const pose = live && attitudeCommands.has(button.dataset.command)
  if (!pose && !jogCommands.has(button.dataset.command)) {
    button.addEventListener('click', () => executeCommand(button))
    return
  }
  button.addEventListener('pointerdown', ({button: mouse, pointerId: id, isPrimary}) => {
    if (mouse !== 0 || button.disabled) return
    if (!pose && (busy || motion?.stick || (motion && !canSteer()) ||
        (!live && (!isPrimary || pointers.size)) || pointers.has(id))) return
    button.focus({preventScroll:true})
    button.setPointerCapture(id)
    if (pose) return pressAttitude(button, id)
    const pending = {button, held:false}
    pointers.set(id, pending)
    const hold = () => {
      if (pointers.get(id) !== pending) return
      pending.held = true
      beginMotion(button, 'start', id)
    }
    if (motion) hold()
    else pending.timer = setTimeout(hold, HOLD_DELAY_MS)
  })
  button.addEventListener('pointerup', ({pointerId:id}) => {
    if (pose) return releaseAttitude(id)
    const pending = pointers.get(id)
    if (pending?.button !== button) return
    pointers.delete(id)
    clearTimeout(pending.timer)
    if (pending.held) releaseDirection(id)
    else if (!motion && !pointers.size) beginMotion(button, 'tap', null)
  })
  function cancel({pointerId:id}) {
    if (pose) {
      if (attitude?.inputs.get(id) === button) centerAttitude()
    } else if (pointers.get(id)?.button === button) cancelInput()
  }
  button.addEventListener('pointercancel', cancel)
  button.addEventListener('lostpointercapture', cancel)
  button.addEventListener('contextmenu', event => event.preventDefault())
  button.addEventListener('click', event => {
    // Pointer taps are consumed on release. Keep keyboard/assistive clicks.
    if (event.detail || event.pointerType) return
    if (!pose) return beginMotion(button, 'tap', null)
    pressAttitude(button, 'click')
    releaseAttitude('click')
  })
}
for (const button of buttons) bindMotionButton(button)

window.addEventListener('keydown', event => {
  if (document.hidden || !document.hasFocus()) return
  if (live && event.target.closest?.('#live') && event.code !== 'Escape') return
  if (event.code === 'Escape' || event.key === 'Escape') {
    event.preventDefault()
    if (event.repeat) return
    if (shortcuts?.editing) return shortcuts.cancel()
    if (live && escapeAction().kind === 'exit' && (event.isComposing || event.ctrlKey || event.altKey ||
      event.metaKey || event.shiftKey || event.target.closest?.('input,select,textarea,[contenteditable="true"]'))) return
    handleEscape()
    return
  }
  if (shortcuts?.editing) return
  if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey
      || event.target.closest?.('input, select, textarea, [contenteditable]:not([contenteditable="false"])')) return
  if (event.code === 'Space' && (live || motion)) {
    event.preventDefault()
    if (!live) return cancelInput()
    if (!event.repeat && live.connected) stopWalking()
    return
  }
  if (event.code === 'Enter' || (event.code === 'Space' && event.target.closest?.('button'))) return
  if (event.shiftKey && event.code !== 'Space') {
    if (shortcuts?.has(event.code)) {
      event.preventDefault()
      if (!event.repeat) shortcuts.press(event.code)
    }
    return
  }
  if (live && event.code === 'KeyV') {
    event.preventDefault()
    if (!event.repeat) changeMode(!poseMode)
    return
  }
  const button = keyButton(poseMode ? poseKeys.get(event.code) ?? event.code : event.code)
  if (!button) return
  event.preventDefault()
  if (event.repeat) return
  if (button.disabled) {
    if (!poseMode && live?.enabled && !live.stopping && jogCommands.has(button.dataset.command)
        && [13, 14, 15].includes(state?.fsm_id) && !state.process_state)
      showNotice('当前正在调节机身，请先按 R 恢复平衡站立，再按方向键。')
    return
  }
  if (jogCommands.has(button.dataset.command)) beginMotion(button, 'start', event.code)
  else if (live && attitudeCommands.has(button.dataset.command)) pressAttitude(button, event.code)
  else executeCommand(button)
})
window.addEventListener('keyup', event => {
  releaseDirection(event.code)
  releaseAttitude(event.code)
})
controlArea.addEventListener('focusout', event => {
  if (shortcuts?.editing || controlArea.contains(event.relatedTarget)) return
  if (attitude && document.hasFocus() && !document.hidden) {
    if (!attitude.reset) centerAttitude()
    return
  }
  cancelInput()
})
window.addEventListener('blur', cancelInput)
window.addEventListener('pagehide', cancelInput)
document.addEventListener('visibilitychange', () => {
  if (document.hidden) cancelInput()
  else if (!live) refreshState()
})
refresh.addEventListener('click', refreshState)
emergencyStop.addEventListener('click', handleEscape)
if (live) live.start({applyResult, render, cancelInput, resetDriveSpeed, showNotice})
else refreshState()
