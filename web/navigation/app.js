import {sample,posture} from './gait.js'
import {teleop} from './teleop.js'
import {chart} from './map.js'
import {pageHeading,timeline} from '/workspace.js'
const heading=document.querySelector('.platform-head')?pageHeading:null
const el=id=>document.getElementById(id)
const text=(id,s)=>{el(id).textContent=s}
const simActions=document.querySelector('.simActions')
el('power').before(simActions,el('simReplayActions'))
if(document.body.classList.contains('standalone')){
  document.querySelector('.sample-link').href='http://127.0.0.1:8765/pointcloud'
  el('experiment').href='http://127.0.0.1:8765/simulation?mode=mujoco'
}
function feedbackPanel(open){
  el('feedback').hidden=!open
  el('showFeedback').setAttribute('aria-expanded',String(open))
}
el('showFeedback').onclick=()=>feedbackPanel(el('feedback').hidden)
el('closeFeedback').onclick=()=>{feedbackPanel(false);el('showFeedback').focus()}
document.addEventListener('pointerdown',e=>{
  if(!el('feedback').hidden&&!e.target.closest('#feedback,#showFeedback'))feedbackPanel(false)
  if(!el('layerMenu').hidden&&!e.target.closest('#layerMenu,#layers'))closeLayers()
})
function closeLayers(){
  el('layerMenu').hidden=true
  el('layers').setAttribute('aria-expanded','false')
}
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){feedbackPanel(false);closeLayers()}
})
const n=(v,k=2)=>Number.isFinite(v)?v.toFixed(k):'—'
const deg=h=>Math.round(Math.atan2(Math.sin(h),Math.cos(h))*180/Math.PI)
const phases={manual:'遥操作',offline:'待启动',boot:'启动中',mapping:'建图中',localizing:'定位中',ready:'待命',planning:'规划中',
  preview:'已规划',starting:'启动跟踪',running:'导航中',braking:'制动中',arrived:'已到达',blocked:'未通过',
  paused:'已暂停',stopping:'关闭中',error:'运行异常'}
let live={},shown={},watch=null,pending=null,busy=false,polling=false
let recording=null,playing=false,cursor=0,player=null,replaying=false,world=null,notice='',failed=false
let navStart=0,recordingId=null
let selected=[5,0,Math.PI/2],latestFrame=''
const mapper=chart(point,obstacle)
const inflight=()=>['boot','mapping','localizing','planning','starting','braking','stopping'].includes(live.phase)
const sameGoal=()=>live.goal&&selected.every((v,i)=>Math.abs(v-live.goal[i])<1e-5)

let manual=!['/lab','/navigation','/'].includes(location.pathname)&&location.hash!=='#nav'
let restarting=false,capturing=false,clip=[],demo=null,segmentStart=0
const movable=()=>!restarting&&live.active&&!failed&&!replaying&&!['boot','mapping','localizing','stopping','error'].includes(live.phase)
function switchMode(value){
  manual=value
  el('manual').setAttribute('aria-pressed',value)
  el('auto').setAttribute('aria-pressed',!value)
  el('device-controls').hidden=!value
  el('navForm').hidden=value
  text('taskTitle',value?'运动控制':'导航任务')
  if(location.pathname==='/simulation')history.replaceState(null,'',value?'/simulation':'/simulation#nav')
  if(world)view(value)
  controls()
}
function brake(){
  pending=null
  if(movable())act(()=>send('pause'))
}
const clearKeys=teleop({
  available:movable,act,
  drive:params=>send('drive',params),
  takeover(){
    pending=null;notice=''
    if(!manual)switchMode(true)
  },
  stop:brake
})
el('manual').onclick=()=>{
  pending=null
  if(!manual&&movable()&&['running','starting','planning','preview'].includes(live.phase))brake()
  switchMode(true)
}
el('auto').onclick=()=>{clearKeys();switchMode(false)}
el('launch').onclick=()=>{notice='';act(()=>send('launch'))}
el('experiment').onclick=()=>{
  clearKeys()
  if(movable())brake()
}
el('restart').onclick=()=>{
  clearKeys()
  pending=null
  finishCapture()
  act(async()=>{restarting=await send('shutdown')})
}
const archive=await import('/archive.js').then(m=>m.recorder(el('capture'),finishCapture))
function finishCapture(){
  archive.stop()
  capturing=false
  text('captureLabel','开始录制')
  el('capture').classList.remove('on')
}
el('capture').onclick=()=>{
  if(capturing)finishCapture()
  else{
    clip=[];capturing=true
    archive.start(manual?'manual':'auto')
    text('captureLabel','结束录制');el('capture').classList.add('on')
  }
  controls()
}
el('recent').onclick=()=>{
  if(!clip.length)return
  if(clip[0].elapsed){
    const first=clip[0].elapsed
    for(const f of clip)f.elapsed-=first
  }
  replay(clip,0)
}
function feedback(s){
  if(!s.motion){el('angles').replaceChildren();text('sensor','');return}
  const {joints,height}=posture(s)
  const labels=['右前','左前','右后','左后']
  if(!el('angles').childElementCount){
    for(const label of labels){
      const span=document.createElement('span'),name=document.createElement('strong')
      name.textContent=label
      span.append(name,document.createTextNode(''))
      el('angles').append(span)
    }
  }
  labels.forEach((_,i)=>el('angles').children[i].lastChild.data=joints.slice(i*3,i*3+3).map(v=>n(v*180/Math.PI,1)+'°').join(' / '))
  const ranges=s.scan?.filter(v=>v>0)||[]
  text('sensor','髋 / 大腿 / 小腿　腿部高度 '+n(height*100,1)+' cm　最近激光 '+(ranges.length?n(Math.min(...ranges)):'—')+' m')
}
function phaseMessage(){
  if(notice)return notice
  if(restarting)return '正在重置实验场并重新定位…'
  if(replaying)return ''
  if(live.note)return live.note
  if(manual&&movable())return live.down?'已趴下':''
  if(pending&&live.phase==='offline')return '正在启动本机仿真…'
  if(live.phase==='boot')return `正在启动 ROS 2 和 MuJoCo · ${Math.floor(live.age||0)} 秒`
  if(live.phase==='preview'&&!sameGoal())return '目标已变化，原路径已失效。'
  return ''
}
function controls(){
  const active=live.active,run=live.phase==='running',resume=live.phase==='paused'&&sameGoal(),lock=busy||!live.phase
  el('restart').hidden=!active||replaying
  el('restart').disabled=lock||restarting||inflight()
  el('launch').hidden=!!active||replaying||restarting
  el('launch').disabled=lock||failed
  for(const b of el('device-controls').querySelectorAll('button:not(#launch)'))b.disabled=!movable()
  el('capture').disabled=!capturing&&!movable()
  el('recent').disabled=capturing||replaying||!clip.length||(active&&!['ready','paused','arrived','blocked'].includes(live.phase))
  el('power').hidden=!active
  text('power','结束仿真')
  el('power').disabled=lock||live.phase==='stopping'
  el('rebuild').disabled=lock||active||replaying
  el('clear').disabled=replaying||lock||!live.crate||inflight()
  el('clear').hidden=!live.crate
  el('box').disabled=manual||lock||!active||inflight()||replaying||live.phase==='arrived'
  el('replay').disabled=active||replaying||!demo
  text('plan',pending&&!pending.execute||live.phase==='planning'?'规划中…':'预览路径')
  text('go',run?'暂停':resume?'继续导航':sameGoal()&&live.phase==='preview'?'开始导航':'运行导航')
  el('go').dataset.pause=run
  el('go').disabled=lock||inflight()||!!pending||failed||live.phase==='manual'||replaying
  el('plan').disabled=el('go').disabled||run
  el('cancel').hidden=replaying||!pending&&(!active||!live.goal||live.phase==='arrived')
  el('cancel').disabled=lock
  el('goal').disabled=el('yaw').disabled=replaying||run||!!pending||inflight()
  el('message').dataset.error=!!notice||live.phase==='error'||live.phase==='blocked'
  const message=phaseMessage()
  el('message').hidden=!message
  text('message',message)
  text('target','X '+n(selected[0])+'　Y '+n(selected[1])+' m')
  text('source',failed?'连接中断':replaying?(recording===clip?'本次回放':'实录回放')+' · '+(playing?'播放中':cursor===recording.length-1?'已结束':'已暂停'):
    active?(live.phase==='mapping'?'实时建图':'实时仿真'):live.map?'已保存的地图':'待建图')
  el('source').dataset.live=!!active&&!failed&&!replaying
}
function paint(s,force=false){
  if(!s?.phase)return
  sample(s,shown)
  feedback(s)
  shown=s
  const p=s.pose
  text('phase',(replaying?'回放 · ':'')+(phases[s.phase]||'—'));el('phase').dataset.phase=s.phase
  el('empty').hidden=!!s.map
  text('coords',p?'X '+n(p[0])+'　Y '+n(p[1])+' m':'—')
  text('heading',p?'航向 '+deg(p[2])+'°':'—')
  text('resolution',s.map?'SLAM Toolbox · '+n(s.map.res,2)+' m/格':'SLAM Toolbox')
  text('speed',n(s.speed));text('spin',n(s.yaw_rate));text('travel',n(s.travel))
  text('sigma',s.uncertainty==null?'—':n(s.uncertainty*100,1))
  text('contacts',s.contacts??'—');text('clock',n(s.t,1))
  if(!replaying&&!live.active){
    for(const id of ['speed','spin','travel','sigma','contacts','clock'])text(id,'—')
  }
  el('metrics').hidden=!replaying&&(!live.active||live.phase==='boot')
  const length=s.path?.reduce((sum,q,i,list)=>i?sum+Math.hypot(q[0]-list[i-1][0],q[1]-list[i-1][1]):0,0)
  text('distance',length?'路径 '+n(length)+' m':'')
  const goal=s.phase==='mapping'||manual&&!replaying?null:replaying?s.goal||(recording===clip?null:[5,0,Math.PI/2]):selected
  mapper(s,goal)
  if(world){
    world.update(s,goal,force)
  }
  if(replaying)el('segment').value=cursor<navStart?'map':'nav'
  controls()
}
function fail(msg){notice=msg;pending=null;controls()}
async function send(op,params={}){
  if(busy)return false
  busy=true
  controls()
  try{
    const result=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:AbortSignal.timeout(2500),body:JSON.stringify({op,run:live.run,revision:live.revision,
        sent_ms:Date.now(),...params})})
    const data=await result.json()
    if(!result.ok)throw Error(data.error||'操作被拒绝')
    if(data.revision!=null)live.revision=data.revision
    if(op!=='crate')watch=data.watch??null
    return true
  }catch(e){fail(e.message);return false}
  finally{busy=false;controls()}
}
let queue=Promise.resolve()
function act(task){
  queue=queue.then(async()=>{
    while(busy)await new Promise(r=>setTimeout(r,15))
    notice=''
    await task()
  }).catch(e=>fail(e.message))
}
async function plan(execute){
  leave()
  const target=[...selected]
  act(async()=>{
    if(!live.active){
      if(!await send('launch'))return
      pending={step:'launch',execute,target,start:performance.now()}
    }else if(execute&&sameGoal()&&live.phase==='preview')await send('go')
    else if(execute&&sameGoal()&&live.phase==='paused')await send('resume')
    else await submit(target,execute)
    controls()
  })
}
async function submit([x,y,a],execute){
  pending=null
  if(await send('plan',{x,y,yaw:deg(a)})&&execute)
    pending={step:'preview',start:performance.now(),target:[x,y,a]}
}
function advance(){
  if(!pending||busy)return
  if(live.phase==='error'||performance.now()-pending.start>180000){
    fail('任务未启动，请检查仿真环境状态');return
  }
  if(pending.step==='launch'&&live.phase==='ready')submit(pending.target,pending.execute)
  else if(pending.step==='preview'){
    if(live.phase==='preview'&&sameGoal()){
      pending=null;send('go')
    }else if(live.phase==='blocked')pending=null
  }
}
async function poll(){
  if(polling)return
  polling=true
  try{
    const headers=watch?{'X-Simulation-Watch':watch}:{}
    const r=await fetch('/api/state',{headers,signal:AbortSignal.timeout(2400)})
    if(!r.ok)throw Error('状态读取失败')
    const next=await r.json()
    if(!live.phase&&next.goal&&next.active){
      selected=[...next.goal]
      el('yaw').value=deg(selected[2])
      el('goal').value='custom'
    }
    if(next.revision<live.revision)return
    if(!live.phase&&next.active&&next.phase==='running')switchMode(false)
    if(!live.phase&&next.gait)el('gait').value=next.gait
    if(!next.active&&capturing)finishCapture()
    if(next.active&&next.truth&&next.frame!==live.frame&&capturing){
      if(!clip.length)segmentStart=next.t
      sample(next,live)
      const {local,global,cloud,...snapshot}=next
      clip.push({...snapshot,map:clip[0]?.map||next.map,elapsed:next.t-segmentStart})
      text('captureLabel','结束录制 · '+n(next.t-segmentStart,1)+' s')
      archive.push({...next,elapsed:next.t-segmentStart},manual?'manual':'auto')
      if(clip.length>1800)clip.shift()
    }
    live=next
    if(restarting&&!live.active&&!busy){
      restarting=false
      selected=[5,0,Math.PI/2];el('goal').selectedIndex=0;el('yaw').value=90
      await send('launch')
    }
    if(!live.active||['arrived','blocked','error'].includes(live.phase))watch=null
    if(live.phase==='mapping'||(recordingId&&live.id&&live.id!==recordingId)){
      if(replaying)leave()
      demo=null;recordingId=null
    }
    failed=live.active&&live.phase!=='boot'&&live.phase!=='stopping'&&live.age>4
    if(failed){fail('仿真反馈已过期');return}
    if(live.active&&replaying&&(recording!==clip||!['ready','paused','arrived','blocked'].includes(live.phase)))leave()
    if(!replaying){
      const key=[live.run,live.frame,live.phase,live.note].join('/')
      if(key!==latestFrame){latestFrame=key;paint(live)}else controls()
      advance()
    }
  }catch(e){failed=true;fail('服务已断开，请检查本机导航进程')}
  finally{polling=false}
}
function point(goal){
  if(manual||replaying||el('goal').disabled||!shown.map)return
  const [x,y]=goal,g=shown.map
  const i=Math.floor((x-g.x)/g.res),j=Math.floor((y-g.y)/g.res)
  if(i<0||j<0||i>=g.w||j>=g.h||atob(g.cells).charCodeAt(j*g.w+i)>24){
    fail('请在地图空闲区域选点');return
  }
  leave();notice=''
  selected=[x,y,deg(goal[2])*Math.PI/180];el('yaw').value=deg(goal[2]);el('goal').value='custom';paint(live,true)
}
function obstacle([x,y]){
  if(!el('box').disabled)act(()=>send('crate',{x,y}))
}
function leave(){
  if(replaying)heading?.('仿真实验')
  player?.dispose();player=null
  playing=replaying=false
  el('scrub').hidden=el('simReplayActions').hidden=true
  simActions.hidden=false
  if(live.phase)paint(live,true)
}
function replay(frames,start){
  if(!frames?.length||replaying||live.active&&frames!==clip)return
  recording=frames;navStart=start;cursor=-1
  notice=''
  if(recording!==clip){selected=[5,0,Math.PI/2];el('goal').selectedIndex=0;el('yaw').value=90}
  heading?.('仿真实验',recording===clip?'本次回放':'实录回放',leave)
  simActions.hidden=true
  el('segment').hidden=!navStart
  el('scrub').hidden=el('simReplayActions').hidden=false
  replaying=true
  const times=recording.map(f=>f.elapsed*1000)
  const changes=times.filter((_,i)=>i===0||recording[i].phase!==recording[i-1].phase)
  function render(ms){
    // Match the last recorded frame at this time even across gaps or backwards seeks.
    let low=0,high=times.length
    while(low<high){
      const mid=(low+high)>>>1
      if(times[mid]<=ms)low=mid+1
      else high=mid
    }
    const index=Math.max(0,low-1)
    if(cursor===index)return
    const snap=!playing||index!==cursor+1||cursor<0
    cursor=index
    el('previousScan').disabled=cursor===0
    el('nextScan').disabled=cursor===times.length-1
    paint(recording[cursor],snap)
  }
  function step(dir){
    const target=times[cursor+dir]
    if(target!=null)player.go(target)
  }
  player=timeline(el('transportBar'),times.at(-1),render,step,times[navStart],on=>{
    playing=on;controls()
  })
  player.tracks([['状态帧',times,'#245ace'],['阶段',changes,'#0b9281']])
  player.playAt(times[navStart])
}
el('power').onclick=()=>{clearKeys();finishCapture();leave();pending=null;act(()=>send(live.active?'shutdown':'launch'))}
el('plan').onclick=()=>plan(false)
el('go').onclick=()=>live.phase==='running'?act(()=>send('pause')):plan(true)
el('cancel').onclick=()=>{pending=null;if(live.goal)act(()=>send('cancel'));controls()}
el('clear').onclick=()=>act(()=>send('crate',{clear:true}))
el('rebuild').onclick=()=>{leave();act(()=>send('rebuild'))}
el('replay').onclick=()=>replay(demo,Math.max(0,demo?.findIndex(s=>s.phase!=='mapping')??0))
el('segment').onchange=e=>player?.playAt(recording[e.target.value==='map'?0:navStart].elapsed*1000)
el('leave').onclick=leave
el('goal').onchange=e=>{
  leave();notice=''
  if(e.target.value!=='custom'){
    const [x,y,a]=e.target.value.split(',').map(Number)
    selected=[x,y,a*Math.PI/180];el('yaw').value=a
  }
  paint(live,true)
}
el('yaw').onchange=e=>{
  leave();const a=e.target.valueAsNumber
  if(!Number.isFinite(a)||Math.abs(a)>180){e.target.value=deg(selected[2]);fail('朝向范围 −180° 到 180°');return}
  selected[2]=Math.round(a)*Math.PI/180;paint(live,true)
}
function view(v){
  if(!world||!shown.phase)return
  el('flat').setAttribute('aria-pressed',!v);el('space').setAttribute('aria-pressed',v)
  el('view').prepend(v?world.canvas:el('map'))
  el('world').prepend(v?el('map'):world.canvas)
  el('mapTools').hidden=v;closeLayers()
  text('twinTitle',v?'定位地图':'三维场景')
  text('twinMode',v?'map · AMCL':'AS2 · 运动学')
  world.toggle(v);paint(shown,true)
}
el('flat').onclick=()=>view(false);el('space').onclick=()=>view(true)
el('swapView').onclick=()=>view(el('space').getAttribute('aria-pressed')!=='true')
el('space').disabled=true
el('lens').disabled=true
import('./world.js').then(m=>m.world()).then(w=>{
  world=w;el('modelHint').hidden=true
  el('space').disabled=el('swapView').disabled=el('lens').disabled=false
  view(manual)
}).catch(()=>text('modelHint','三维模型不可用，二维地图仍可操作'))
switchMode(manual)
await poll()
if(world)view(manual)
setInterval(poll,100)
try{
  const response=await fetch('/api/replay')
  if(response.ok){
    const doc=await response.json()
    function expand(frames,layers,offset){
      let start
      return frames.map(f=>{
        for(const k of ['map','local','global'])if(f[k])layers[k]=f[k]
        if(!layers.map)return null
        start??=f.t
        return {...layers,...f,elapsed:offset+f.t-start}
      }).filter(Boolean)
    }
    const survey=expand(doc.survey||[],{},0)
    const nav=expand(doc.frames,live.id===doc.id?{map:live.map}:{},survey.length?survey.at(-1).elapsed+.4:0)
    recordingId=doc.id
    demo=nav.length?[...survey,...nav]:null
    demo?.forEach((s,i)=>sample(s,demo[i-1]))
    controls()
  }
}catch(e){console.error(e.message);demo=null}
