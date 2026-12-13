import * as T from '/three.module.min.js'
import {dragView,stage} from '/scene.js'
import {loadRig,floor} from '/twin.js'
import {posture} from '/nav/gait.js'

// Pure view: no subscription, polling or controller calls.
export async function init(){
  const source = document.getElementById('rig-source')
  const rig = await loadRig()
  const neutral = posture({truth:[0,0,0], motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
  const {dom,canvas,scene,camera,draw:render} = stage('rig-view',{fov:32,far:12,pixels:1.5})
  const key = new T.DirectionalLight(0xfffbf5,2.1), rim = new T.DirectionalLight(0xdaebff,1.7)
  key.position.set(2,-3,5)
  rim.position.set(-2,3,2)
  const placeFloor = floor(scene)
  scene.add(key,rim,new T.HemisphereLight(0xffffff,0xaabbcc,1.45),rig.root)
  let az = -1, tilt = .33, zoom = 1, last = ''
  function draw(){
    if (!document.hidden) render(positionCamera)
  }
  function positionCamera(){
    const r = 1.63 * zoom * Math.max(1,1.3/camera.aspect)
    camera.position.set(r*Math.cos(az)*Math.cos(tilt),r*Math.sin(az)*Math.cos(tilt),r*Math.sin(tilt)-.1)
    camera.lookAt(0,0,-.1)
  }
  new ResizeObserver(draw).observe(dom)
  document.addEventListener('visibilitychange',draw)
  dragView(canvas,(dx,dy)=>{
    az-=dx*.009
    tilt=T.MathUtils.clamp(tilt+dy*.009,-1.45,1.55)
    draw()
  },delta=>{
    zoom=T.MathUtils.clamp(zoom*Math.exp(delta),.55,2.4)
    draw()
  })
  document.getElementById('rig-reset').onclick = () => {az=-1;tilt=.33;zoom=1;draw()}
  return data => {
    const low = data.lowstate
    const joints = data.connected && low?.fresh && !low.paused ? low.joints_rad : null
    const angles = data.connected && (data.state?.rpy_deg || (low?.fresh && !low.paused && low.rpy_deg))
    const tag = !data.connected ? '模型预览 · 未连接' :
      joints ? (angles ? '机身与关节' : '仅关节') : angles ? '机身姿态 · 关节示意' : '模型预览 · 等待数据'
    const mark = JSON.stringify([tag,angles,joints])
    if (last === mark) return
    last = mark
    source.textContent = tag
    const q = new T.Quaternion()
    if (angles) q.setFromEuler(new T.Euler(...angles.map(T.MathUtils.degToRad),'ZYX'))
    rig.pose([q.w,q.x,q.y,q.z],joints || neutral)
    placeFloor(rig.feet,true)
    draw()
  }
}
