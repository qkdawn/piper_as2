import {packet,review} from './episode.js'
import {nav2} from './nav2.js'
const el=id=>document.getElementById(id)
const text=(id,v)=>el(id).textContent=v
const canvas=el('map'),ctx=canvas.getContext('2d')
let state,token,me,seq=0,busy=false,held=null,points=[],saved='',peerList='',logKey=''
const mine=()=>!!me&&state?.owner===me
let sampleStart=null,sampleFrame=0
const sampleRunning=()=>sampleStart!==null
const actions={acquire:'申请控制',release:'释放',handoff:'交接',preview:'预览',start:'执行',resume:'继续',pause:'暂停',
  takeover:'接管',input:'模拟输入',goal:'保存目标',remove_goal:'删除目标',zone:'保存区域',remove_zone:'删除区域',
  new:'新建场景',select:'切换地图',cancel:'取消任务',localize:'定位变化',obstacle:'临时障碍',
  mapping:'交换手柄',record:'开始录制',finish:'保存录制',nav_preview:'请求 Nav2 规划'}
function options(id,items){
  const select=el(id),old=select.value
  select.replaceChildren(...items.map(([value,name])=>new Option(name,value)))
  if(items.some(([v])=>String(v)===old))select.value=old
}
function draw(){
  const {map:m,pose,transient,preview}=state
  const u=canvas.width/m.width
  const xy=([x,y])=>[(x+.5)*u,(m.height-y-.5)*u]
  function box([x,y,r,t],color){
    ctx.fillStyle=color;ctx.fillRect(x*u,(m.height-1-t)*u,(r-x+1)*u,(t-y+1)*u)
  }
  function line(path,color,width){
    ctx.beginPath()
    for(const p of path)ctx.lineTo(...xy(p))
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineJoin='round';ctx.stroke()
  }
  function arrow(p,yaw,color,r){
    ctx.save();ctx.translate(...xy(p));ctx.rotate(-yaw)
    ctx.fillStyle=color;ctx.strokeStyle='#fff';ctx.lineWidth=3
    ctx.beginPath();ctx.moveTo(r,0);ctx.lineTo(-r*.72,-r*.74);ctx.lineTo(-r*.43,0)
    ctx.lineTo(-r*.72,r*.74);ctx.closePath();ctx.fill();ctx.stroke();ctx.restore()
  }
  box([0,0,m.width-1,m.height-1],'#435770')
  box([1,1,m.width-2,m.height-2],'#eef4fa')
  for(const z of m.zones)box(z.box,z.kind==='blocked'?'#ffc2c2':'#fadb94')
  for(let i=1;i<m.width;i++)line([[i-.5,.5],[i-.5,m.height-1.5]],'#cfdeea',1)
  for(let j=1;j<m.height;j++)line([[.5,j-.5],[m.width-1.5,j-.5]],'#cfdeea',1)
  for(const b of m.walls)box(b,'#435770')
  for(const p of transient)box([...p,...p],'#dd532d')
  if(preview)line(preview.points,'#2272dc',8)
  for(const [name,p] of Object.entries(m.goals)){
    arrow(p,p[2]*Math.PI/180,'#00886e',23)
    const [x,y]=xy(p)
    ctx.font='bold 24px "Microsoft YaHei",sans-serif'
    const w=ctx.measureText(name).width+22
    const a=Math.max(3,Math.min(x-w/2,canvas.width-w-3)),b=y>80?y-68:y+27
    ctx.fillStyle='#ffffffef';ctx.fillRect(a,b,w,38);ctx.fillStyle='#126a5d';ctx.fillText(name,a+11,b+28)
  }
  if(points.length===2)line(points,'#913db9',4)
  for(const p of points){
    ctx.beginPath();ctx.arc(...xy(p),14,0,Math.PI*2);ctx.strokeStyle='#913db9';ctx.lineWidth=5;ctx.stroke()
  }
  arrow(pose,pose[2],'#1659e8',35)
}
function render(){
  const {map:m,pose,source,clients,owner,goal,phase,preview,localized}=state
  if(saved!==m.id){
    saved=m.id;points=[]
    options('version',state.versions.map(v=>[v.id,v.scene+' · v'+v.version]))
    el('version').value=saved
    options('target',Object.entries(m.goals).map(([n,p])=>[n,n+' · '+p[2]+'°']))
    options('zone',m.zones.map((z,i)=>[i,(z.kind==='blocked'?'禁行':z.speed+' m/s')+' · '+z.box.join(',')]))
    text('scale',m.resolution+' m / 格')
    tool()
  }
  const names=clients.map(c=>c.id).join(',')
  if(names!==peerList){
    peerList=names
    options('other',clients.filter(c=>c.id!==me).map(c=>[c.id,c.name]))
  }
  const ownerName=clients.find(c=>c.id===owner)?.name
  text('identity',(clients.find(c=>c.id===me)?.name||'本页')+' · '+(mine()?'控制中':'观察中'))
  text('operator',clients.length+' 人在线　'+(owner?'操作员 '+ownerName:'控制权空闲'))
  text('reason',state.reason)
  text('location',localized?'模拟定位有效':'定位丢失')
  text('localize',localized?'模拟定位丢失':'恢复模拟定位')
  text('position',pose.slice(0,2).map(x=>((x+.5)*m.resolution).toFixed(2)).join(' , ')+' m　'+Math.round(pose[2]*180/Math.PI)+'°')
  text('distance',preview?'离线 A* · '+preview.goal.name+' · '+preview.length_m.toFixed(2)+' m':
    goal?'已保留目标 · '+goal.name:'选择目标后可预览路径')
  for(const b of document.querySelectorAll('.lab .main button'))b.disabled=!mine()
  el('acquire').disabled=!!owner
  el('handoff').disabled=!mine()||!el('other').value
  el('start').disabled=!mine()||!!goal||source!=='idle'||!preview||preview.goal.name!==el('target').value
  el('preview').disabled=!mine()||!localized||!!goal||source!=='idle'||!el('target').value
  el('resume').disabled=!mine()||phase!=='paused'||!localized||source!=='idle'
  el('pause').disabled=!mine()||source==='idle'
  el('cancel').disabled=!mine()||(!goal&&!preview)
  for(const b of document.querySelectorAll('[data-v]'))b.disabled=!mine()||!localized||!['idle','browser'].includes(source)
  if(!mine()){held=null;sampleStart=null}
  const q=state.quest,arm=q.arms[0],rec=state.recording
  el('mapping').value=q.base_hand
  el('mapping').disabled=!mine()||source!=='idle'||sampleRunning()
  el('sample').disabled=!mine()||!localized||!['idle','quest'].includes(source)
  text('sample',sampleRunning()?'停止样例':'播放手柄样例')
  text('tracking',['left','right'].map((k,i)=>(i?'右':'左')+(q.tracked[i]?(q.engaged.includes(k)?'接合':'追踪'):'未追踪')).join(' · '))
  text('bodyPose',q.body_delta.map((v,i)=>i?(v*180/Math.PI).toFixed(1)+'°':(v*100).toFixed(1)+' cm').join(' / '))
  text('endPose',arm.xyz_m.map(x=>(x*100).toFixed(1)).join(' / '))
  text('gripper',Math.round(100*arm.gripper_fraction)+'%')
  el('jaw').value=arm.gripper_fraction
  text('count',rec.error||(rec.active?'录制中 · ':'')+rec.count+' 帧')
  el('record').disabled=!mine()||rec.active
  el('finish').disabled=!mine()||(!rec.active&&!rec.error)
  el('review').disabled=el('replay').disabled=false
  link.update(mine()&&source==='idle')
  const key=JSON.stringify(state.events)
  if(key!==logKey){
    logKey=key
    el('events').replaceChildren(...state.events.slice().reverse().map(e=>{
      const li=document.createElement('li')
      li.textContent=new Date(e.at).toLocaleTimeString('zh-CN',{hour12:false})+'　'+(actions[e.op]||e.op)+'　·　'+e.by
      return li
    }))
  }
  draw()
}
async function send(op,fields={}){
  if(busy)return
  busy=true
  try{
    const response=await fetch('/api/lab',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:AbortSignal.timeout(1400),body:JSON.stringify({op,token,generation:state?.generation,
        seq:++seq,sent_ms:Date.now(),version:state?.map.id,...fields})})
    const data=await response.json()
    if(data.token){token=data.token;me=data.id}
    if(data.map){state=data;render()}
    if(!response.ok){
      if(data.error?.includes('重新加入'))token=undefined
      throw Error(data.error||'请求被拒绝')
    }
    if(!['observe','heartbeat'].includes(op))text('error','')
    return true
  }catch(e){
    held=null;sampleStart=null;text('error',e.message)
    if(!state||e.name==='TimeoutError'||e.name==='TypeError'){
      text('identity','连接中断 · 状态过期')
      for(const b of document.querySelectorAll('.lab .main button'))b.disabled=true
    }
    return false
  }finally{busy=false}
}
function command(op,fields={}){
  const generation=state?.generation,version=state?.map.id
  function run(){
    if(state?.generation!==generation||state?.map.id!==version)return
    if(busy){setTimeout(run,15);return}
    send(op,fields)
  }
  run()
}
function tool(){
  points=[]
  const t=el('tool').value,goal=t==='goal'
  el('name').hidden=el('angle').hidden=el('remove').hidden=!goal
  el('limit').hidden=t!=='slow'
  text('picked',goal||t==='obstacle'?'在地图上选点':'点击矩形两个对角')
  text('save',t==='obstacle'?'切换临时障碍':'保存为新版本')
  if(state)draw()
}
canvas.onclick=e=>{
  if(!state)return
  const r=canvas.getBoundingClientRect(),m=state.map
  const p=[Math.floor((e.clientX-r.left)/r.width*m.width),m.height-1-Math.floor((e.clientY-r.top)/r.height*m.height)]
  if(points.length===2||['goal','obstacle'].includes(el('tool').value))points=[]
  points.push(p);text('picked',points.map(p=>p.join(', ')).join(' → '));draw()
}
el('tool').onchange=tool
el('target').onchange=render
el('save').onclick=()=>{
  const [point,b]=points,kind=el('tool').value
  if(!point||(!['goal','obstacle'].includes(kind)&&!b)){text('error','请先在图上选好位置');return}
  if(kind==='goal')command('goal',{name:el('name').value,point,yaw:el('yaw').valueAsNumber})
  else if(kind==='obstacle')command('obstacle',{point})
  else command('zone',{kind,a:point,b,speed:el('speed').valueAsNumber})
}
el('new').onclick=()=>command('new',{name:el('scene').value})
el('loadMap').onclick=()=>command('select',{id:el('version').value})
el('localize').onclick=()=>command('localize',{valid:!state.localized})
el('removeZone').onclick=()=>command('remove_zone',{index:el('zone').selectedIndex})
el('remove').onclick=()=>command('remove_goal',{name:el('target').value})
for(const op of ['acquire','release','pause','cancel','takeover','resume','start','preview']){
  el(op).onclick=()=>{held=null;sampleStart=null;command(op,{name:el('target').value})}
}
el('handoff').onclick=()=>{sampleStart=null;command('handoff',{to:el('other').value})}
el('mapping').onchange=()=>command('mapping',{base_hand:el('mapping').value})
el('sample').onclick=()=>{
  if(sampleRunning()){sampleStart=null;command('pause');return}
  sampleStart=performance.now();sampleFrame=0;tick()
}
for(const op of ['record','finish'])el(op).onclick=()=>command(op)
el('review').onclick=()=>review().catch(e=>text('error',e.message))
function stop(){
  if(held||sampleRunning()){held=null;sampleStart=null;command('pause')}
}
function tick(){
  if(!token)send('join',{name:'终端 '+crypto.randomUUID().slice(0,4)})
  else if(sampleRunning()&&mine()){
    if(busy)return
    const t=(performance.now()-sampleStart)/1000
    if(t>6){stop();return}
    send('input',{source:'quest',packet:packet(++sampleFrame,t,state.quest.base_hand,el('fault').value)})
  }
  else if(held&&mine())send('input',{source:'browser',velocity:held})
  else send(mine()?'heartbeat':'observe')
}
for(const b of document.querySelectorAll('[data-v]')){
  b.onpointerdown=e=>{
    if(!mine()||held||e.button!==0)return
    b.setPointerCapture(e.pointerId);held=b.dataset.v.split(',').map(Number);tick()
  }
  b.onlostpointercapture=b.onpointercancel=b.onpointerup=stop
}
window.addEventListener('blur',stop)
document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()})
const link=nav2(command)
tick()
setInterval(tick,100)
