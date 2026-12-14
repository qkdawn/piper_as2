import * as T from './three.module.min.js'

export function dragView(surface, move, zoom, hover) {
  let last
  surface.onpointerdown=e=>{
    surface.setPointerCapture(e.pointerId)
    last=e
  }
  surface.onlostpointercapture=surface.onpointerup=()=>{last=null}
  surface.onpointermove=e=>{
    if(!last)return hover?.(e)
    move(e.clientX-last.clientX,e.clientY-last.clientY,e)
    last=e
  }
  surface.onwheel=e=>{e.preventDefault();zoom(e.deltaY*.001)}
}

// Resolve the current parent every frame: simulation swaps its large and inset canvases.
export function stage(id, {fov=48, near=.02, far=240, pixels=1.7, bg}){
  const dom=document.getElementById(id)
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(fov,1,near,far)
  const renderer=new T.WebGLRenderer({antialias:true,alpha:bg==null})
  const canvas=renderer.domElement
  renderer.setPixelRatio(Math.min(devicePixelRatio,pixels))
  if(bg!=null)renderer.setClearColor(bg)
  dom.prepend(canvas)
  camera.up.set(0,0,1)
  function draw(position){
    const {clientWidth:w,clientHeight:h}=canvas.parentElement
    if(!w||!h)return
    const scale=renderer.getPixelRatio()
    if(canvas.width!==Math.floor(w*scale)||canvas.height!==Math.floor(h*scale))renderer.setSize(w,h,false)
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    position?.()
    renderer.render(scene,camera)
  }
  return {dom,canvas,scene,camera,draw,renderer}
}

export function viewport(id,eye,bg){
  const view=stage(id,{bg})
  view.camera.position.fromArray(eye)
  view.camera.lookAt(0,0,0)
  new ResizeObserver(()=>view.draw()).observe(view.dom)
  return view
}

export function pointLayer(scene,size){
  const geometry=new T.BufferGeometry()
  const points=new T.Points(geometry,new T.PointsMaterial({size,sizeAttenuation:false,vertexColors:true}))
  points.frustumCulled=false
  scene.add(points)
  return points
}

export function lidar() {
  const {dom,scene,camera,draw}=viewport('cloud',[3,-5,4],0x101d2f)
  const grid=new T.GridHelper(24,24,0x446281,0x233950)
  grid.rotation.x=Math.PI/2
  grid.position.z=-.31
  scene.add(grid,new T.AxesHelper(.45))
  const points=pointLayer(scene,2.2),geometry=points.geometry
  points.visible=false
  let data,cols,az=-1.08,el=.58,r=4.2
  const focus=new T.Vector3()
  function view(){
    camera.position.set(r*Math.cos(az)*Math.cos(el),r*Math.sin(az)*Math.cos(el),r*Math.sin(el))
    camera.position.add(focus)
    camera.lookAt(focus)
    draw()
  }
  dom.oncontextmenu=e=>e.preventDefault()
  const zoom=factor=>{r=Math.max(.4,Math.min(95,r*factor));view()}
  dragView(dom,(dx,dy,e)=>{
    if(e.shiftKey||e.buttons===2){
      const k=r/dom.clientHeight
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,0),-k*dx)
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,1),k*dy)
    }else{
      az-=dx*.009
      el=Math.max(-1.5,Math.min(1.55,el+dy*.009))
    }
    view()
  },delta=>zoom(Math.exp(delta)))
  document.getElementById('zoomIn')?.addEventListener('click',()=>zoom(.78))
  document.getElementById('zoomOut')?.addEventListener('click',()=>zoom(1/.78))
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
