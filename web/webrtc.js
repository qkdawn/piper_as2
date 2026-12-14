'use strict'
const byId = id => document.getElementById(id)
let connected = false
let busy = false

function clearPhoto() {
  byId('photo').hidden = byId('stamp').hidden = true
  byId('photo').width = 0
}

function controls() {
  for (const id of ['target', 'source', 'key', 'check', 'connect']) byId(id).disabled = busy || connected
  byId('refresh').disabled = busy
  for (const id of ['disconnect', 'snapshot']) byId(id).disabled = busy || !connected
}

function render(data) {
  connected = Boolean(data.connected)
  const badge = byId('connection')
  badge.textContent = connected ? '已连接' : '未连接'
  badge.dataset.state = connected ? 'online' : ''
  byId('ip').textContent = data.ip || '—'
  byId('mode').textContent = data.mode ? data.mode + ' · FSM ' + data.fsm : '—'
  byId('time').textContent = connected ? new Date().toLocaleTimeString() : '—'
  byId('message').textContent = data.warning || ''
  if (!connected) clearPhoto()
}

async function request(action, body = {}) {
  if (busy) return
  busy = true
  controls()
  byId('message').textContent = ''
  byId('checked').textContent = action === 'check' ? '正在检测 WebRTC 地址…' : ''
  if (action === 'connect') byId('connection').textContent = '正在连接…'
  if (action === 'snapshot') clearPhoto()
  try {
    if (action === 'connect') return render(await window.as2RTC.connect(body))
    const res = await fetch('/' + action, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body), signal: AbortSignal.timeout(35000),
    })
    if (!res.ok) {
      const data = await res.json()
      throw new Error(data.error || '请求失败，请刷新状态。')
    }
    if (action === 'disconnect') window.as2RTC.close()
    if (action === 'check') {
      const data = await res.json()
      byId('checked').textContent = data.ip + ' 已返回 WebRTC 握手响应，尚未认证。'
      byId('target').value = data.ip
    } else if (action === 'snapshot') {
      const image = await createImageBitmap(await res.blob())
      const photo = byId('photo')
      photo.width = image.width
      photo.height = image.height
      photo.getContext('2d').drawImage(image, 0, 0)
      image.close()
      byId('stamp').textContent = '相机快照 · ' + new Date().toLocaleTimeString()
      photo.hidden = byId('stamp').hidden = false
    } else render(await res.json())
  } catch (error) {
    byId('checked').textContent = ''
    if (action !== 'snapshot' && action !== 'check') {
      render({})
      byId('connection').textContent = '状态待确认'
    }
    byId('message').textContent = error.name === 'TimeoutError'
      ? '请求超时，请稍后刷新状态。' : error.message
  } finally {
    busy = false
    controls()
  }
}

byId('connect-form').onsubmit = event => {
  event.preventDefault()
  const key = byId('key').value
  byId('key').value = ''
  request('connect', {target: byId('target').value, source: byId('source').value, key})
}
for (const id of ['disconnect', 'snapshot']) byId(id).onclick = () => request(id)
byId('refresh').onclick = () => request('status')
byId('check').onclick = () => request('check', {target: byId('target').value, source: byId('source').value})
byId('source').oninput = byId('target').oninput = () => { byId('checked').textContent = byId('message').textContent = '' }

// A local link may prefill a LAN address. It never initiates a connection.
function prefillAddress() {
  if (busy || connected || byId('key').value) return
  const ip = new URLSearchParams(location.hash.slice(1)).get('ip')
  if (!ip || !/^(?:10\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.168\.)/.test(ip)) return
  const parts = ip.split('.')
  if (parts.length !== 4 || parts.some(n => !/^(?:0|[1-9]\d{0,2})$/.test(n) || Number(n) > 255)) return
  byId('target').value = ip
  byId('target').oninput()
}
window.addEventListener('hashchange', prefillAddress)
prefillAddress()
request('status')
