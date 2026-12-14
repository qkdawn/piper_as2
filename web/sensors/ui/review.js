import {gridTile} from './scene.js'
import {orbit} from './orbit.js'
import {icon} from '/workspace.js'
import {request,cloud} from './api.js'
import {node,el,btn,props,fields,toast} from './library.js'

function surface(dom,interactive){
  const canvas=node('canvas'),ctx=canvas.getContext('2d')
  dom.replaceChildren(canvas)
  let z=1,x=0,y=0,orbitView,drag,grid,data,box,measuring=false,marks=[],track=true,dim=2,dead=false
  const label=node('output')
  if(interactive)dom.append(label)
  function draw(){
    const w=dom.clientWidth,h=dom.clientHeight
    if(dead||!w||!h)return
    const d=Math.min(2,devicePixelRatio)
    canvas.width=w*d;canvas.height=h*d;ctx.scale(d,d)
    const cx=w/2+x,cy=h/2+y
    if(dim===2&&grid){
      const g=grid,s=Math.min((w-30)/g.width,(h-30)/g.height)*z
      const l=cx-g.width*s/2,b=cy+g.height*s/2,k=s/g.resolution
      box={l,b,k}
      ctx.imageSmoothingEnabled=false
      ctx.drawImage(g.tile,l,b-g.height*s,g.width*s,g.height*s)
      function path(points,color,r){
        const c=Math.cos(g.yaw),s=Math.sin(g.yaw)
        points=points.map(([u,v])=>{
          const a=u-g.origin[0],b=v-g.origin[1]
          return [g.origin[0]+a*c+b*s,g.origin[1]-a*s+b*c]
        })
        ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2
        for(const [u,v] of points)ctx.lineTo(l+(u-g.origin[0])*k,b-(v-g.origin[1])*k)
        ctx.stroke();ctx.fillStyle=color
        if(r)for(const [u,v] of points){ctx.beginPath();ctx.arc(l+(u-g.origin[0])*k,b-(v-g.origin[1])*k,r,0,Math.PI*2);ctx.fill()}
      }
      if(track)path(g.track||[],'#2063e1')
      path(marks,'#e27512',4)
      if(marks.length===2)label.textContent='距离 '+Math.hypot(marks[1][0]-marks[0][0],marks[1][1]-marks[0][1]).toFixed(3)+' m'
      return
    }
    if(!data?.length)return
    const az=orbitView?orbitView.azimuth+Math.PI/2:.49,tilt=orbitView?.elevation??.58
    const co=Math.cos(az),si=Math.sin(az),st=Math.sin(tilt),ct=Math.cos(tilt),pts=[]
    for(let i=0;i<data.length;i+=3){
      const a=data[i],b=data[i+1],c=data[i+2]
      if(Number.isFinite(a+b+c))pts.push([co*a+si*b,st*(si*a-co*b)-ct*c,c])
    }
    if(!pts.length)return
    const ranges=[0,1,2].map(j=>{
      const vs=pts.map(p=>p[j]).sort((a,b)=>a-b)
      const n=grid?0:Math.floor(vs.length*.005)
      return [(vs[n]+vs[vs.length-1-n])/2,Math.max(.01,vs[vs.length-1-n]-vs[n])]
    })
    const [[a,dx],[b,dy],[c,dz]]=ranges,k=.83*z*Math.min(w/dx,h/dy)
    const palette=Array.from({length:64},(_,j)=>'hsl('+(201-j*1.9)+' 90% 63%)')
    for(const [u,v,t] of pts){
      ctx.fillStyle=palette[Math.min(63,Math.max(0,Math.floor(32+(t-c)/dz*63)))]
      ctx.fillRect(cx+(u-a)*k,cy+(v-b)*k,1.8,1.8)
    }
  }
  function reset(){
    z=1;x=y=0;marks=[];label.textContent=''
    if(interactive&&dim===3&&!orbitView){
      orbitView=orbit(canvas,()=>{z=1/orbitView.controls.getDistance();draw()},[.49-Math.PI/2,.58],[1/30,10],[-1.57,1.57])
    }
    if(orbitView){
      orbitView.controls.enabled=dim===3
      orbitView.reset()
    }
    draw()
  }
  const resize=new ResizeObserver(draw)
  resize.observe(dom)
  if(interactive){
    const xy=e=>{
      const a=(e.offsetX-box.l)/box.k,b=(box.b-e.offsetY)/box.k,c=Math.cos(grid.yaw),s=Math.sin(grid.yaw)
      return [grid.origin[0]+a*c-b*s,grid.origin[1]+a*s+b*c]
    }
    canvas.onwheel=e=>{if(dim===3)return;e.preventDefault();z=Math.max(.1,Math.min(30,z*Math.exp(-e.deltaY*.001)));draw()}
    canvas.onpointerdown=e=>{
      if(dim===3&&!e.shiftKey)return
      if(dim===2&&measuring&&box){if(marks.length===2)marks=[];marks.push(xy(e));draw();return}
      drag=[e.clientX,e.clientY];canvas.setPointerCapture(e.pointerId)
    }
    canvas.onlostpointercapture=canvas.onpointerup=()=>{drag=null}
    canvas.onpointermove=e=>{
      if(drag){
        const dx=e.clientX-drag[0],dy=e.clientY-drag[1]
        x+=dx;y+=dy
        drag=[e.clientX,e.clientY];draw()
      }
      if(dim===2&&box&&marks.length!==2)label.textContent=xy(e).map((n,i)=>'XY'[i]+' '+n.toFixed(2)).join('　')+' m　'+Math.round(z*100)+'%'
    }
    canvas.ondblclick=reset
  }
  return {
    grid(g){
      const tile=gridTile(g,0xff614324,0xffdfd4ca)
      grid={...g,tile};dom.classList.add('light');draw()
    },
    cloud(points){
      data=points;dim=3;dom.classList.remove('light');reset()
    },
    dimension(n){dim=n;measuring=false;dom.classList.toggle('light',dim===2);reset()},
    track(on){track=on;draw()},measure(on){measuring=on;marks=[];label.textContent='';draw()},
    reset,dispose(){dead=true;orbitView?.controls.dispose();resize.disconnect();canvas.remove();label.remove()}
  }
}
function sample(raw){
  const stride=Math.max(1,Math.ceil(raw.length/180000))*3
  const points=new Float32Array(Math.ceil(raw.length/stride)*3)
  for(let i=0,j=0;i<raw.length;i+=stride,j+=3)points.set(raw.subarray(i,i+3),j)
  return points
}
export function preview(dom,r,interactive){
  dom.classList.remove('light')
  const s=surface(dom,interactive),ac=new AbortController()
  const job=r.hasGrid===false?cloud('/maps/cloud?id='+r.id,ac.signal).then(points=>s.cloud(sample(points))):
    r.type==='map'?request('/maps/grid?id='+r.id,null,ac.signal).then(s.grid):
    r.type==='bag'?cloud('/library/preview?dataset='+r.id,ac.signal).then(s.cloud):
    request('/simulation/read?id='+r.id+'&at=0',null,ac.signal).then(d=>{
      const scan=d.frames[0]?.scan
      if(!scan?.length)throw Error()
      s.cloud(scan.flatMap((v,i)=>[v*Math.cos(i*2*Math.PI/scan.length),v*Math.sin(i*2*Math.PI/scan.length),0]))
    })
  job.catch(()=>{if(!ac.signal.aborted)dom.innerHTML=icon(r.type==='map'?'map':r.type==='bag'?'scan':'lab',44)})
  return ()=>{ac.abort();s.dispose()}
}

export function mapReview(parent,r){
  const ac=new AbortController()
  parent.innerHTML='<div class="reviewTools"></div><div class="mapReview"></div><aside><h2>地图信息</h2><dl></dl></aside>'
  const tools=parent.firstChild,view=surface(parent.children[1],true)
  let grid,points,track=true,measure=false
  const two=btn('二维栅格',()=>change(2)),three=btn('三维点云',()=>change(3))
  const measureBtn=btn('测距',()=>{
    measure=!measure;measureBtn.setAttribute('aria-pressed',measure);view.measure(measure)
  })
  const route=btn('轨迹',()=>{track=!track;view.track(track);route.setAttribute('aria-pressed',track)})
  route.setAttribute('aria-pressed',true);route.hidden=true
  const toggle=node('div',null,'ws-switch')
  toggle.setAttribute('role','group');toggle.setAttribute('aria-label','地图视图')
  toggle.append(two,three)
  two.disabled=r.hasGrid===false
  three.disabled=!r.hasCloud
  const actions=node('div',null,'mapReviewActions')
  actions.setAttribute('role','group');actions.setAttribute('aria-label','地图工具')
  const reset=btn('复位',view.reset)
  reset.title='重置视角'
  for(const [b,key] of [[route,'trail'],[measureBtn,'ruler'],[reset,'reset']])
    b.insertAdjacentHTML('afterbegin',icon(key,16))
  actions.append(route,measureBtn,reset)
  tools.append(toggle,actions)
  function change(n){
    two.setAttribute('aria-pressed',n===2);three.setAttribute('aria-pressed',n===3)
    measure=false;measureBtn.setAttribute('aria-pressed',false);measureBtn.hidden=n!==2
    route.hidden=n!==2||!grid?.track?.length
    view.dimension(n)
    if(n===3&&!points){
      three.disabled=true
      cloud('/maps/cloud?id='+r.id,ac.signal).then(raw=>{
        points=sample(raw)
        if(three.getAttribute('aria-pressed')==='true')view.cloud(points)
      }).catch(e=>{if(!ac.signal.aborted){toast(e.message);if(!two.disabled)change(2)}}).finally(()=>three.disabled=false)
    }
  }
  change(two.disabled?3:2)
  if(two.disabled)props(parent.querySelector('dl'),{地图名称:r.name,格式:r.format,创建时间:fields(r)['创建时间']})
  else request('/maps/grid?id='+r.id,null,ac.signal).then(g=>{
    grid=g;view.grid(g)
    if(three.getAttribute('aria-pressed')==='true')view.dimension(3)
    else route.hidden=!grid.track?.length
    const f=fields(r)
    props(parent.querySelector('dl'),{地图名称:r.name,建图方式:f['建图方式'],分辨率:g.resolution*100+' cm',地图尺寸:f['地图尺寸'],坐标系:'map',偏航角:+(g.yaw*180/Math.PI).toFixed(3)+'°',原点:g.origin.map(n=>+n.toFixed(4)).join(' , ')+' m',创建时间:f['创建时间'],来源录包:r.source})
  }).catch(e=>{if(!ac.signal.aborted)toast(e.message)})
  return ()=>{ac.abort();view.dispose()}
}
