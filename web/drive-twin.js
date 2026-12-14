import * as T from '/three.module.min.js'
import {createScene} from '/scene.js'
import {loadRig,floor} from '/twin.js'
import {orbit} from '/orbit.js'
import {posture} from '/nav/gait.js'

// Pure view: no subscription, polling or controller calls.
export async function init(){
  const dom = document.getElementById('rig-view')
  const source = document.getElementById('rig-source')
  const rig = await loadRig()
  const neutral = posture({truth:[0,0,0], motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
  const {scene,camera,renderer,canvas,resize} = createScene(dom,{lens:[32,.02,12],ratio:1.5,append:true})
  const key = new T.DirectionalLight(0xfffbf5,2.1), rim = new T.DirectionalLight(0xdaebff,1.7)
  key.position.set(2,-3,5)
  rim.position.set(-2,3,2)
  const placeFloor = floor(scene)
  scene.add(key,rim,new T.HemisphereLight(0xffffff,0xaabbcc,1.45),rig.root)
  const orbitView = orbit(canvas,draw,[-1,.33],[.55,2.4],[-1.45,1.55])
  let last = ''
  function draw(){
    if (document.hidden || !resize()) return
    camera.position.copy(orbitView.eye.position).multiplyScalar(1.63*Math.max(1,1.3/camera.aspect))
    camera.position.z-=.1
    camera.quaternion.copy(orbitView.eye.quaternion)
    renderer.render(scene,camera)
  }
  new ResizeObserver(draw).observe(dom)
  document.addEventListener('visibilitychange',draw)
  document.getElementById('rig-reset').onclick = () => orbitView.reset()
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
