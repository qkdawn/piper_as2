import * as T from 'three'
import {stage,dragView,groundGrid,orbit,mapLayer,trajectory} from './scene.js'

export function renderer(scaleLabel,cut,{canvas,cloud:container,viewport,scale:scaleBar}){
  const ctx=canvas.getContext('2d')
  const tile=document.createElement('canvas')
  let grid,dim=2,tx=0,ty=0,scene3d,cloud,route,reference
  const controls=orbit(container,draw,{home:[-1.08,.8,1],tilt:[.02,1.56],range:[1/12,4],step:.008})
  function draw(){
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(dim===3){
      if(!scene3d)return
      const {camera,dom}=scene3d
      const [x,y,r]=reference||[0,0,5],d=r*controls.radius*Math.max(1,dom.clientHeight/Math.max(1,dom.clientWidth))
      camera.position.set(x,y,0).add(controls.offset(d))
      camera.lookAt(x,y,0)
      return scene3d.draw()
    }
    if(!w||!h)return
    const dpr=Math.min(2,window.devicePixelRatio)
    canvas.width=w*dpr;canvas.height=h*dpr
    ctx.scale(dpr,dpr)
    const cx=w/2+tx,cy=h/2+ty
    const scale=(grid?Math.min((w-64)/grid.width,(h-90)/grid.height):24)/controls.radius
    const step=grid?scale/grid.resolution:48
    const unit=2**Math.floor(Math.log2(90/step)),spacing=unit*step
    ctx.strokeStyle='#dae5f1';ctx.beginPath()
    for(let x=cx%spacing;x<w;x+=spacing){ctx.moveTo(x,0);ctx.lineTo(x,h)}
    for(let y=cy%spacing;y<h;y+=spacing){ctx.moveTo(0,y);ctx.lineTo(w,y)}
    ctx.stroke()
    if(!grid){scaleLabel.value='';return}
    const left=cx-grid.width*scale/2,top=cy-grid.height*scale/2
    ctx.imageSmoothingEnabled=false
    ctx.drawImage(tile,left,top,grid.width*scale,grid.height*scale)
    ctx.strokeStyle='#2562d0';ctx.lineWidth=2.5;ctx.beginPath()
    let last
    for(const [x,y] of grid.track||[]){
      last=[left+(x-grid.origin[0])*step,top+grid.height*scale-(y-grid.origin[1])*step]
      ctx.lineTo(...last)
    }
    ctx.stroke()
    if(last){
      ctx.fillStyle='#2562d0';ctx.strokeStyle='#fff';ctx.beginPath()
      ctx.arc(...last,5,0,Math.PI*2);ctx.fill();ctx.stroke()
    }
    const length=[.01,.02,.05,.1,.2,.5,1,2,5,10,20,50].filter(n=>n*step<=110).pop()||.01
    scaleBar.style.setProperty('--scale',length*step+'px')
    scaleLabel.value=length>=1?length+' m':Math.round(length*100)+' cm'
  }
  function reset(){tx=ty=0;controls.reset()}
  dragView(canvas,(dx,dy)=>{tx+=dx;ty+=dy;draw()},delta=>controls.zoom(Math.exp(delta)))
  const resize=new ResizeObserver(draw)
  resize.observe(viewport)
  resize.observe(container) // The first preview can arrive before Vue reveals the 3D canvas.
  function clip(){
    cloud?.cut(cut.value?1.6:null)
    draw()
  }
  function renderCloud(points,step=0){
    if(!scene3d){
      scene3d=stage(container,{bg:0x101e32})
      const {scene}=scene3d
      groundGrid(scene,60,60,0x42607e,0x243852,-.035)
      cloud=mapLayer(scene3d,2.25,(c,z)=>c.setHSL(.61-T.MathUtils.clamp(z/2.2,0,1)*.57,.9,.61))
      cloud.cut(cut.value?1.6:null)
      route=trajectory(scene,0x57e4ff,.08,true)
    }
    cloud.paint(points,step)
    route(grid?.track)
    const box=new T.Box3().setFromArray(points).expandByScalar(step/2)
    const center=box.getCenter(new T.Vector3()),size=box.getSize(new T.Vector3())
    reference=[center.x,center.y,Math.max(2,size.x,size.y,size.z)*1.56]
    draw()
  }
  function release(){
    cloud?.paint()
    route?.()
    reference=null
  }
  function setGrid(data){
    grid=data
    if(!data){release();reset();return}
    tile.width=grid.width;tile.height=grid.height
    const c=tile.getContext('2d'),im=c.createImageData(tile.width,tile.height)
    const pixels=new Uint32Array(im.data.buffer)
    for(let y=0;y<tile.height;y++)for(let x=0;x<tile.width;x++){
      const v=data.pixels[(tile.height-1-y)*tile.width+x]
      pixels[y*tile.width+x]=v===0?0xff6b4c31:v===254?0xffffffff:0xffe6d9cd
    }
    c.putImageData(im,0,0);draw()
  }
  function dimension(n){
    if(n===2)release()
    dim=n
    reset()
  }
  function dispose(){
    resize.disconnect()
    scene3d?.dispose()
  }
  return {setGrid,renderCloud,clip,reset,zoom:controls.zoom,dimension,dispose}
}
