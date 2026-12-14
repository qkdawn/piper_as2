const cameraStatus = document.querySelector('#camera-status')
const frame = document.querySelector('#camera-frame')
const placeholder = document.querySelector('#camera-placeholder')
const toggle = document.querySelector('#camera-toggle')
let connected = !window.as2Live || window.as2Live.connected
let paused = false, leaving = false
let staleTimer, pollTimer, request, callback
const pauseKey = 'as2.cameraPaused'

function show(text, state = '') {
  cameraStatus.textContent = text
  cameraStatus.dataset.state = state
  if (placeholder) placeholder.hidden = !frame.hidden
}

function stale() {
  if (frame.hidden) show('等待画面', 'offline')
  else show('画面停滞', 'stale')
}

function received() {
  if (frame.hidden || cameraStatus.dataset.state !== 'online') {
    frame.hidden = false
    show('实时', 'online')
  }
  clearTimeout(staleTimer)
  staleTimer = setTimeout(stale, 550)
}

// The standalone DDS camera page still reads JPEG snapshots.
async function snapshot() {
  const current = request = new AbortController()
  const timeout = setTimeout(() => current.abort(), 4000)
  try {
    const response = await fetch('/api/camera/frame', {cache:'no-store', signal:current.signal, priority:'low'})
    if (!response.ok || response.headers.get('Content-Type') !== 'image/jpeg') throw Error()
    const image = await createImageBitmap(await response.blob())
    try {
      if (current.signal.aborted) return
      if (frame.width !== image.width) frame.width = image.width
      if (frame.height !== image.height) frame.height = image.height
      frame.getContext('2d').drawImage(image, 0, 0)
      received()
    } finally {
      image.close()
    }
  } catch {
    if (request === current) stale()
  } finally {
    clearTimeout(timeout)
    if (request === current) pollTimer = setTimeout(snapshot, 220)
  }
}

function attach(stream) {
  if (frame.srcObject === stream) return
  if (callback != null) frame.cancelVideoFrameCallback(callback)
  frame.srcObject = stream
  if (!stream) return
  function next() {
    if (stream !== frame.srcObject) return
    received()
    callback = frame.requestVideoFrameCallback(next)
  }
  if (frame.requestVideoFrameCallback) callback = frame.requestVideoFrameCallback(next)
}

function syncCamera() {
  const active = connected && !paused && !leaving && !document.hidden
  clearTimeout(staleTimer)
  if (window.as2Live) {
    toggle.hidden = false
    toggle.textContent = connected ? (paused ? '开启视频' : '关闭视频') :
      (paused ? '自动预览已关闭' : '自动预览已开启')
    if (connected) window.as2RTC?.video(active)
    attach(active ? window.as2RTC?.stream ?? null : null)
  } else {
    clearTimeout(pollTimer)
    request?.abort()
    request = null
    if (active) snapshot()
  }
  if (!connected || paused) {
    frame.hidden = true
    show(!connected ? '未连接' : '已关闭')
  } else if (frame.hidden) show('连接中')
  else stale()
}

if (window.as2Live) {
  try { paused = window.sessionStorage?.getItem(pauseKey) === '1' } catch {}
  toggle.addEventListener('click', () => {
    paused = !paused
    try { window.sessionStorage?.setItem(pauseKey, paused ? '1' : '0') } catch {}
    syncCamera()
  })
  frame.addEventListener('loadeddata', () => { if (frame.srcObject) received() })
  if (!frame.requestVideoFrameCallback) frame.addEventListener('timeupdate', () => {
    if (frame.srcObject && !frame.paused && frame.readyState >= 2) received()
  })
  window.addEventListener('as2stream', () => {
    if (connected && !paused && !leaving && !document.hidden) attach(window.as2RTC.stream)
  })
  window.as2Camera = {
    setConnected(value) {
      if (value === connected) return
      connected = value
      syncCamera()
    },
  }
}

document.addEventListener('visibilitychange', syncCamera)
window.addEventListener('pagehide', () => {
  leaving = true
  syncCamera()
})
window.addEventListener('pageshow', () => {
  if (!leaving) return
  leaving = false
  syncCamera()
})
syncCamera()
