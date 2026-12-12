import * as T from './three.module.min.js'

export function viewport(id,eye,bg) {
  const dom=document.getElementById(id)
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(48,1,.02,240)
  const renderer=new T.WebGLRenderer({antialias:true,alpha:false})
  renderer.setPixelRatio(Math.min(devicePixelRatio,1.7))
  renderer.setClearColor(bg)
  dom.prepend(renderer.domElement)
  camera.up.set(0,0,1)
  camera.position.fromArray(eye)
  camera.lookAt(0,0,0)
  function draw(){
    const w=dom.clientWidth,h=dom.clientHeight
    if(!w || !h)return
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    renderer.render(scene,camera)
  }
  new ResizeObserver(()=>{
    renderer.setSize(dom.clientWidth,dom.clientHeight,false)
    draw()
  }).observe(dom)
  return {dom,scene,camera,draw,renderer}
}

export function lidar() {
  const {dom,scene,camera,draw}=viewport('cloud',[3,-5,4],0x101d2f)
  const grid=new T.GridHelper(24,24,0x446281,0x233950)
  grid.rotation.x=Math.PI/2
  grid.position.z=-.31
  scene.add(grid,new T.AxesHelper(.45))
  const geometry=new T.BufferGeometry()
  const points=new T.Points(geometry,new T.PointsMaterial({size:2.2,sizeAttenuation:false,vertexColors:true}))
  points.frustumCulled=false
  points.visible=false
  scene.add(points)
  let data,cols,az=-1.08,el=.58,r=4.2,drag
  const focus=new T.Vector3()
  function view(){
    camera.position.set(r*Math.cos(az)*Math.cos(el),r*Math.sin(az)*Math.cos(el),r*Math.sin(el))
    camera.position.add(focus)
    camera.lookAt(focus)
    draw()
  }
  dom.oncontextmenu=e=>e.preventDefault()
  dom.onpointerdown=e=>{dom.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]}
  dom.onlostpointercapture=dom.onpointerup=()=>{drag=null}
  dom.onpointermove=e=>{
    if(!drag)return
    if(e.shiftKey||e.buttons===2){
      const k=r/dom.clientHeight
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,0),-k*(e.clientX-drag[0]))
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,1),k*(e.clientY-drag[1]))
    }else{
      az-=(e.clientX-drag[0])*.009
      el=Math.max(-1.5,Math.min(1.55,el+(e.clientY-drag[1])*.009))
    }
    drag=[e.clientX,e.clientY];view()
  }
  dom.onwheel=e=>{e.preventDefault();r=Math.max(.4,Math.min(95,r*Math.exp(e.deltaY*.001)));view()}
  document.getElementById('reset').onclick=()=>{az=-1.08;el=.58;r=4.2;focus.set(0,0,0);view()}
  function paint(){
    if(!data)return
    const useIntensity=document.getElementById('color').selectedIndex===1 && cols===4
    const n=data.length/cols
    if(!geometry.attributes.position || geometry.attributes.position.count<n){
      geometry.dispose()
      for(const key of ['position','color'])geometry.setAttribute(key,new T.BufferAttribute(new Float32Array(Math.max(n,65536)*3),3))
    }
    const pos=geometry.attributes.position,colour=geometry.attributes.color,c=new T.Color()
    for(let i=0,j=0;i<n;i++,j+=cols){
      pos.setXYZ(i,data[j],data[j+1],data[j+2])
      const v=T.MathUtils.clamp(useIntensity ? Math.sqrt(Math.max(0,data[j+3])/255) : (data[j+2]+.45)/2.1,0,1)
      c.setHSL(.63-.6*v,.94,.55)
      colour.setXYZ(i,c.r,c.g,c.b)
    }
    pos.needsUpdate=colour.needsUpdate=true
    points.visible=true;geometry.setDrawRange(0,n)
    draw()
  }
  document.getElementById('color').onchange=paint
  view()
  return (array,stride)=>{
    data=array;cols=stride
    if(!array){points.visible=false;draw();return}
    paint()
  }
}
