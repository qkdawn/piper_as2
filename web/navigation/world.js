import * as T from './three.module.min.js'
import {assemble} from './twin.js'

export async function world(){
  const canvas=document.createElement('canvas'),dom=document.getElementById('world')
  canvas.id='three'
  dom.prepend(canvas)
  const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:false})
  renderer.setPixelRatio(Math.min(1.4,devicePixelRatio))
  renderer.setClearColor(0xdce7f2)
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(41,1,.025,80)
  camera.up.set(0,0,1)
  const sun=new T.DirectionalLight(0xfff9ee,2.35)
  sun.position.set(3,-5,8);scene.add(sun,new T.HemisphereLight(0xfafcff,0xaabdd2,1.9))
  const grid=new T.GridHelper(32,64,0x9fb4cb,0xbcd0df)
  grid.rotation.x=Math.PI/2;scene.add(grid)
  const [info,raw]=await Promise.all([fetch('/as2/rig.json').then(r=>r.json()),fetch('/as2/model.bin').then(r=>r.arrayBuffer())])
  const rig=assemble(info.links,raw)
  const joints=Array(4).fill([0,.75,-1.5]).flat()
  rig.pose([1,0,0,0],joints)
  const feet=new T.Box3().setFromObject(rig.root).min.z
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
  let walls=false,state,target,wide=false,az=-2.38,tilt=.59,zoom=1,drag
  function add(x,y,u,v){
    const geo=new T.BoxGeometry(u-x,v-y,1.1)
    const mesh=new T.Mesh(geo,new T.MeshStandardMaterial({color:0x839bb6,transparent:true,opacity:.54,depthWrite:false}))
    mesh.position.set((x+u)/2,(y+v)/2,.55)
    mesh.add(new T.LineSegments(new T.EdgesGeometry(geo),new T.LineBasicMaterial({color:0x758ca8,transparent:true,opacity:.7})))
    scene.add(mesh)
  }
  function draw(){
    const w=canvas.parentElement.clientWidth,h=canvas.parentElement.clientHeight
    if(!w||!h||!state?.truth)return
    camera.aspect=w/h;camera.updateProjectionMatrix()
    if(canvas.width!==Math.floor(w*renderer.getPixelRatio())||canvas.height!==Math.floor(h*renderer.getPixelRatio()))
      renderer.setSize(w,h,false)
    const [x,y]=state.truth
    const r=zoom*(wide?Math.max(13,18/camera.aspect):2.75)
    const cx=wide?2:x,cy=wide?0:y,theta=az+(wide?1.1:0),elev=wide?Math.min(1.52,tilt+.49):tilt
    camera.position.set(cx+r*Math.cos(elev)*Math.cos(theta),cy+r*Math.cos(elev)*Math.sin(theta),r*Math.sin(elev))
    camera.lookAt(cx,cy,wide?0:.28)
    renderer.render(scene,camera)
  }
  function points(obj,list){
    obj.geometry.dispose()
    obj.geometry=new T.BufferGeometry().setFromPoints(list.map(p=>new T.Vector3(...p)))
    obj.visible=list.length>0
  }
  function update(s,t){
    state=s;target=t
    if(!s?.truth)return
    if(!walls){s.walls.forEach(b=>add(...b));walls=true}
    const [x,y,a]=s.truth
    rig.pose([Math.cos(a/2),0,0,Math.sin(a/2)],joints,[x,y,-feet])
    shade.position.set(x,y,.009);shade.rotation.z=a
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
    draw()
  }
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]}
  canvas.onpointermove=e=>{
    if(!drag)return
    az-=(e.clientX-drag[0])*.009;tilt=Math.max(.14,Math.min(1.35,tilt+(e.clientY-drag[1])*.008))
    drag=[e.clientX,e.clientY];draw()
  }
  canvas.onlostpointercapture=()=>{drag=null}
  canvas.onwheel=e=>{e.preventDefault();zoom=Math.max(.38,Math.min(2,zoom*Math.exp(.001*e.deltaY)));draw()}
  canvas.ondblclick=()=>{az=-2.38;tilt=.59;zoom=1;draw()}
  const resize=new ResizeObserver(draw)
  resize.observe(dom);resize.observe(document.getElementById('view'))
  return {update, canvas, toggle(v){wide=v;zoom=1;draw()}}
}
