const cameraStatus = document.querySelector('#camera-status')
const cameraFrame = document.querySelector('#camera-frame')
const placeholder = document.querySelector('#camera-placeholder')
const toggle = document.querySelector('#camera-toggle')
let connected = !window.as2Live || window.as2Live.connected
const canvas = cameraFrame.getContext('2d')
const SNAPSHOT_INTERVAL = 220
let videoFps = 15
let paused = false
const pauseKey = 'as2.cameraPaused'
if (window.as2Live) {
  try { paused = window.sessionStorage?.getItem(pauseKey) === '1' } catch {}
}
const RETRY_INTERVAL = 300
const REQUEST_TIMEOUT = 4000
const STALE_AFTER = 550
let request = null
let timer, staleTimer
let leaving = false
let hasReceivedFrame = false

function showStatus(text, state) {
  if (cameraStatus.textContent !== text) cameraStatus.textContent = text
  if (cameraStatus.dataset.state !== state) cameraStatus.dataset.state = state
  if (placeholder) placeholder.hidden = !cameraFrame.hidden
}

function markStale() {
  if (hasReceivedFrame) showStatus('画面停滞', 'stale')
  else showStatus('等待画面', 'offline')
}

async function pollCamera() {
  const current = new AbortController()
  request = current
  const started = performance.now()
  const timeout = setTimeout(() => current.abort(), REQUEST_TIMEOUT)
  let delay = RETRY_INTERVAL
  try {
    const response = await fetch('/api/camera/frame', { cache: 'no-store', signal: current.signal, priority: 'low' })
    if (!response.ok) throw new Error('Frame unavailable')
    if (response.headers.get('Content-Type') !== 'image/jpeg') throw new Error('JPEG unavailable')
    const video = response.headers.get('X-Camera-Source') === 'VideoStream'
    const frame = await createImageBitmap(await response.blob())
    try {
      if (request !== current) return
      if (current.signal.aborted) throw new Error('Frame timed out')
      if (cameraFrame.width !== frame.width || cameraFrame.height !== frame.height) {
        cameraFrame.width = frame.width
        cameraFrame.height = frame.height
      }
      canvas.drawImage(frame, 0, 0)
      if (cameraFrame.hidden) cameraFrame.hidden = false
      hasReceivedFrame = true
      showStatus('实时', 'online')
      clearTimeout(staleTimer)
      staleTimer = setTimeout(markStale, STALE_AFTER)
      const interval = video ? 1000 / videoFps : SNAPSHOT_INTERVAL
      delay = Math.max(0, interval - (performance.now() - started))
    } finally {
      frame.close()
    }
  } catch {
    if (request === current) markStale()
  } finally {
    clearTimeout(timeout)
    if (request === current) {
      request = null
      timer = setTimeout(pollCamera, delay)
    }
  }
}

function syncCamera() {
  clearTimeout(timer)
  clearTimeout(staleTimer)
  request?.abort()
  request = null
  if (toggle && window.as2Live) {
    toggle.hidden = false
    toggle.textContent = connected ? (paused ? '开启视频' : '关闭视频') :
      (paused ? '自动预览已关闭' : '自动预览已开启')
  }
  if (!connected || paused) {
    cameraFrame.hidden = true
    hasReceivedFrame = false
    showStatus(!connected ? '未连接' : '已关闭', '')
    return
  }
  if (hasReceivedFrame) markStale()
  else showStatus('连接中', '')
  if (!leaving && !document.hidden) pollCamera()
}

if (window.as2Live) {
  toggle?.addEventListener('click', () => {
    paused = !paused
    try { window.sessionStorage?.setItem(pauseKey, paused ? '1' : '0') } catch {}
    syncCamera()
  })
  window.as2Camera = {
    setConnected(value, timing) {
      // A feedback gap can lower the rate, but only the viewer turns video off.
      videoFps = value ? (timing?.video_fps_limit || 5) : 15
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
  if (leaving) {
    leaving = false
    syncCamera()
  }
})
syncCamera()
