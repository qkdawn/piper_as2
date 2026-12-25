import {createVrControl} from './vr-peer.js'
const byId = id => document.getElementById(id)
const canvas = byId('vrPanel'), ctx = canvas.getContext('2d')
if (location.origin==='http://127.0.0.1:8792') {
  document.title='AS2 · 无线驾驶'
  document.querySelector('.vrtools span').textContent='无线驾驶 · 单目前视'
}
const enter = byId('vrEnter'), status = byId('vrStatus'), guide = byId('vrGuide')
let session, texture, hands = '', previous = '', guidePressed = false
const visible = () => session ? session.visibilityState === 'visible' : !document.hidden
const control = createVrControl({
  canInteract: () => Boolean(session && visible()),
  onChange: paint,
})
function toggleGuide() {
  const show = guide.getAttribute('aria-pressed') !== 'true'
  guide.setAttribute('aria-pressed',String(show))
  guide.textContent = show ? '隐藏按键' : '显示按键'
  localStorage.setItem('as2.vrGuide',show?'on':'off')
  paint()
}

function paint() {
  const info = control.telemetry
  const live = info?.connected && visible()
  const age = live && Number.isFinite(info.age_ms) ? info.age_ms : Infinity
  const angles = age < 1000 ? info.rpy_deg : null
  const frame = control.video, show = live && control.videoReady
  const input = control.snapshot()
  const state = !visible() ? '已暂停' : !info ? input.label : !live ? '等待电脑端连接 AS2' : '等待新画面'
  const showGuide = guide.getAttribute('aria-pressed')==='true'
  const dual = control.layout==='dual'
  const key = JSON.stringify([live, state, show ? control.imageAt : null, angles, hands, showGuide, dual,
    Math.round(age / 100), live && info.mode,input.enabled,input.label])
  if (previous === key) return
  previous = key
  function label(text,x,y,size=28,color='#ebf4ff',align='left') {
    ctx.font = '500 ' + size + 'px system-ui'
    ctx.textAlign = align
    ctx.fillStyle = color
    ctx.fillText(text,x,y,align==='right'?455:align==='center'?1360:1440-x)
  }
  ctx.fillStyle = '#0c1c31'
  ctx.fillRect(0,0,1440,900)
  ctx.fillStyle = '#071322'
  ctx.fillRect(0,78,1440,700)
  if (show) {
    const width = frame.videoWidth || frame.width, height = frame.videoHeight || frame.height
    const scale = Math.min(1440/width,700/height)
    const w = width*scale, h = height*scale
    ctx.drawImage(frame,720-w/2,428-h/2,w,h)
  } else {
    ctx.strokeStyle = '#1b3049'
    ctx.lineWidth = 2
    for (const radius of [86,152,220]) {
      ctx.beginPath()
      ctx.arc(720,428,radius,0,Math.PI*2)
      ctx.stroke()
    }
    label(state,720,420,40,'#daebff','center')
    label('AS2   /   单目前视',720,478,24,'#8faac7','center')
  }
  label(dual?'AS2   /   双臂操作':'AS2   /   单臂操作',36,51,30)
  if (session) {
    label(input.label,1400,51,22,input.enabled?'#52e0be':'#ffbf73','right')
  } else label(live ? '已连接' : info ? '电脑已连接' : '离线',1400,51,28,live?'#52e0be':'#ffbf73','right')
  label(hands || '手柄输入仅在头显内显示',720,50,24,'#a9c1e0','center')
  ;['横滚','俯仰','偏航'].forEach((name,i)=>{
    const x = 36 + i*258
    label(name,x,820,23,'#91afcf')
    label(Number.isFinite(angles?.[i]) ? angles[i].toFixed(1)+'°' : '—',x,868,34)
  })
  label('运动模式',820,820,23,'#91afcf')
  label(age < 1000 && info.mode != null ? 'FSM '+info.mode : '—',820,868,32)
  label('运动反馈距今（估算）',1090,820,23,'#91afcf')
  label(Number.isFinite(age) ? Math.round(age)+' ms' : '—',1090,868,32)
  if (showGuide) {
    ctx.save()
    ctx.font = '600 23px system-ui'
    ctx.textAlign = 'center'
    ctx.lineJoin = 'round'
    ctx.lineWidth = 5
    ctx.strokeStyle = 'rgba(0, 0, 0, .78)'
    const labels = dual ? [[175,'左杆 ↕ 前后'],[350,'右杆 ↔ 转向'],[500,'A 起立'],[610,'X 趴下'],
      [755,'Y 恢复站立'],[955,'按左杆 平衡站立'],[1135,'B 制动'],[1280,'按右杆 隐藏']]
      : [[170,'左杆 ↕ 前后'],[332,'↔ 转向'],[456,'X 趴下'],[568,'Y 起立'],
      [734,'侧握+X 平衡站立'],[952,'侧握+Y 恢复站立'],[1140,'扳机制动'],[1290,'按左杆 隐藏']]
    for (const [x,text] of labels) {
      ctx.strokeText(text,x,750)
      ctx.fillStyle = text.endsWith('制动')?'#ffab98':'#fff'
      ctx.fillText(text,x,750)
    }
    ctx.restore()
  }
  if (texture) texture.needsUpdate = true
}

function visibility() {
  // Frames presented behind the system menu cannot authorize a new gesture.
  control.pause()
  if (!visible()) hands=''
  else void control.poll()
  paint()
}
document.addEventListener('visibilitychange',visibility)
window.addEventListener('pagehide',control.pause)
guide.onclick = toggleGuide
if (localStorage.getItem('as2.vrGuide')==='off') toggleGuide()
visibility()
setInterval(()=>{ if (visible()) void control.poll(); paint() },200)

async function initXR() {
  if (!await navigator.xr?.isSessionSupported('immersive-vr')) {
    status.textContent = '当前浏览器可用二维监看。请在支持 WebXR 的头显浏览器进入 VR。'
    return
  }
  const T = await import('/three.module.min.js')
  const renderer = new T.WebGLRenderer({antialias:true})
  renderer.xr.enabled = true
  renderer.xr.setReferenceSpaceType('local')
  const scene = new T.Scene(), eye = new T.PerspectiveCamera()
  scene.background = new T.Color(0x060e18)
  texture = new T.CanvasTexture(canvas)
  texture.colorSpace = T.SRGBColorSpace
  texture.generateMipmaps = false
  texture.minFilter = T.LinearFilter
  const panel = new T.Mesh(new T.PlaneGeometry(3.2,2),new T.MeshBasicMaterial({map:texture}))
  panel.position.z = -2.2
  scene.add(panel)
  enter.disabled = false
  status.textContent = '单臂用左扳机制动，双臂用右手 B 制动。进入 VR 后先松键并将摇杆回中。'
  enter.onclick = async () => {
    enter.disabled = true
    try {
      session = await navigator.xr.requestSession('immersive-vr')
      session.addEventListener('visibilitychange',visibility)
      session.addEventListener('end',()=>{
        renderer.setAnimationLoop(null)
        control.endSession()
        session = null
        hands = ''
        enter.disabled = false
        visibility()
      },{once:true})
      await renderer.xr.setSession(session)
      renderer.setAnimationLoop((time,frame)=>{
        if (!session || !frame) return
        const ref = renderer.xr.getReferenceSpace()
        const dual = control.layout==='dual'
        const sources = Array.from(session.inputSources)
        const find = side=>sources.find(s=>s.handedness===side &&
          s.gamepad?.mapping==='xr-standard' && s.gripSpace && !s.hand)
        const source = find('left'), right = dual ? find('right') : null
        const leftTracked = Boolean(source && ref && frame.getPose(source.gripSpace,ref))
        const rightTracked = Boolean(right && ref && frame.getPose(right.gripSpace,ref))
        const tracked = leftTracked && (!dual || rightTracked)
        const pad = source?.gamepad
        const pressed = Boolean(tracked && (dual?right.gamepad:pad).buttons[3]?.pressed)
        if (visible() && pressed && !guidePressed) toggleGuide()
        guidePressed = pressed
        control.sample({left:pad?.axes,leftButtons:pad?.buttons,tracked,leftTracked,rightTracked,
          right:right?.gamepad.axes,rightButtons:right?.gamepad.buttons})
        hands = !leftTracked ? '左手柄 · 未跟踪' : dual && !rightTracked ? '右手丢失 · 左扳机制动' :
          dual ? '双手柄 · 跟踪中' : '左手柄 · 跟踪中'
        paint()
        renderer.render(scene,eye)
      })
    } catch {
      await session?.end().catch(()=>{})
      enter.disabled = false
      status.textContent = 'VR 会话未启动，请检查头显权限后重试。'
    }
  }
}
initXR().catch(()=>{status.textContent='WebXR 或三维资源不可用，当前使用二维监看。'})
