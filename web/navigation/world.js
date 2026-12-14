import * as T from '/three.module.min.js'
import {posture} from './gait.js'
import {dragView,stage} from '/scene.js'
import {loadRig} from '/twin.js'

export async function world(){
  const {dom,canvas,scene,camera,draw:render}=stage('world',{fov:41,near:.025,far:80,pixels:1.4,bg:0xdce7f2})
  canvas.id='three'
  const sun=new T.DirectionalLight(0xfff9ee,2.35)
  sun.position.set(3,-5,8);scene.add(sun,new T.HemisphereLight(0xfafcff,0xaabdd2,1.9))
  const grid=new T.GridHelper(32,64,0x9fb4cb,0xbcd0df)
  grid.rotation.x=Math.PI/2;scene.add(grid)
  const rig = await loadRig()
  const sole=-rig.feet[0].geometry.boundingBox.min.z
  let pose,animation,queued,next
  const lens=document.getElementById('lens')
  lens.onchange=draw
  scene.add(rig.root)
  const shade=new T.Mesh(new T.CircleGeometry(.44,48),new T.MeshBasicMaterial({color:0x344a62,transparent:true,opacity:.17}))
  shade.scale.y=.54;scene.add(shade)
  const crate=new T.Mesh(new T.BoxGeometry(.68,.68,1),new T.MeshStandardMaterial({color:0xe7803b}))
  scene.add(crate)
  const signals=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({color:0x00a993,size:.04}))
  const route=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:0x125ee4}))
  const history=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color:0x078ca5}))
  const goal=new T.Mesh(new T.RingGeometry(.14,.22,36),new T.MeshBasicMaterial({color:0xf18a18,side:T.DoubleSide}))
  scene.add(route,history,signals,goal)
  let walls=false,state,target,az=-2.38,tilt=.59,zoom=1
  function add(x,y,u,v){
    const geo=new T.BoxGeometry(u-x,v-y,1.1)
    const mesh=new T.Mesh(geo,new T.MeshStandardMaterial({color:0x839bb6,transparent:true,opacity:.54,depthWrite:false}))
    mesh.position.set((x+u)/2,(y+v)/2,.55)
    mesh.add(new T.LineSegments(new T.EdgesGeometry(geo),new T.LineBasicMaterial({color:0x758ca8,transparent:true,opacity:.7})))
    scene.add(mesh)
  }
  function draw(){
    if(state?.truth&&pose)render(positionCamera)
  }
  function positionCamera(){
    const [x,y,a]=pose.truth
    const r=zoom*2.05*Math.max(1,.71/camera.aspect)
    const theta=az+(lens.value==='follow'?a:0)
    rig.root.visible=shade.visible=lens.value!=='first'
    if(lens.value==='first'){
      camera.position.set(x,y,pose.height+.13)
      camera.lookAt(x+Math.cos(a),y+Math.sin(a),pose.height+.05)
    }else{
      if(lens.value==='top')camera.position.set(x,y-.001,r*2)
      else camera.position.set(x+r*Math.cos(tilt)*Math.cos(theta),y+r*Math.cos(tilt)*Math.sin(theta),r*Math.sin(tilt))
      camera.lookAt(x,y,.24)
    }
  }
  function points(obj,list){
    obj.geometry.dispose()
    obj.geometry=new T.BufferGeometry().setFromPoints(list.map(p=>new T.Vector3(...p)))
    obj.visible=list.length>0
  }
  // Coalesce telemetry while the previous WebGL frame is still being painted.
  function update(s,t,snap=false){
    next={s,t,snap}
    if(queued)return
    queued=requestAnimationFrame(now=>{
      queued=null
      present(next.s,next.t,next.snap,now)
    })
  }
  function present(s,t,snap,start){
    const prev=state
    state=s;target=t
    cancelAnimationFrame(animation)
    if(!s?.motion)return
    const dt=s.t-prev?.t
    const duration=!snap&&canvas.parentElement.id==='view'&&prev?.motion&&dt>0&&dt<.6?Math.min(210,1000*dt):0
    function frame(now){
      const f=duration?Math.min(1,Math.max(0,(now-start)/duration)):1
      pose=posture(s,duration?prev:s,f)
      const [x,y,a]=pose.truth
      rig.pose([Math.cos(a/2),0,0,Math.sin(a/2)],pose.joints,[x,y,pose.height+sole])
      shade.position.set(x,y,.009);shade.rotation.z=a
      draw()
      if(f<1)animation=requestAnimationFrame(frame)
    }
    if(!walls){s.walls.forEach(b=>add(...b));walls=true}
    const [x,y,a]=s.truth

    crate.visible=!!s.crate
    if(s.crate)crate.position.set(...s.crate,.5)
    goal.visible=!!target
    if(target)goal.position.set(target[0],target[1],.025)
    points(route,s.path.map(([i,j])=>[i,j,.032]))
    points(history,s.trail.map(([i,j])=>[i,j,.035]))
    points(signals,s.scan.map((r,i)=>{
      const d=a-Math.PI+2*Math.PI*i/s.scan.length
      return [x+Math.cos(d)*r,y+Math.sin(d)*r,.36]
    }))
    frame(start)
  }
  dragView(canvas,(dx,dy)=>{
    az-=dx*.009;tilt=T.MathUtils.clamp(tilt+dy*.008,.14,1.35);draw()
  },delta=>{zoom=T.MathUtils.clamp(zoom*Math.exp(delta),.38,2);draw()})
  canvas.ondblclick=()=>{az=-2.38;tilt=.59;zoom=1;draw()}
  const resize=new ResizeObserver(draw)
  resize.observe(dom);resize.observe(document.getElementById('view'))
  return {update, canvas, toggle(){zoom=1;draw()}}
}
