import {shallowReactive,watch,onBeforeUnmount} from 'vue'
import {useResizeObserver} from '@vueuse/core'
import {angle,headings,body} from './planner.js'
import {gridView,gridWalls} from './gridView.js'

// Read the scene synchronously: a station snapshot can fall between two ticks
// in the same animation frame. The canvas never edits the patrol draft.
export function useWalkCanvas(surface,map,scene,place){
  const {width:w,height:h,resolution:r,pixels,replay}=map
  const display=shallowReactive({compare:false,inflate:true,shape:true,layers:false,
    space:false,follow:false,pan:false,showPlan:true,showTrack:true,images:[]})
  let drag,view,walls
  useResizeObserver(surface,draw)
  watch(()=>[display.inflate,display.shape,display.compare,display.space,display.follow,display.showPlan,display.showTrack],draw)
  onBeforeUnmount(clearImages)

  const grid=document.createElement('canvas')
  grid.width=w;grid.height=h
  let background,inflated
  function paintGrid(p){
    background=p
    inflated=display.inflate
    const bg=grid.getContext('2d')
    for(let i=0;i<pixels.length;i++){
      bg.fillStyle=pixels[i]===0?'#b9d0e5':pixels[i]===127?'#132337':
        !display.inflate?'#20394f':p.count[i]?'#21415b':'#55505a'
      bg.fillRect(i%w,h-1-Math.floor(i/w),1,1)
    }
  }

  let imageGeneration=0
  function clearImages(){
    imageGeneration++
    for(const image of display.images)URL.revokeObjectURL(image.url)
    display.images=[]
  }
  function snapshot(station){
    draw()
    const generation=imageGeneration
    const canvas=surface.value
    canvas.toBlob(blob=>{
      if(!blob||generation!==imageGeneration||!canvas.isConnected)return
      display.images=[...display.images,{station,url:URL.createObjectURL(blob)}]
    })
  }
  // Keep projection and hit tests paired. Switching views never moves a goal.
  let center=[w/2,h/2],zoom=1
  function focusRobot(){
    if(display.follow&&view)center=view.center
    display.follow=!display.follow
  }
  function fit(){
    display.follow=false
    zoom=1
    center=[w/2,h/2]
    draw()
  }
  function magnify(factor,event){
    if(!view)return
    const next=Math.max(.5,Math.min(16,zoom*factor))
    if(event&&!display.follow){
      const point=view.floor(event.offsetX,event.offsetY)
      center=point.map((v,k)=>v+(center[k]-v)*zoom/next)
    }
    zoom=next
    draw()
  }
  function draw(){
    const canvas=surface.value
    if(!canvas)return
    const {planner:p,path,pose,state,markers,patrol,progress,trail,liveManual}=scene()
    if(!p)return
    const ctx=canvas.getContext('2d')
    if(background!==p||inflated!==display.inflate)paintGrid(p)
    const W=canvas.clientWidth,H=canvas.clientHeight,d=Math.min(2,devicePixelRatio)
    if(!W||!H)return
    if(canvas.width!==Math.round(W*d)||canvas.height!==Math.round(H*d)){
      canvas.width=Math.round(W*d);canvas.height=Math.round(H*d)
    }
    const focus=display.follow&&pose?pose.xy.map((v,k)=>(v-map.origin[k])/r):center
    view=gridView(map,W,H,focus,zoom,display.space)
    const {scale:s,cell,world}=view
    const unit=s/r
    ctx.setTransform(d,0,0,d,0,0)
    ctx.fillStyle='#101f34';ctx.fillRect(0,0,W,H)
    ctx.save()
    view.plane(ctx)
    ctx.scale(1,-1)
    ctx.imageSmoothingEnabled=false
    ctx.drawImage(grid,0,-h,w,h)
    if(display.space){
      ctx.scale(1,-1)
      walls??=gridWalls(map)
      walls(ctx)
    }
    ctx.restore()
    function line(points,project,color,width){
      ctx.beginPath()
      for(const pt of points)ctx.lineTo(...project(pt))
      ctx.lineJoin=ctx.lineCap='round'
      ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
    }
    if(path.length&&display.showPlan){
      line(path,v=>cell(v.i),'#11243c',6)
      line(path,v=>cell(v.i),'#6bb1ff',3)
    }
    if(display.showTrack&&trail.length)line(trail,world,'#31e1c1',3)
    if(replay&&display.compare){
      for(const [pt,color] of [[replay.prior,'#657787'],[replay.xy,'#b37af3']]){
        const [x,y]=world(pt)
        ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2)
        ctx.fillStyle=color;ctx.fill();ctx.strokeStyle='white';ctx.lineWidth=1.5;ctx.stroke()
      }
      const [x,y]=replay.xy
      line([replay.xy,[x+.3*Math.cos(replay.yaw),y+.3*Math.sin(replay.yaw)]],world,'#b37af3',2)
    }
    const passed=progress?(progress-1)%(markers.length-1)+1:0
    for(const [k,point] of markers.entries()){
      if(point.i<0)continue
      const color=k<=passed?'#06836e':'#ca5825'
      const label=!k?'起':patrol?String(k):'终'
      const [x,y]=cell(point.i)
      ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
      ctx.strokeStyle='white';ctx.lineWidth=2;ctx.stroke()
      ctx.fillStyle='white';ctx.textAlign='center';ctx.font='bold 12px sans-serif';ctx.fillText(label,x,y+4)
      if(point.a!==null){
        const [tx,ty]=view.pixel(point.i%w+.5+Math.cos(point.a*angle)*22/s,
          Math.floor(point.i/w)+.5+Math.sin(point.a*angle)*22/s)
        line([[x+.7*(tx-x),y+.7*(ty-y)],[tx,ty]],v=>v,'white',3)
      }
    }
    const aiming=drag?.i!=null&&drag.a!==null
    if((pose||aiming)&&!liveManual){
      const [x,y]=aiming?p.world(drag.i):pose.xy
      ctx.save()
      view.plane(ctx)
      ctx.translate((x-map.origin[0])/r,(y-map.origin[1])/r)
      ctx.rotate(aiming?drag.a*angle:pose.yaw)
      ctx.scale(1/s,-1/s)
      if(aiming||display.shape){
        ctx.strokeStyle='#dceffecc';ctx.lineWidth=1.3
        for(const m of [0,p.pad]){
          if(m)ctx.setLineDash([4,3])
          ctx.strokeRect(-(body.rear+m)*unit,-(body.halfWidth+m)*unit,
            (body.rear+body.front+2*m)*unit,2*(body.halfWidth+m)*unit)
        }
        ctx.setLineDash([])
      }
      const tip=Math.max(21,.42*unit),arrow=aiming?'white':'#51edff'
      line([[0,0],[tip,0],[tip-8,-5],[tip,0],[tip-8,5]],v=>v,arrow,2)
      if(!aiming)drawAS2(ctx,unit,state,path)
      ctx.restore()
    }
    const reference=[.05,.1,.25,.5,1,2,5,10,20,50,100].findLast(v=>v*unit<=85)||.05
    display.ruler=(reference<1?Math.round(reference*100)+' cm':reference+' m')
    display.rulerWidth=reference*unit
  }
  function startDrag(e){
    display.layers=false
    if(!view||!e.isPrimary)return
    const [x,y]=view.floor(e.offsetX,e.offsetY)
    const {planner,locked}=scene()
    if(display.pan||locked||e.button===1||e.button===2||e.altKey){
      center=view.center
      display.follow=false
      drag={floor:[x,y],id:e.pointerId}
    }else{
      if(e.button!==0)return
      const i=planner.cell(Math.floor(x),Math.floor(y))
      if(i<0)return
      drag={i,a:null,x:e.offsetX,y:e.offsetY,id:e.pointerId}
    }
    surface.value.setPointerCapture(e.pointerId)
  }
  function moveDrag(e){
    if(drag?.id!==e.pointerId)return
    const pt=view.floor(e.offsetX,e.offsetY)
    if(drag.floor)center=center.map((v,k)=>v+drag.floor[k]-pt[k])
    else{
      const [x,y]=view.floor(drag.x,drag.y)
      drag.a=Math.hypot(e.offsetX-drag.x,e.offsetY-drag.y)<8?null:
        (Math.round(Math.atan2(pt[1]-y,pt[0]-x)/angle)+headings)%headings
    }
    draw()
  }
  function cancelDrag(){
    if(!drag)return
    drag=null
    draw()
  }
  function finishDrag(e){
    if(drag?.id!==e.pointerId)return
    moveDrag(e)
    if(drag.floor||scene().locked)return cancelDrag()
    const {i,a}=drag
    drag=null
    place(i,a)
  }

  return {display,draw,focusRobot,fit,magnify,startDrag,moveDrag,finishDrag,cancelDrag,snapshot,clearImages}
}

// Top view in millimetres, nose along +X. Visual gait only, independent of collision geometry.
function drawAS2(ctx, pixelsPerMetre, state, path){
  ctx.save();
  ctx.scale(pixelsPerMetre/1000,pixelsPerMetre/1000);
  ctx.lineCap="round";ctx.lineJoin="round";
  const detail=pixelsPerMetre>105;
  const ink="#101e2e", dark="#273b51", light="#eef6fc", cyan="#49f6ff";
  function finish(fill,stroke,width){
    if(fill){ctx.fillStyle=fill;ctx.fill();}
    if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=width;ctx.stroke();}
  }
  function box(x,y,w,h,r,...paint){
    ctx.beginPath();ctx.roundRect(x,y,w,h,r);finish(...paint);
  }
  function disk(x,y,r,...paint){
    ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);finish(...paint);
  }
  function line(points,color,width){
    ctx.beginPath();
    for(const [x,y] of points)ctx.lineTo(x,y);
    finish(null,color,width);
  }
  function metal(radius,colors){
    const g=ctx.createLinearGradient(0,-radius,0,radius);
    colors.forEach((v,i)=>g.addColorStop(i/(colors.length-1),v));
    return g;
  }
  const shell=metal(102,["#7891ae","#e2edf6","#ffffff","#d4e0ea","#8298ad"]);
  const frame=metal(115,["#0e1c2d","#4c6077","#26394e","#0b1625"]);
  let fore=0,lateral=0,turn=0;
  if(state&&!state.done&&state.index<path.length-1){
    const a=path[state.index],b=path[state.index+1];
    const dx=b.xy[0]-a.xy[0],dy=b.xy[1]-a.xy[1],d=Math.hypot(dx,dy);
    if(d){
      const c=Math.cos(state.yaw),s=Math.sin(state.yaw);
      fore=(c*dx+s*dy)/d;lateral=(c*dy-s*dx)/d;
    }else turn=Math.sign(Math.sin(b.yaw-a.yaw));
  }
  box(-303,-111,608,228,76,"#13233742");
  for(const side of [-1,1])for(const end of [-1,1]){
    ctx.save();ctx.scale(1,side);
    const hip=end*199-12;
    const swing=Math.sin(state?.phase||0)*side*end;
    const lift=Math.max(0,Math.cos(state?.phase||0)*side*end)*(state&&!state.done?1:0);
    const foot=hip+end*85-30*swing*(fore+turn*side*.64);
    const y=155+9*swing*(side*lateral+turn*end*.7)-9*lift;
    const knee=[hip+end*(46-15*lift),136];
    box(foot-25,y-22,50,44,17,ink);
    line([[foot,y],knee,[hip,125]],ink,40);
    line([[foot,y],knee],"#73879a",14);
    disk(foot,y,11,"#526981");
    line([knee,[hip,125]],"#b3c6d8",24);
    disk(...knee,20,dark);disk(...knee,10,"#859cb2");
    box(hip-54,60,112,106,33,frame,ink,10);
    box(hip-37,115,78,40,16,"#859bad");
    box(hip-32,124,68,23,10,ink);
    box(hip-24,129,48,13,6,"#ffa22d");
    ctx.restore();
  }
  box(-307,-105,584,210,69,frame,ink,12);
  box(-314,-61,55,122,17,ink);
  for(const side of [-1,1]){
    ctx.save();ctx.scale(1,side);
    box(-312,18,13,35,5,"#ff654f");
    box(-126,83,242,28,12,ink);
    line([[-109,94],[83,94]],"#8094a7",7);
    ctx.restore();
  }
  box(-284,-88,517,176,48,shell,"#b4cad9",5);
  box(-246,-57,254,114,25,frame,"#657c92",6);
  if(detail){
    for(let x=-214;x<-110;x+=22)line([[x,-33],[x-10,33]],"#0c1827",10);
    for(const side of [-1,1])for(const x of [-252,36,191])
      disk(x,side*65,7,"#596e86","#fff",3);
  }
  box(-99,-40,85,80,16,"#12273b");
  line([[-75,-23],[-49,0],[-75,23]],cyan,13);
  disk(109,0,67,"#526881","#f8fcff",8);
  disk(109,0,55,ink);
  disk(109,0,38,dark,cyan,10);
  disk(109,0,22,"#101d32");disk(116,-8,8,"#a2dbea");
  box(214,-80,103,160,36,frame,ink,9);
  box(253,-63,56,126,22,ink);
  box(274,-48,16,96,8,cyan);
  for(const side of [-1,1])disk(239,side*50,9,light);
  ctx.restore();
}
