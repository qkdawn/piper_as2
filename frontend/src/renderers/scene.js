import * as T from 'three'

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
export function stage(dom, {fov=48, near=.02, far=240, pixels=1.7, bg}){
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(fov,1,near,far)
  const renderer=new T.WebGLRenderer({antialias:true,alpha:bg==null})
  const canvas=renderer.domElement
  renderer.setPixelRatio(Math.min(devicePixelRatio,pixels))
  if(bg!=null)renderer.setClearColor(bg)
  dom.prepend(canvas)
  camera.up.set(0,0,1)
  function draw(position){
    if(!canvas.parentElement)return
    const {clientWidth:w,clientHeight:h}=canvas.parentElement
    if(!w||!h)return
    const scale=renderer.getPixelRatio()
    if(canvas.width!==Math.floor(w*scale)||canvas.height!==Math.floor(h*scale))renderer.setSize(w,h,false)
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    position?.()
    renderer.render(scene,camera)
  }
  let observer, frame
  function onResize(redraw, extra) {
    observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(redraw)
    })
    observer.observe(dom)
    if (extra) observer.observe(extra)
  }
  function dispose(){
    observer?.disconnect()
    cancelAnimationFrame(frame)
    const resources=new Set()
    scene.traverse(node=>{
      if(node.geometry)resources.add(node.geometry)
      for(const material of [node.material].flat()){
        if(!material)continue
        resources.add(material)
        for(const value of Object.values(material))if(value?.isTexture)resources.add(value)
      }
    })
    for(const resource of resources)resource.dispose()
    renderer.dispose()
    renderer.forceContextLoss()
    canvas.remove()
  }
  return {dom,canvas,scene,camera,renderer,draw,onResize,dispose}
}

export function groundGrid(scene,size,steps,major,minor,z=0){
  const grid=new T.GridHelper(size,steps,major,minor)
  grid.rotation.x=Math.PI/2
  grid.position.z=z
  scene.add(grid)
  return grid
}

// Orbit in the AS2 frame (+Z up). Page-specific framing stays with the view.
export function orbit(surface,draw,{home,tilt,range,step=.009,vertical=step,hover,pan,rotated}){
  const [azimuth,elevation,radius]=home
  const state={
    azimuth,elevation,radius,
    reset([az,el,r]=home){state.azimuth=az;state.elevation=el;state.radius=r;draw()},
    zoom(factor){state.radius=T.MathUtils.clamp(state.radius*factor,...range);draw()},
    offset(distance=state.radius,heading=0){
      const a=state.azimuth+heading,h=distance*Math.cos(state.elevation)
      return new T.Vector3(h*Math.cos(a),h*Math.sin(a),distance*Math.sin(state.elevation))
    }
  }
  dragView(surface,(dx,dy,e)=>{
    if(pan&&(e.shiftKey||e.buttons===2))pan(dx,dy)
    else{
      state.azimuth-=dx*step
      state.elevation=T.MathUtils.clamp(state.elevation+dy*vertical,...tilt)
      rotated?.()
    }
    draw()
  },delta=>state.zoom(Math.exp(delta)),hover)
  return state
}

// Reuse buffers between frames. Draw only the active vertices after a shorter update.
export function vertices(object,count){
  const geo=object.geometry
  if(!count&&geo.attributes.position){
    geo.dispose()
    for(const name of Object.keys(geo.attributes))geo.deleteAttribute(name)
  }else if(count&&(!geo.attributes.position||geo.attributes.position.count<count)){
    geo.dispose()
    const capacity=count>65536?count:T.MathUtils.ceilPowerOfTwo(Math.max(1,count))
    for(const name of object.material.vertexColors?['position','color']:['position']){
      geo.setAttribute(name,new T.BufferAttribute(new Float32Array(capacity*3),3))
    }
  }
  for(const attr of Object.values(geo.attributes)){
    attr.clearUpdateRanges()
    attr.addUpdateRange(0,count*3)
    attr.needsUpdate=true
  }
  geo.setDrawRange(0,count)
  object.frustumCulled=false
  object.visible=count>0
  return geo.attributes
}

export function trajectory(scene,color,z,overlay=false){
  const line=new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({color,depthTest:!overlay}))
  if(overlay)line.renderOrder=2
  scene.add(line)
  return (path=[])=>{
    const {position}=vertices(line,path.length)
    path.forEach(([x,y],i)=>position.setXYZ(i,x,y,z))
  }
}

export function pointLayer(scene,size,heightColor){
  const points=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({size,sizeAttenuation:false,vertexColors:true}))
  const tint=new T.Color()
  scene.add(points)
  return (data,cols=3,intensity=false)=>{
    const count=data?data.length/cols:0
    const {position,color}=vertices(points,count)
    for(let i=0,j=0;i<count;i++,j+=cols){
      const z=data[j+2]
      position.setXYZ(i,data[j],data[j+1],z)
      if(intensity)tint.setHSL(.63-.6*Math.min(1,Math.sqrt(Math.max(0,data[j+3])/255)),.94,.55)
      else heightColor(tint,z)
      color.setXYZ(i,tint.r,tint.g,tint.b)
    }
  }
}

export function lidar(host,{cumulative=false}={}){
  const {dom,scene,camera,draw,onResize,dispose}=stage(host,{bg:0x101d2f})
  groundGrid(scene,24,24,0x446281,0x233950,-.31)
  scene.add(new T.AxesHelper(.45))
  const points=pointLayer(scene,cumulative?1.45:2.2,(c,z)=>c.setHSL(.63-.6*T.MathUtils.clamp((z+.45)/2.1,0,1),.94,.55))
  const focus=new T.Vector3()
  const bounds=cumulative?new T.Box3():null
  let autoFit=cumulative
  if(cumulative){
    const manual=()=>{autoFit=false}
    dom.addEventListener('pointerdown',manual)
    dom.addEventListener('wheel',manual,{passive:true})
  }
  const controls=orbit(dom,view,{home:[-1.08,.58,4.2],tilt:[-1.5,1.55],range:[.4,95],
    pan(dx,dy){
      const k=controls.radius/dom.clientHeight
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,0),-k*dx)
      focus.addScaledVector(new T.Vector3().setFromMatrixColumn(camera.matrix,1),k*dy)
    }
  })
  function view(){
    camera.position.copy(controls.offset()).add(focus)
    camera.lookAt(focus)
    draw()
  }
  function reset(){
    if(bounds&&!bounds.isEmpty()){
      autoFit=true
      bounds.getCenter(focus)
      const size=bounds.getSize(new T.Vector3())
      const span=Math.max(size.x,size.y,size.z)/Math.min(1,camera.aspect)
      controls.reset([-.94,.82,T.MathUtils.clamp(1.5*span,4.2,95)])
    }else{focus.set(0,0,0);controls.reset()}
  }
  dom.oncontextmenu=e=>e.preventDefault()
  onResize(view)
  points(null)
  view()
  return {
    zoom:controls.zoom,
    reset,
    paint(data,cols,intensity){
      points(data,cols,intensity&&cols===4)
      if(bounds&&data?.length&&cols===3){
        bounds.setFromArray(data)
        if(autoFit)return reset()
      }
      draw()
    },
    dispose
  }
}
