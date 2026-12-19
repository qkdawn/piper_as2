import {onScopeDispose, watch} from 'vue'
import {laserHit} from '../simulation/scenes.js'
const PI=Math.PI
const local=(p,[x,y])=>[p[0]+x*Math.cos(p[2])-y*Math.sin(p[2]),p[1]+y*Math.cos(p[2])+x*Math.sin(p[2])]
const cache=new Map()
// The connected floor is a preview only. No pixels from this layer go to
// SLAM, point selection or Nav2. Replace it as soon as the run starts.
function floorPreview({w,h,x,y,res},z){
  let left=w,right=0,top=0,bottom=h,lo=Infinity,hi=-Infinity
  for(let k=0;k<z.length;k++){
    if(!Number.isFinite(z[k]))continue
    const i=k%w,j=Math.floor(k/w)
    left=Math.min(left,i);right=Math.max(right,i)
    bottom=Math.min(bottom,j);top=Math.max(top,j)
    lo=Math.min(lo,z[k]);hi=Math.max(hi,z[k])
  }
  if(hi<lo)return
  const width=right-left+1,height=top-bottom+1,step=Math.max(1,Math.ceil(Math.max(width,height)/1600))
  const canvas=document.createElement('canvas')
  canvas.width=Math.ceil(width/step);canvas.height=Math.ceil(height/step)
  const ctx=canvas.getContext('2d'),image=ctx.createImageData(canvas.width,canvas.height)
  for(let j=bottom;j<=top;j++)for(let i=left;i<=right;i++){
    const value=z[j*w+i]
    if(!Number.isFinite(value))continue
    const t=hi===lo?.5:(value-lo)/(hi-lo)
    const k=(Math.floor((top-j)/step)*canvas.width+Math.floor((i-left)/step))*4
    image.data[k]=65+t*165;image.data[k+1]=170+t*59;image.data[k+2]=252-t*117;image.data[k+3]=255
  }
  ctx.putImageData(image,0,0)
  return (c,w,h)=>{
    const scale=Math.min((w-32)/width,(h-56)/height)
    if(scale<=0)return
    const ox=(w-width*scale)/2,oy=(h-height*scale)/2-7
    c.drawImage(canvas,ox,oy,width*scale,height*scale)
    c.beginPath();c.arc(ox-(x/res+left)*scale,oy+(y/res+top+1)*scale,4,0,2*PI)
    c.fillStyle='#2b75ed';c.fill();c.lineWidth=2;c.strokeStyle='white';c.stroke()
    c.fillStyle='#b8cde1';c.font='12px "Segoe UI","Microsoft YaHei",sans-serif'
    c.fillText('相对高程 '+lo.toFixed(1)+' 至 '+hi.toFixed(1)+' m',12,h-12)
  }
}
function raster(g,style){
  const saved=cache.get(style)
  if(saved&&saved.width===g.w&&saved.height===g.h&&saved.cells===g.cells)return saved.canvas
  const c=document.createElement('canvas'),ctx=c.getContext('2d')
  c.width=g.w;c.height=g.h
  const pixels=ctx.createImageData(g.w,g.h),data=atob(g.cells)
  for(let i=0;i<data.length;i++){
    const v=data.charCodeAt(i)
    let color
    if(style==='map')color=v===255?[19,35,55,255]:v>50?[185,208,229,255]:[33,57,79,255]
    else if(v>0&&v<255)color=style==='local'?[226,121,212,30+v*1.35]:v===100?[190,211,231,220]:
      v>97?[244,124,86,84]:[255,183,99,v*.95]
    if(color)pixels.data.set(color,4*i)
  }
  ctx.putImageData(pixels,0,0)
  cache.set(style,{width:g.w,height:g.h,cells:g.cells,canvas:c})
  return c
}

export function chart(canvas,ui,options,select,obstacle){
  const ctx=canvas.getContext('2d')
  let state,target,preview,stops=[],editable=false,drag,scale=1,ox=0,oy=0,zoom=1,panX=0,panY=0
  let offsetX=0,offsetY=0
  const pixel=([x,y])=>[ox+scale*x,oy-scale*y]
  const meter=([x,y])=>[(x-ox)/scale,(oy-y)/scale]
  const pos=e=>{const r=canvas.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]}
  const draw=()=>{
    const w=canvas.clientWidth,h=canvas.clientHeight,dpr=Math.min(window.devicePixelRatio,2)
    if(!w||!h)return
    if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){
      canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr)
    }
    ctx.setTransform(dpr,0,0,dpr,0,0)
    ctx.fillStyle='#101f34';ctx.fillRect(0,0,w,h)
    const s=state,g=s?.map
    // Without a grid, draw only measured laser returns in the odometry frame.
    // No raster is synthesized, and target picking still requires a real map.
    const localScan=!g&&s?.scan?.length&&s.pose
    if(!g&&!localScan||options.showTerrain){
      if(ui.heights&&!s?.active){
        preview??=floorPreview(ui.scene.terrain,ui.heights)
        preview?.(ctx,w,h)
      }
      return
    }
    const mini=canvas.parentElement.id==='world'
    const mx=mini?24:w<500?86:112,my=mini?24:w<500?86:112
    scale=localScan?Math.min(w/12,h/9):
      Math.min(Math.max(1,w-mx)/(g.w*g.res),Math.max(1,h-my)/(g.h*g.res))*zoom
    const p=s.pose,tf=s.tf||[0,0,0]
    const cx=localScan?p[0]:g.x+g.w*g.res/2,cy=localScan?p[1]:g.y+g.h*g.res/2
    const follow=localScan||!mini&&options.followMap&&p
    offsetX=follow?(cx-p[0])*scale:panX
    offsetY=follow?(p[1]-cy)*scale:panY
    ox=(w-(mini?0:46))/2-cx*scale+offsetX
    oy=h/2+cy*scale+offsetY
    function line(pts,color,width,dash=[]){
      if(!pts?.length)return
      ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineJoin='round';ctx.lineCap='round';ctx.setLineDash(dash)
      ctx.beginPath();for(const v of pts)ctx.lineTo(...v);ctx.stroke();ctx.setLineDash([])
    }
    function dot([x,y],r,color,stroke,width=1){
      ctx.beginPath();ctx.arc(x,y,r,0,2*PI);ctx.fillStyle=color;ctx.fill()
      if(stroke){ctx.lineWidth=width;ctx.strokeStyle=stroke;ctx.stroke()}
    }
    function text(t,x,y,color='#aac1d7'){
      ctx.font='11px "Segoe UI","Microsoft YaHei",sans-serif'
      ctx.fillStyle=color;ctx.fillText(t,x,y)
    }
    function station(point,i){
      const [x,y]=pixel(point),r=mini?7:11,a=point[2]
      const done=i<s.completed-((s.loop||1)-1)*stops.length,active=!done&&i===s.waypoint_index
      const color=done?'#54edc4':active?'#ffbe54':'#ffdf9e'
      if(a!=null)line([[x,y],[x+(r+8)*Math.cos(a),y-(r+8)*Math.sin(a)]],color,3)
      if(active)dot([x,y],r+4,'#ffbe5433',color,1)
      dot([x,y],r,color,'#14293e',1.6)
      ctx.save()
      ctx.fillStyle='#122a40';ctx.textAlign='center';ctx.textBaseline='middle'
      ctx.font=mini?'700 9px "Segoe UI"':'700 12px "Segoe UI"'
      ctx.fillText(String(i+1),x,y)
      ctx.restore()
    }
    function layer(grid,name){
      if(!grid)return
      ctx.save();ctx.imageSmoothingEnabled=false
      if(name==='local'){ctx.translate(...pixel(tf));ctx.rotate(-tf[2])}
      else ctx.translate(ox,oy)
      ctx.scale(scale,-scale)
      ctx.drawImage(raster(grid,name),grid.x,grid.y,grid.w*grid.res,grid.h*grid.res)
      if(name==='local'){
        ctx.strokeStyle='#e294e6';ctx.lineWidth=1/scale;ctx.setLineDash([5/scale,4/scale])
        ctx.strokeRect(grid.x,grid.y,grid.w*grid.res,grid.h*grid.res)
      }
      ctx.restore()
    }
    layer(g,'map')
    if(options.showGlobal)layer(s.global,'global')
    if(options.showLocal)layer(s.local,'local')
    const gap=scale>85?.25:scale>32?.5:scale>16?1:scale>6?2:5
    for(let i=Math.floor(-ox/(gap*scale));i*gap*scale+ox<w;i++){
      const x=ox+i*gap*scale
      line([[x,0],[x,h]],(i*gap)%1===0?'#a8c9e322':'#a8c9e311',1)
    }
    for(let i=Math.floor((oy-h)/(gap*scale));oy-i*gap*scale>0;i++){
      const y=oy-i*gap*scale
      line([[0,y],[w,y]],(i*gap)%1===0?'#a8c9e322':'#a8c9e311',1)
    }
    if(!p){stops.forEach(station);return}
    if(s.crate){
      const [x,y]=pixel(s.crate),r=scale*.34
      ctx.fillStyle='#ef8558';ctx.fillRect(x-r,y-r,2*r,2*r)
      line([[x-r,y-r],[x+r,y+r]],'#ffe2c3',2);line([[x-r,y+r],[x+r,y-r]],'#ffe2c3',2)
    }
    const pc=pixel(p)
    if(options.showLaser&&s.scan){
      const rays=s.scan.map((r,i)=>{
        const a=i*2*PI/s.scan.length-PI
        return pixel(local(p,[r*Math.cos(a),r*Math.sin(a)]))
      })
      ctx.beginPath();for(const q of rays)ctx.lineTo(...q)
      ctx.closePath();ctx.fillStyle='#2bdac313';ctx.fill()
      rays.forEach((q,i)=>{
        if(i%6===0)line([pc,q],'#58ffe724',1)
        if(laserHit(s.scan[i]))dot(q,w<500?1.05:1.85,'#45efd3')
      })
    }
    const path=options.showPlan===false?null:s.path?.map(pixel)
    line(path,'#071f4aa6',7);line(path,'#70a6ff',3.5)
    path?.forEach((v,i)=>{if(i%25===0)dot(v,2.2,'#dbeaff')})
    if(options.showTrail)line(s.trail?.map(pixel),'#48e4ff',3,[6,4])
    stops.forEach(station)
    const goal=drag?.start&&ui.tool==='pick'&&!drag.pan?drag.goal:stops.length?null:target
    if(goal){
      const [x,y]=pixel(goal)
      dot([x,y],11,'#ffb24633','#ffc564',2);dot([x,y],4,'#ffd176')
      const a=goal[2]
      if(a!=null)line([[x,y],[x+22*Math.cos(a),y-22*Math.sin(a)]],'#ffce74',2.5)
      if(w>500)text('目标',x+15,y-12,'#ffde9e')
    }
    if(s.trail?.length&&s.travel>.55){
      const [x,y]=pixel(s.trail[0]);dot([x,y],5,'#15294b','#71eaff',2)
      if(w>500)text('起点',x+10,y-9,'#78eaff')
    }
    ctx.save();ctx.translate(...pc);ctx.rotate(-p[2])
    const radius=scale*s.radius
    function envelope(points,r,fill,stroke,width){
      if(!points?.length)return dot([0,0],r,fill,stroke,width)
      ctx.beginPath()
      for(const [i,[x,y]] of points.entries()){
        if(i)ctx.lineTo(x*scale,-y*scale)
        else ctx.moveTo(x*scale,-y*scale)
      }
      ctx.closePath()
      ctx.fillStyle=fill;ctx.fill()
      ctx.strokeStyle=stroke;ctx.lineWidth=width;ctx.stroke()
    }
    envelope(s.footprint,radius,'#3887ff2c','#87c2ff',1.4)
    if(options.showStop&&!s.footprint&&s.sweepRadius>0)dot([0,0],scale*s.sweepRadius,'transparent','#b3deff',1)
    if(options.showStop&&s.stopZone>0){
      ctx.setLineDash([4,3])
      envelope(s.stopPolygon,scale*s.stopZone,'#ff785215','#ff7852',2)
      ctx.setLineDash([])
    }
    if(s.body){
      const length=scale*s.body.length,width=scale*s.body.width
      ctx.strokeStyle='#b3deffb0';ctx.lineWidth=1.25
      ctx.strokeRect(-length/2,-width/2,length,width)
    }
    ctx.scale(Math.max(10,radius*.56),Math.max(10,radius*.56))
    ctx.beginPath();ctx.moveTo(1,0);ctx.lineTo(-.75,-.63);ctx.lineTo(-.42,0);ctx.lineTo(-.75,.63);ctx.closePath()
    ctx.fillStyle='#2782ff';ctx.fill();ctx.lineWidth=.095;ctx.strokeStyle='#fff';ctx.stroke();ctx.restore()
    if(options.showLocations&&s.registration?.alternatePose&&s.localized){
      const alt=s.registration.alternatePose,[x,y]=pixel(alt),a=alt[2]
      const r=mini?9:14
      dot([x,y],r,'#ae50ea66','#efc8ff',2)
      line([[x,y],[x+r*1.7*Math.cos(a),y-r*1.7*Math.sin(a)]],'#efc8ff',3)
      const side=x<pc[0]?-1:1
      for(const [label,u,v,color] of [['A',pc[0]-side*r,pc[1]-r,'#1658ac'],['B',x+side*r,y-r,'#8135ad']]){
        dot([u,v],8,color,'#fff')
        text(label,u-3.5,v+4,'#fff')
      }
    }
    if(options.showCandidates)for(const path of s.candidates||[]){
      line(path.map(q=>pixel(local(tf,q))),'#e7a14b40',1)
    }
    if(options.showPrediction!==false)line(s.arc?.map(q=>pixel(local(tf,q))),'#ffb137',3)
    const d=scale>110?.5:scale>24?1:scale>9?2:5, right=w-(mini?9:20)
    line([[right-d*scale,h-22],[right-d*scale,h-17],[right,h-17],[right,h-22]],'#aec5d8',1.5)
    text(d+' m',right-d*scale/2-10,h-25)
    if(w>500){
      line([[28,83],[28,55],[24,62],[28,55],[32,62]],'#a0bed6',1.5)
      line([[28,83],[54,83],[48,79],[54,83],[48,87]],'#a0bed6',1.5)
      text('Y',38,64);text('X',58,87)
    }
  }
  canvas.onpointerdown=e=>{
    if(!state?.map||options.showTerrain)return
    canvas.setPointerCapture(e.pointerId)
    const start=pos(e),pt=meter(start)
    drag={start,px:offsetX,py:offsetY,goal:[...pt,null],
      pan:ui.tool==='pan'||ui.tool==='pick'&&!editable||e.button===2||e.shiftKey}
  }
  canvas.oncontextmenu=e=>e.preventDefault()
  canvas.onpointermove=e=>{
    if(!state?.map||options.showTerrain)return
    const q=pos(e),[x,y]=meter(q)
    const z=ui.floor?.(x,y)
    ui.cursor=x.toFixed(2)+' , '+y.toFixed(2)+' m'+(z==null?'':' · 地面 '+z.toFixed(2)+' m')
    if(!drag)return
    const dx=q[0]-drag.start[0],dy=q[1]-drag.start[1]
    if(drag.pan){
      if(dx||dy)options.followMap=false
      panX=drag.px+dx;panY=drag.py+dy
    }
    else if(Math.hypot(dx,dy)>7)drag.goal[2]=Math.atan2(-dy,dx)
    draw()
  }
  canvas.onpointerup=()=>{
    if(drag&&!drag.pan){
      if(ui.tool==='pick')select(drag.goal)
      if(ui.tool==='box')obstacle(drag.goal)
    }
    drag=null;draw()
  }
  canvas.onpointercancel=()=>{drag=null;draw()}
  function magnify(k){
    if(!state?.map||options.showTerrain)return
    zoom=Math.min(4,Math.max(.7,zoom*k));draw()
  }
  canvas.onwheel=e=>{e.preventDefault();magnify(Math.exp(-e.deltaY*.001)) }
  function fit(){
    options.followMap=false
    zoom=1;panX=panY=0;drag=null;draw()
  }
  const observer=new ResizeObserver(draw)
  observer.observe(canvas)
  watch(options,draw)
  watch(()=>ui.heights,()=>{preview=null;draw()})
  onScopeDispose(()=>{observer.disconnect();cache.clear()})
  return {fit,magnify,update(s,goal,waypoints,canPick){
    state=s;target=goal;stops=waypoints;editable=canPick;draw()
  }}
}
