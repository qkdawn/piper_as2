import * as T from 'three'
import {orbit,stage} from '../../../web/sensors/ui/scene.js'
import {loadRig,floor} from '../../../web/sensors/ui/twin.js'
import {posture} from '../../../web/navigation/gait.js'

// Pure view: no subscription, polling or controller calls.
export async function init(signal, source){
  const rig = await loadRig()
  if (signal.aborted) return
  const neutral = posture({truth:[0,0,0], motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
  const {dom,canvas,scene,camera,draw:render,dispose} = stage('rig-view',{fov:32,far:12,pixels:1.5})
  const key = new T.DirectionalLight(0xfffbf5,2.1), rim = new T.DirectionalLight(0xdaebff,1.7)
  key.position.set(2,-3,5)
  rim.position.set(-2,3,2)
  const placeFloor = floor(scene)
  scene.add(key,rim,new T.HemisphereLight(0xffffff,0xaabbcc,1.45),rig.root)
  let last = ''
  const controls = orbit(canvas,draw,{home:[-1,.33,1],tilt:[-1.45,1.55],range:[.55,2.4]})
  function draw(){
    if (!signal.aborted && !document.hidden) render(positionCamera)
  }
  function positionCamera(){
    camera.position.copy(controls.offset(1.63*controls.radius*Math.max(1,1.3/camera.aspect)))
    camera.position.z-=.1
    camera.lookAt(0,0,-.1)
  }
  const observer = new ResizeObserver(draw)
  observer.observe(dom)
  signal.addEventListener('abort', () => {
    observer.disconnect()
    dispose()
  })
  document.addEventListener('visibilitychange',draw,{signal})
  function update(data) {
    const low = data.lowstate
    const joints = data.connected && low?.fresh && !low.paused ? low.joints_rad : null
    const angles = data.connected && (data.state?.rpy_deg || (low?.fresh && !low.paused && low.rpy_deg))
    const tag = !data.connected ? '模型预览 · 未连接' :
      joints ? (angles ? '机身与关节' : '仅关节') : angles ? '机身姿态 · 关节示意' : '模型预览 · 等待数据'
    const mark = JSON.stringify([tag,angles,joints])
    if (last === mark) return
    last = mark
    source.value = tag
    const q = new T.Quaternion()
    if (angles) q.setFromEuler(new T.Euler(...angles.map(T.MathUtils.degToRad),'ZYX'))
    rig.pose([q.w,q.x,q.y,q.z],joints || neutral)
    placeFloor(rig.feet,true)
    draw()
  }
  return {update, reset:() => controls.reset()}
}
