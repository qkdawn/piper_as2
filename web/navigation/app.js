import {chart} from './map.js'
const el=id=>document.getElementById(id)
const text=(id,s)=>{el(id).textContent=s}
const n=(v,k=2)=>Number.isFinite(v)?v.toFixed(k):'—'
const deg=h=>Math.round(Math.atan2(Math.sin(h),Math.cos(h))*180/Math.PI)
const phases={offline:'待启动',boot:'启动中',mapping:'建图中',localizing:'定位中',ready:'待命',planning:'规划中',
  preview:'已规划',starting:'启动跟踪',running:'导航中',braking:'制动中',arrived:'已到达',blocked:'未通过',
  paused:'已暂停',stopping:'关闭中',error:'运行异常'}
let live={},shown={},auth={},token,me,seq=0,pending=null,busy=false,polling=false
let recording=null,playing=false,cursor=0,since=0,replaying=false,world=null,notice='',failed=false
let navStart=0,recordingId=null
let selected=[5,0,Math.PI/2],lastPaint=0,latestFrame=''
const mine=()=>me&&auth.owner===me
const owned=()=>auth.owner&&!mine()
const mapper=chart(point,obstacle)
const inflight=()=>['boot','mapping','localizing','planning','starting','braking','stopping'].includes(live.phase)
const sameGoal=()=>live.goal&&selected.every((v,i)=>Math.abs(v-live.goal[i])<1e-5)

function phaseMessage(){
  if(notice)return notice
  if(owned())return '另一个窗口正在操作仿真。关闭那个窗口或暂停任务后可在这里继续。'
  if(replaying&&shown.phase==='mapping')return '巡回扫描建图。建图完成后，仿真底盘将回到初始位姿，重新开始定位。'
  if(replaying)return navStart?'下方选择「扫描建图」可从头看。点击运行导航可实时重跑。':'闭环实录 · 点击运行导航可实时重跑。'
  if(live.note)return live.note
  if(pending)return '正在准备任务，请保持页面打开。'
  return ({offline:'选择目标后点击「运行导航」，或先预览路径。',boot:'正在启动本机仿真，首次启动约需一分钟。',
    mapping:'MuJoCo 自动巡回扫描 · SLAM Toolbox 正在建图。',localizing:'地图已载入，等待 AMCL 和两张代价地图。',ready:'点击地图选择目标，可拖动指定最终朝向。',
    preview:'预览完成，底盘静止。开始导航后由 Nav2 控制。',running:'Nav2 正在跟踪路径，可暂停或添加临时障碍。',
    paused:'已停止跟踪，继续时将从当前位置重新规划。',arrived:'已到达目标，底盘已停稳。',blocked:'请调整目标或移除障碍。'})[live.phase]||''
}
function controls(){
  const active=live.active,run=live.phase==='running',resume=live.phase==='paused'&&sameGoal(),lock=owned()||busy
  el('power').hidden=!active
  text('power','结束仿真')
  el('power').disabled=lock||!token||live.phase==='stopping'
  el('rebuild').disabled=lock||active||!token
  el('clear').disabled=lock||!live.crate||inflight()
  el('clear').hidden=!live.crate
  el('box').disabled=lock||!active||inflight()||replaying||live.phase==='arrived'
  el('replay').disabled=active||replaying||!recording
  text('go',run?'暂停':resume?'继续导航':sameGoal()&&live.phase==='preview'?'开始导航':'运行导航')
  el('go').dataset.pause=run
  el('go').disabled=lock||inflight()||!!pending||!token||failed
  el('plan').disabled=el('go').disabled||run
  el('cancel').hidden=!pending&&(!active||!live.goal||live.phase==='arrived')
  el('cancel').disabled=lock
  el('goal').disabled=el('yaw').disabled=run||!!pending||inflight()
  el('message').dataset.error=!!notice||live.phase==='error'||live.phase==='blocked'
  text('message',phaseMessage())
  text('target','X '+n(selected[0])+'　Y '+n(selected[1])+' m')
  text('source',failed?'连接中断':replaying?'闭环实录 · '+(playing?'播放中':cursor===recording.length-1?'已结束':'已暂停'):
    active?(live.phase==='mapping'?'实时建图':'实时仿真'):live.map?'已保存的地图':'待建图')
  el('source').dataset.live=!!active&&!failed
}
function paint(s,force=false){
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
  const goal=s.phase==='mapping'?null:replaying?s.goal||[5,0,Math.PI/2]:selected
  mapper(s,goal)
  if(world&&(force||performance.now()-lastPaint>95)){
    world.update(s,goal)
    lastPaint=performance.now()
  }
  if(replaying){
    el('seek').value=cursor
    el('segment').value=cursor<navStart?'map':'nav'
    text('position',n(s.elapsed,1)+' / '+n(recording.at(-1).elapsed,1)+' s')
  }
  controls()
}
function fail(msg){notice=msg;pending=null;controls()}
async function send(op,params={}){
  if(busy)return false
  busy=true
  try{
    const result=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:AbortSignal.timeout(2500),body:JSON.stringify({op,token,generation:auth.generation,
        seq:++seq,sent_ms:Date.now(),version:auth.version,run:live.run,...params})})
    const data=await result.json()
    if(data.token){token=data.token;me=data.id}
    if('owner' in data)auth=data
    if(!result.ok){
      if(data.error?.includes('重新加入')){token=null;me=null}
      throw Error(data.error||'操作被拒绝')
    }
    if(!mine()&&pending)pending=null
    return true
  }catch(e){fail(e.message);return false}
  finally{busy=false;controls()}
}
let queue=Promise.resolve(),lastAction=0
function act(task){
  queue=queue.then(async()=>{
    while(busy)await new Promise(r=>setTimeout(r,15))
    notice=''
    if(!mine()&&!await send('acquire'))return
    if(mine()){lastAction=performance.now();await task()}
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
  lastAction=performance.now()
  pending=null
  if(await send('plan',{x,y,yaw:deg(a)})&&execute)
    pending={step:'preview',start:performance.now(),target:[x,y,a]}
}
function advance(){
  if(!pending||busy)return
  if(!mine()||live.phase==='error'||performance.now()-pending.start>180000){
    fail('任务未启动，请检查控制权和环境状态');return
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
    const r=await fetch('/api/state',{signal:AbortSignal.timeout(2400)})
    if(!r.ok)throw Error('状态读取失败')
    live=await r.json()
    if(live.phase==='mapping'||(recordingId&&live.id&&live.id!==recordingId)){
      if(replaying)leave()
      recording=null
    }
    failed=live.active&&live.phase!=='boot'&&live.phase!=='stopping'&&live.age>4
    if(failed){fail('仿真反馈已过期');return}
    if(live.active&&replaying)leave()
    if(!replaying){
      const key=[live.run,live.frame,live.phase,live.note].join('/')
      if(key!==latestFrame){latestFrame=key;paint(live)}else controls()
      advance()
    }
  }catch(e){failed=true;fail('服务已断开，请检查本机导航进程')}
  finally{polling=false}
}
function point(goal){
  if(el('goal').disabled||!shown.map)return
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
  playing=replaying=false;el('scrub').hidden=true
  if(live.phase)paint(live,true)
}
function replay(){
  if(!recording||live.active)return
  notice=''
  selected=[5,0,Math.PI/2];el('goal').selectedIndex=0;el('yaw').value=90
  replaying=playing=true;cursor=navStart;since=performance.now()-recording[cursor].elapsed*1000
  text('play','暂停');el('scrub').hidden=false;el('seek').max=recording.length-1
  paint(recording[cursor],true)
}
function toggle(){
  if(cursor===recording.length-1&&!playing)cursor=0
  since=performance.now()-recording[cursor].elapsed*1000
  playing=!playing;text('play',playing?'暂停':'播放');paint(recording[cursor],true)
}
setInterval(()=>{
  if(!replaying||!playing)return
  let i=cursor
  const t=(performance.now()-since)/1000
  while(i<recording.length-1&&recording[i+1].elapsed<=t)i++
  if(i!==cursor){cursor=i;paint(recording[i])}
  if(cursor===recording.length-1){playing=false;text('play','重播');controls()}
},48)
el('power').onclick=()=>{leave();pending=null;act(()=>send(live.active?'shutdown':'launch'))}
el('plan').onclick=()=>plan(false)
el('go').onclick=()=>live.phase==='running'?act(()=>send('pause')):plan(true)
el('cancel').onclick=()=>{pending=null;if(live.goal)act(()=>send('cancel'));controls()}
el('clear').onclick=()=>act(()=>send('crate',{clear:true}))
el('rebuild').onclick=()=>{leave();act(()=>send('rebuild'))}
el('replay').onclick=replay
el('play').onclick=toggle
el('segment').onchange=e=>{cursor=e.target.value==='map'?0:navStart;playing=false;toggle()}
el('leave').onclick=leave
el('seek').oninput=e=>{playing=false;text('play','播放');cursor=+e.target.value;paint(recording[cursor],true)}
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
  if(!world)return
  el('flat').setAttribute('aria-pressed',!v);el('space').setAttribute('aria-pressed',v)
  el('view').prepend(v?world.canvas:el('map'))
  el('world').prepend(v?el('map'):world.canvas)
  el('mapTools').hidden=v;el('layerMenu').hidden=true;el('layers').disabled=v
  text('twinTitle',v?'定位地图':'三维跟随')
  text('twinMode',v?'map · AMCL':'MuJoCo · 平面底盘')
  text('hint',v?'拖动旋转 · 滚轮缩放 · 双击复位':'点击选目标 · 拖动设置朝向')
  world.toggle(v);paint(shown,true)
}
el('flat').onclick=()=>view(false);el('space').onclick=()=>view(true)
el('space').disabled=true
import('./world.js').then(m=>m.world()).then(w=>{
  world=w;el('modelHint').hidden=true;el('space').disabled=false
  world.update(shown,shown.phase==='mapping'?null:selected)
}).catch(()=>text('modelHint','三维模型不可用，二维地图仍可操作'))
async function beat(){
  if(busy)return
  const idle=!failed&&!pending&&!polling&&performance.now()-lastAction>2000&&
    ['ready','offline','arrived','blocked','error','paused'].includes(live.phase)
  const op=!token?'join':!mine()?'observe':idle?'release':'heartbeat'
  await send(op,token?{}:{name:'本机仿真'})
}
await beat();await poll()
setInterval(beat,350);setInterval(poll,180)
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
    navStart=survey.length;recordingId=doc.id
    el('segment').hidden=!navStart
    recording=nav.length?[...survey,...nav]:null
    controls()
  }
}catch(e){console.error(e.message);recording=null}
