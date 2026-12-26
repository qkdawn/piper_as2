import {createVrControl} from './vr-peer.js'
import {viewGesture,colors,shell} from './cloud.js'
import {chaseView,mapWidth,mapHeight,sideWidth,sideHeight,atlasWidth,atlasHeight} from './chase.js'

const view=chaseView()
view.preload()
const byId = id => document.getElementById(id)
const canvas = byId('vrPanel'), ctx = canvas.getContext('2d',{alpha:false})
ctx.setTransform(canvas.width/1440,0,0,canvas.height/900,0,0)
if (location.origin==='http://127.0.0.1:8792') {
  document.title='AS2 · 无线驾驶'
  document.querySelector('.vrtools span').textContent='无线驾驶 · 单目前视'
}
const enter = byId('vrEnter'), status = byId('vrStatus'), guide = byId('vrGuide')
const viewButton=byId('vrView'), mapButton=byId('vrMap')
let session, texture, rightEye, rightRevision, hands = '', previous = '', gesture=viewGesture()
const visible = () => session ? session.visibilityState === 'visible' : !document.hidden
const control = createVrControl({
  canInteract: () => Boolean(session && visible()),
  onCloud:view.attach,
  onChange: paint,
})
const liveFront=()=>visible() && control.telemetry?.connected && control.videoReady
function toggleView() {
  view.toggle(liveFront())
  paint()
}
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
  const angles = age < 650 ? info.rpy_deg : null
  const frame = control.video, show = live && control.videoReady
  if (view.requested && !show) view.cancel('等待实时前视')
  view.update(info,!!session)
  const chase=view.canvas, message=view.label
  const input = control.snapshot()
  const state = !visible() ? '已暂停' : !info ? input.label : !live ? '等待电脑端连接 AS2' : '等待新画面'
  const showGuide = guide.getAttribute('aria-pressed')==='true'
  const dual = control.layout==='dual'
  const key = JSON.stringify([live, state, show ? control.imageAt : null, angles, hands, showGuide, dual,
    Math.round(age / 100), live && info.mode,input.enabled,input.label,view.revision,message,chase&&view.joints])
  if (previous === key) return
  previous = key
  if (viewButton.getAttribute('aria-pressed')!==String(view.requested)) {
    viewButton.setAttribute('aria-pressed',String(view.requested))
  }
  const action=view.recovering?'取消重连':view.requested?'返回第一人称':'切至第三人称'
  if (viewButton.textContent!==action) viewButton.textContent=action
  const mode=(location.port==='8792'?'无线驾驶 · ':'')+(chase?(view.nearby?'近景 · 累计点云':'RGB 跟随'):'单目前视')
  const badge=document.querySelector('.vrtools span')
  if (badge.textContent!==mode) badge.textContent=mode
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
    if (chase) {
      // The browser uses the center camera. In XR the main panel carries
      // the left camera and the right eye alone gets the other atlas tile.
      const sx=chase.width/atlasWidth, sy=chase.height/atlasHeight
      ctx.drawImage(chase,0,0,mapWidth*sx,mapHeight*sy,0,132,mapWidth,mapHeight)
      ctx.drawImage(chase,0,mapHeight*sy,sideWidth*sx,sideHeight*sy,820,448,sideWidth,sideHeight)
      const scale=Math.min(620/width,349/height)
      const w=width*scale,h=height*scale
      ctx.drawImage(frame,1130-w/2,252.5-h/2,w,h)
      ctx.fillStyle='rgba(4,15,27,.85)'
      ctx.fillRect(832,90,122,36)
      ctx.fillRect(0,78,mapWidth,54)
      ctx.fillRect(0,672,mapWidth,50)
      label('实时前视',846,116,22,'#8bffdf')
      const risk=view.risk, front=risk?.nearest.front
      const warning=!risk ? (view.legacy?'请刷新电脑驾驶页':'雷达滞后 · 距离未知') :
        risk.conflict?'预测路径有障碍':risk.focus?.level===3?'近处有障碍':
        risk.path.length?'指令预测 '+shell.horizon+' s':view.empty?'近处暂无点云':view.nearby?'':'正前方观察区'
      if (warning) {
        label(warning,18,114,25,!risk?'#ffc779':risk.conflict || risk.focus?.level===3 ? colors[3]:'#c1eaff')
      } else if (view.palette) {
        // Use the voxel ramp directly, without a first-use gradient shader.
        for (let i=0;i<5;i++) {
          ctx.fillStyle=view.palette[i]
          ctx.fillRect(50+21*i,102,20,8)
        }
        label('低',18,114,20)
        label('高',165,114,20)
        label('累计点云 · 机身周围',207,114,20,'#abcbe3')
      }
      label(message,792,114,21,'#abcbe3','right')
      const distance=p=>p?'≈ '+p.d.toFixed(2)+' m':'未知'
      for (const [i,[key,title]] of [['front','前'],['left','左'],['right','右'],['rear','后']].entries()) {
        const p=risk?.nearest[key], x=19+i*198
        label(title,x,705,22,'#bfcee2')
        label(distance(p),x+36,705,24,colors[p?.level||0])
      }
      ctx.fillStyle='rgba(4,15,27,.9)'
      ctx.fillRect(1196,90,231,37)
      label('前方  '+distance(front),1414,116,23,colors[front?.level||0],'right')
      const noteX=front?.pixel!=null && front.pixel%320<180 ? 1094 : 832
      ctx.fillStyle='rgba(4,15,27,.88)'
      ctx.fillRect(noteX,382,334,36)
      label(front?.pixel!=null?'圆环为估算投影 · 注意盲区':'空白区域可能有障碍',noteX+14,408,20,'#ffcf89')
      if (front?.pixel!=null) {
        // A projected return, not an object outline. Keep its center visible.
        const u=1130-w/2+(front.pixel%320+.5)*w/320
        const v=252.5-h/2+(Math.floor(front.pixel/320)+.5)*h/180
        ctx.save()
        ctx.beginPath()
        ctx.rect(1130-w/2,252.5-h/2,w,h)
        ctx.clip()
        ctx.beginPath()
        ctx.arc(u,v,18,0,Math.PI*2)
        ctx.strokeStyle='#101827'
        ctx.lineWidth=7
        ctx.stroke()
        ctx.strokeStyle=colors[front.level]
        ctx.lineWidth=4
        ctx.stroke()
        ctx.restore()
      }
      label('三维姿态',837,480,23)
      label(view.joints,1422,480,21,'#adcce4','right')
    } else {
      const scale=Math.min(1440/width,700/height)
      const w=width*scale,h=height*scale
      ctx.drawImage(frame,720-w/2,428-h/2,w,h)
    }
    if (message && !chase) {
      ctx.fillStyle='rgba(6,17,31,.88)'
      ctx.fillRect(24,98,428,51)
      label(message,40,132,24,'#ffcf87')
    }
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
  label((dual?'双臂':'单臂')+'   /   '+(chase?(view.nearby?'第三人称 · 近景':'第三人称 · RGB'):'第一人称'),36,51,30)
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
    ctx.font = '600 22px system-ui'
    ctx.textAlign = 'center'
    ctx.lineJoin = 'round'
    ctx.lineWidth = 5
    ctx.strokeStyle = 'rgba(0, 0, 0, .78)'
    const labels = dual ? [[175,'左杆 ↕ 前后'],[350,'右杆 ↔ 转向'],[500,'A 起立'],[610,'X 趴下'],
      [755,'Y 恢复站立'],[955,'按左杆 平衡站立'],[1135,'B 制动'],[1290,'短按右杆 隐藏']]
      : [[170,'左杆 ↕ 前后'],[332,'↔ 转向'],[456,'X 趴下'],[568,'Y 起立'],
      [734,'侧握+X 平衡站立'],[952,'侧握+Y 恢复站立'],[1140,'扳机制动'],[1290,'短按左杆 隐藏']]
    labels.push([1280,dual?'长按右杆 切视角':'长按左杆 切视角'])
    for (const [x,text] of labels) {
      const y=text.startsWith('长按')?(chase?741:712):chase?767:750
      ctx.strokeText(text,x,y)
      ctx.fillStyle = text.endsWith('制动')?'#ffab98':'#fff'
      ctx.fillText(text,x,y)
    }
    ctx.restore()
  }
  if (texture) texture.needsUpdate = true
  if (rightEye) {
    rightEye.visible=Boolean(session && show && view.stereo)
    if (rightEye.visible && rightRevision!==view.revision) {
      const map=rightEye.material.map
      map.image=chase
      map.needsUpdate=true
      rightRevision=view.revision
    }
  }
}

function visibility() {
  // Frames presented behind the system menu cannot authorize a new gesture.
  gesture=viewGesture()
  view.cancel()
  control.pause()
  if (!visible()) hands=''
  else void control.poll()
  paint()
}
document.addEventListener('visibilitychange',visibility)
window.addEventListener('pagehide',()=>{view.cancel();control.pause()})
viewButton.onclick=toggleView
mapButton.onclick=()=>{
  view.toggleMap()
  mapButton.setAttribute('aria-pressed',String(view.nearby))
  mapButton.textContent=view.nearby?'近景点云':'RGB 跟随'
  paint()
}
guide.onclick = toggleGuide
if (localStorage.getItem('as2.vrGuide')==='off') toggleGuide()
visibility()
setInterval(()=>{ if (visible()) void control.poll(); view.tick(liveFront()); paint() },200)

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
  const tile=new T.Texture()
  tile.colorSpace=T.SRGBColorSpace
  tile.generateMipmaps=false
  tile.minFilter=T.LinearFilter
  tile.offset.set(mapWidth/atlasWidth,sideHeight/atlasHeight)
  tile.repeat.set(mapWidth/atlasWidth,mapHeight/atlasHeight)
  const unit=3.2/1440
  rightEye=new T.Mesh(new T.PlaneGeometry(mapWidth*unit,mapHeight*unit),
    new T.MeshBasicMaterial({map:tile,depthTest:false,depthWrite:false}))
  rightEye.position.set((mapWidth/2-720)*unit,(450-132-mapHeight/2)*unit,panel.position.z)
  rightEye.layers.set(2)
  rightEye.renderOrder=1
  rightEye.visible=false
  scene.add(rightEye)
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
        control.sample({left:pad?.axes,leftButtons:pad?.buttons,tracked,leftTracked,rightTracked,
          right:right?.gamepad.axes,rightButtons:right?.gamepad.buttons})
        const centered=tracked && [pad.axes[3],dual?right.gamepad.axes[2]:pad.axes[2]].every(v=>Math.abs(v)<.2)
          && ![0,1,4,5].some(i=>pad.buttons[i]?.pressed)
          && (!dual || (!pad.buttons[3]?.pressed && !right.gamepad.buttons[4]?.pressed && !right.gamepad.buttons[5]?.pressed))
        const action=gesture({layout:control.layout,tracked,visible:visible(),pressed,centered},time)
        if (action==='guide') toggleGuide()
        if (action==='view') toggleView()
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
