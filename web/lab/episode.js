// Synthetic controller data for the isolated preview. No device connections.
export function packet(frame,t,base,fault){
  const hand=()=>({pos:[0,0,0],quat:[0,0,0,1],valid:true,tracked:true,
    stick:[0,0],trigger:0,squeeze:0,primary:false,secondary:false,menu:false,stick_click:false})
  const data={left:hand(),right:hand(),head:hand(),frame,mono:t,state:'FOCUSED',space:'local'}
  const b=data[base],arm=data[base==='left'?'right':'left']
  if(frame>=3&&t<5.8){
    b.squeeze=arm.squeeze=1
    b.trigger=1
    if(frame>=5){
      const p=Math.max(0,Math.min(1,(t-.4)/5.2)),s=Math.sin(p*Math.PI)
      b.stick=[0,p<.28?.45:0]
      b.pos=[0,.06*s,0]
      b.quat=[.08*s,0,0,Math.sqrt(1-(.08*s)**2)]
      arm.pos=[.08*s,.12*s,-.18*s]
      arm.quat=[0,.2*s,0,Math.sqrt(1-(.2*s)**2)]
      arm.trigger=.85*s
      arm.stick=[p>.35&&p<.6?-.35:0,0]
    }
  }
  if(frame>6){
    if(fault==='focus')data.state='VISIBLE'
    if(fault==='order')data.frame=0
    for(const k of ['left','right'])if(fault===k||fault==='both')data[k].tracked=false
  }
  return data
}

const el=id=>document.getElementById(id)
let animation
export async function review(){
  const response=await fetch('/api/lab/episode')
  const doc=await response.json()
  if(!response.ok)throw Error(doc.error)
  cancelAnimationFrame(animation)
  const {scene,frames}=doc
  const cursor=el('cursor'),play=el('replay'),canvas=el('history'),ctx=canvas.getContext('2d')
  el('playback').hidden=false
  cursor.max=frames.length-1
  cursor.value=0
  let running=false
  function draw(){
    const n=Number(cursor.value),frame=frames[n],arm=frame.quest.arms[0]
    ctx.fillStyle='#f1f6fb';ctx.fillRect(0,0,900,265)
    const k=240/scene.height
    ctx.fillStyle='#bbcadc'
    for(const [x,y,u,v] of scene.walls)ctx.fillRect(10+x*k,250-(v+1)*k,(u-x+1)*k,(v-y+1)*k)
    const pos=s=>[10+(s.pose[0]+.5)*k,250-(s.pose[1]+.5)*k]
    const graph=(fn,color)=>{
      ctx.strokeStyle=color;ctx.lineWidth=4;ctx.beginPath()
      for(let i=0;i<=n;i++)ctx.lineTo(...fn(frames[i],i))
      ctx.stroke()
    }
    graph(pos,'#2760ce')
    ctx.fillStyle='#17469c';ctx.beginPath();ctx.arc(...pos(frame),9,0,2*Math.PI);ctx.fill()
    ctx.fillStyle='#506584';ctx.font='24px sans-serif';ctx.fillText('夹爪开度',420,45)
    graph((f,i)=>[420+450*i/Math.max(1,frames.length-1),225-150*f.quest.arms[0].gripper_fraction],'#078678')
    el('reviewInfo').textContent='只读回放 · '+frame.t.toFixed(2)+' s · '+frame.source+
      ' · '+Math.round(100*arm.gripper_fraction)+'% · '+scene.scene+' v'+scene.version
    play.textContent=running?'暂停回放':'播放'
  }
  cursor.oninput=()=>{running=false;cancelAnimationFrame(animation);draw()}
  play.onclick=()=>{
    if(running){cursor.oninput();return}
    if(cursor.value===cursor.max)cursor.value=0
    running=true
    const start=performance.now()-frames[Number(cursor.value)].t*1000
    const step=now=>{
      let n=Number(cursor.value)
      while(n+1<frames.length&&frames[n+1].t*1000<=now-start)n++
      cursor.value=n
      running=n+1<frames.length
      draw()
      if(running)animation=requestAnimationFrame(step)
    }
    animation=requestAnimationFrame(step)
  }
  draw()
}
