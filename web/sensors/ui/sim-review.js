import {timeline} from '/workspace.js'
import {world} from './world.js'
import {request} from './api.js'
import {node,btn,props,fields,toast} from './library.js'

function paint(canvas,s){
  const w=canvas.width=canvas.clientWidth*1.5,h=canvas.height=canvas.clientHeight*1.5
  if(!w||!h)return
  const ctx=canvas.getContext('2d'),[x,y,yaw]=s.truth
  const scale=Math.min(w/14,h/10)
  ctx.fillStyle='#13263d';ctx.fillRect(0,0,w,h)
  ctx.translate(w/2,h/2);ctx.scale(scale,-scale);ctx.translate(-x,-y)
  ctx.lineWidth=1/scale
  for(let i=-18;i<=18;i++){
    ctx.strokeStyle='#263c56';ctx.beginPath();ctx.moveTo(x+i,y-18);ctx.lineTo(x+i,y+18);ctx.moveTo(x-18,y+i);ctx.lineTo(x+18,y+i);ctx.stroke()
  }
  ctx.fillStyle='#8ca1bc'
  for(const [a,b,c,d] of s.walls)ctx.fillRect(a,b,c-a,d-b)
  for(const [path,color] of [[s.path,'#6c98ff'],[s.trail,'#37d6ce']]){
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=3/scale
    for(const [a,b] of path)ctx.lineTo(a,b)
    ctx.stroke()
  }
  ctx.translate(x,y);ctx.rotate(yaw)
  ctx.fillStyle='#3edccb'
  s.scan.forEach((r,i)=>{const t=2*Math.PI*i/s.scan.length-Math.PI;ctx.fillRect(r*Math.cos(t),r*Math.sin(t),.04,.04)})
  ctx.fillStyle='white';ctx.beginPath();ctx.moveTo(.32,0);ctx.lineTo(-.19,.19);ctx.lineTo(-.12,0);ctx.lineTo(-.19,-.19);ctx.fill()
}
export function simReview(parent,r){
  parent.innerHTML='<div class="reviewTools"><div class="ws-switch"></div><select aria-label="视角"><option value="follow">跟随</option><option value="free">自由视角</option><option value="top">俯视</option></select></div><div id="view"><div id="world"></div><canvas id="simMap" hidden></canvas></div><aside><h2>实验状态</h2><dl></dl><h2>事件</h2><div class="simEvents"></div></aside><div id="transportBar"></div>'
  const view=parent.querySelector('#world'),map=parent.querySelector('#simMap'),lens=parent.querySelector('select'),panel=parent.querySelector('dl')
  const ac=new AbortController(),stop=ac.signal
  let scene,page,s,player,busy,last=0
  const two=btn('二维地图',()=>change(true)),three=btn('三维场景',()=>change(false))
  parent.querySelector('.ws-switch').append(two,three)
  function change(flat){
    view.hidden=lens.hidden=flat;map.hidden=!flat
    two.setAttribute('aria-pressed',flat);three.setAttribute('aria-pressed',!flat)
    if(s)show(s)
  }
  function show(frame){
    s=frame
    if(!map.hidden)paint(map,s)
    else scene?.update(s,s.goal,true)
    const [x,y,a]=s.truth
    const v=s.motion?.vx
    props(panel,{实验类型:fields(r)['实验类型'],帧序号:s.frame,仿真时间:s.elapsed.toFixed(2)+' s',
      'X / Y':x.toFixed(2)+' / '+y.toFixed(2)+' m',航向:(a*180/Math.PI).toFixed(1)+'°',
      速度:Number.isFinite(v)?Math.hypot(v,s.motion.vy).toFixed(2)+' m/s':'—',姿态来源:s.angles?'物理反馈':'运动学估计',接触数:s.contacts,录制模式:r.format})
  }
  async function update(ms){
    last=ms
    if(busy||stop.aborted)return
    if(!page||ms<page.frames[0].elapsed*1000||ms>page.frames.at(-1).elapsed*1000&&page.start+page.frames.length<=r.frames){
      busy=true
      try{
        const data=await request('/simulation/read?id='+r.id+'&at='+ms,null,stop)
        if(stop.aborted)return
        if(!page){
          for(const [at,name] of data.events)parent.querySelector('.simEvents').append(btn((at/1000).toFixed(2)+' s　'+name,()=>player.go(at),'event'))
          player.tracks([['事件',data.events.map(e=>e[0]),'#e69932']])
        }
        page=data
        for(const f of page.frames){
          for(const key of ['walls','path','trail','scan'])if(!Array.isArray(f[key]))f[key]=[]
          f.motion??={vx:0,vy:0,w:0,phase:0,hz:1,down:0}
        }
      }catch(e){if(!stop.aborted)toast(e.message);return}finally{busy=false}
      if(ms!==last){update(last);return}
    }
    const frame=page.frames.findLast(f=>f.elapsed*1000<=ms+.0001)||page.frames[0]
    if(s!==frame)show(frame)
    parent.querySelector('#previousScan').disabled=ms<=0
    parent.querySelector('#nextScan').disabled=ms>=r.seconds*1000
  }
  change(false)
  player=timeline(parent.lastElementChild,r.seconds*1000,update,dir=>{
    if(!s)return
    const f=page.frames[page.frames.indexOf(s)+dir]
    player.go(f?f.elapsed*1000:player.time()+dir)
  })
  world(view,lens).then(v=>{if(stop.aborted){v.dispose();return}scene=v;if(s)show(s)}).catch(()=>{if(!stop.aborted){three.disabled=true;change(true)}})
  player.draw()
  return ()=>{ac.abort();player.dispose();scene?.dispose()}
}
