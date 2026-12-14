import {sample,posture} from './gait.js'
import {teleop} from './teleop.js'
import {chart} from './map.js'
const el=id=>document.getElementById(id)
const {createApp,computed,shallowReactive,watchEffect,onMounted,onUnmounted}=Vue

function panels(ui,signal){
  document.addEventListener('pointerdown',e=>{
    if(!e.target.closest('#feedback,#showFeedback'))ui.feedback=false
    if(!e.target.closest('#layerMenu,#layers'))ui.layers=false
  },{signal})
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')ui.feedback=ui.layers=false
  },{signal})
}
const n=(v,k=2)=>Number.isFinite(v)?v.toFixed(k):'—'
const deg=h=>Math.round(Math.atan2(Math.sin(h),Math.cos(h))*180/Math.PI)
const phases={manual:'遥操作',offline:'待启动',boot:'启动中',mapping:'建图中',localizing:'定位中',ready:'待命',planning:'规划中',
  preview:'已规划',starting:'启动跟踪',running:'导航中',braking:'制动中',arrived:'已到达',blocked:'未通过',
  paused:'已暂停',stopping:'关闭中',error:'运行异常'}
function setup(){
  // Frames and clips contain large grids. Observe replacement, never proxy their samples.
  const session=shallowReactive({live:{},shown:{},pending:null,busy:false,failed:false,restarting:false,notice:''})
  const playback=shallowReactive({recording:null,playing:false,cursor:0,replaying:false,navStart:0,capturing:false,clip:[],demo:null})
  const ui=shallowReactive({manual:!['/lab','/navigation','/'].includes(location.pathname)&&location.hash!=='#nav',
    space:false,world:null,modelHint:'加载 AS2 模型…',preset:'5,0,90',yaw:90,feedback:false,layers:false,selected:[5,0,Math.PI/2]})
  const xy=p=>'X '+n(p[0])+'　Y '+n(p[1])+' m'
  let watchToken=null,polling=false,since=0,recordingId=null,latestFrame='',segmentStart=0
  const lifetime=new AbortController()
  const {signal}=lifetime
  panels(ui,signal)
  let mapper,clearKeys
  const inflight=computed(()=>['boot','mapping','localizing','planning','starting','braking','stopping'].includes(session.live.phase))
  const sameGoal=computed(()=>session.live.goal&&ui.selected.every((v,i)=>Math.abs(v-session.live.goal[i])<1e-5))
  const movable=computed(()=>!session.restarting&&session.live.active&&!session.failed&&!playback.replaying&&!['boot','mapping','localizing','stopping','error'].includes(session.live.phase))

  function switchMode(value){
    ui.manual=ui.space=value
  }
  watchEffect(()=>{
    if(location.pathname==='/simulation')history.replaceState(null,'',ui.manual?'/simulation':'/simulation#nav')
  })
  function brake(){
    session.pending=null
    if(movable.value)act(()=>send('pause'))
  }
  function manual(){
    session.pending=null
    if(!ui.manual&&movable.value&&['running','starting','planning','preview'].includes(session.live.phase))brake()
    switchMode(true)
  }
  function auto(){clearKeys();switchMode(false)}
  function experiment(){
    clearKeys()
    if(movable.value)brake()
  }
  function restart(){
    clearKeys()
    session.pending=null
    finishCapture()
    act(async()=>{session.restarting=await send('shutdown')})
  }
  function finishCapture(){playback.capturing=false}
  function capture(){
    if(!playback.capturing){playback.clip=[];playback.duration=null}
    playback.capturing=!playback.capturing
  }
  function closeFeedback(){ui.feedback=false;el('showFeedback').focus()}
  const phaseMessage=computed(()=>{
    if(session.notice)return session.notice
    if(session.restarting)return '正在重置实验场并重新定位…'
    if(playback.replaying)return ''
    if(session.live.note)return session.live.note
    if(ui.manual&&movable.value)return session.live.down?'已趴下':''
    if(session.pending&&session.live.phase==='offline')return '正在启动本机仿真…'
    if(session.live.phase==='boot')return `正在启动 ROS 2 和 MuJoCo · ${Math.floor(session.live.age||0)} 秒`
    if(session.live.phase==='preview'&&!sameGoal.value)return '目标已变化，原路径已失效。'
    return ''
  })
  const live=computed(()=>session.live)
  const running=computed(()=>live.value.phase==='running')
  const lock=computed(()=>session.busy||!live.value.phase)
  const goalLocked=computed(()=>playback.replaying||running.value||!!session.pending||inflight.value)
  const boxLocked=computed(()=>ui.manual||lock.value||!live.value.active||inflight.value||playback.replaying||live.value.phase==='arrived')
  const goLocked=computed(()=>lock.value||inflight.value||!!session.pending||session.failed||live.value.phase==='manual'||playback.replaying)
  const canReplayClip=computed(()=>!playback.capturing&&!playback.replaying&&playback.clip.length&&
    (!live.value.active||['ready','paused','arrived','blocked'].includes(live.value.phase)))
  const ended=computed(()=>!playback.playing&&playback.cursor===playback.recording?.length-1)
  const source=computed(()=>{
    if(session.failed)return '连接中断'
    if(playback.replaying)return (playback.recording===playback.clip?'本次回放':'实录回放')+' · '+(playback.playing?'播放中':ended.value?'已结束':'已暂停')
    if(session.live.active)return session.live.phase==='mapping'?'实时建图':'实时仿真'
    return session.live.map?'已保存的地图':'待建图'
  })
  const power=el('power')
  watchEffect(()=>{
    power.hidden=!live.value.active
    power.disabled=lock.value||live.value.phase==='stopping'
  })
  const metricsVisible=computed(()=>playback.replaying||session.live.active&&session.live.phase!=='boot')
  const current=computed(()=>playback.replaying?playback.recording[playback.cursor]:session.shown)
  const length=computed(()=>current.value.path?.reduce((sum,q,i,list)=>
    i?sum+Math.hypot(q[0]-list[i-1][0],q[1]-list[i-1][1]):0,0))
  const goal=computed(()=>{
    const s=current.value
    if(s.phase==='mapping'||ui.manual&&!playback.replaying)return null
    return playback.replaying?s.goal||(playback.recording===playback.clip?null:[5,0,Math.PI/2]):ui.selected
  })
  Vue.watch([current,goal,()=>ui.space,()=>ui.world],([s,target,space,scene],[prev,oldGoal,oldSpace,oldScene])=>{
    if(!s.phase)return
    const swap=scene&&(scene!==oldScene||space!==oldSpace||!prev?.phase)
    if(swap){
      el('view').prepend(space?scene.canvas:el('map'))
      el('world').prepend(space?el('map'):scene.canvas)
      scene.toggle()
      ui.layers=false
    }
    mapper(s,target)
    scene?.update(s,target,swap||target!==oldGoal&&!playback.replaying||playback.replaying&&!playback.playing)
  },{flush:'post'})
  function fail(msg){session.notice=msg;session.pending=null}
  async function send(op,params={}){
    if(session.busy||signal.aborted)return false
    session.busy=true
    try{
      const result=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:AbortSignal.any([signal,AbortSignal.timeout(2500)]),body:JSON.stringify({op,run:session.live.run,revision:session.live.revision,
          sent_ms:Date.now(),...params})})
      const data=await result.json()
      if(!result.ok)throw Error(data.error||'操作被拒绝')
      if(data.revision!=null)session.live.revision=data.revision
      if(op!=='crate')watchToken=data.watch??null
      if(watchToken)poll()
      return true
    }catch(e){fail(e.message);return false}
    finally{session.busy=false}
  }
  let queue=Promise.resolve()
  function act(task){
    queue=queue.then(async()=>{
      while(session.busy)await new Promise(r=>setTimeout(r,15))
      session.notice=''
      await task()
    }).catch(e=>fail(e.message))
  }
  async function plan(execute){
    leave()
    const target=[...ui.selected]
    act(async()=>{
      if(!session.live.active){
        if(!await send('launch'))return
        session.pending={step:'launch',execute,target,start:performance.now()}
      }else if(execute&&sameGoal.value&&session.live.phase==='preview')await send('go')
      else if(execute&&sameGoal.value&&session.live.phase==='paused')await send('resume')
      else await submit(target,execute)
    })
  }
  async function submit([x,y,a],execute){
    session.pending=null
    if(await send('plan',{x,y,yaw:deg(a)})&&execute)
      session.pending={step:'preview',start:performance.now(),target:[x,y,a]}
  }
  function advance(){
    if(!session.pending||session.busy)return
    if(session.live.phase==='error'||performance.now()-session.pending.start>180000){
      fail('任务未启动，请检查仿真环境状态');return
    }
    if(session.pending.step==='launch'&&session.live.phase==='ready')submit(session.pending.target,session.pending.execute)
    else if(session.pending.step==='preview'){
      if(session.live.phase==='preview'&&sameGoal.value){
        session.pending=null;send('go')
      }else if(session.live.phase==='blocked')session.pending=null
    }
  }
  async function poll(){
    if(polling)return
    polling=true
    try{
      const headers=watchToken?{'X-Simulation-Watch':watchToken}:{}
      const r=await fetch('/api/state',{headers,signal:AbortSignal.any([signal,AbortSignal.timeout(2400)])})
      if(!r.ok)throw Error('状态读取失败')
      const next=await r.json()
      if(!session.live.phase&&next.goal&&next.active){
        ui.selected=[...next.goal]
        ui.preset='custom'
      }
      if(next.revision<session.live.revision)return
      if(!session.live.phase&&next.active&&next.phase==='running')switchMode(false)
      if(!session.live.phase&&next.gait)el('gait').value=next.gait
      if(!next.active&&playback.capturing)finishCapture()
      if(next.active&&next.truth&&next.frame!==session.live.frame&&playback.capturing){
        if(!playback.clip.length)segmentStart=next.t
        sample(next,session.live)
        const {local,global,cloud,...snapshot}=next
        playback.clip.push({...snapshot,map:playback.clip[0]?.map||next.map,elapsed:next.t-segmentStart})
        playback.duration=next.t-segmentStart
        if(playback.clip.length>=1800)finishCapture()
      }
      session.live=next
      if(session.restarting&&!session.live.active&&!session.busy){
        session.restarting=false
        ui.selected=[5,0,Math.PI/2];ui.preset='5,0,90'
        await send('launch')
      }
      if(!session.live.active||['arrived','blocked','error'].includes(session.live.phase))watchToken=null
      if(session.live.phase==='mapping'||(recordingId&&session.live.id&&session.live.id!==recordingId)){
        if(playback.replaying)leave()
        playback.demo=null;recordingId=null
      }
      session.failed=session.live.active&&session.live.phase!=='boot'&&session.live.phase!=='stopping'&&session.live.age>4
      if(session.failed){fail('仿真反馈已过期');return}
      if(session.live.active&&playback.replaying&&(playback.recording!==playback.clip||!['ready','paused','arrived','blocked'].includes(session.live.phase)))leave()
      if(!playback.replaying){
        const key=[session.live.run,session.live.frame,session.live.phase,session.live.note].join('/')
        if(key!==latestFrame){
          latestFrame=key
          sample(session.live,session.shown)
          session.shown=session.live
        }
        advance()
      }
    }catch(e){session.failed=true;fail('服务已断开，请检查本机导航进程')}
    finally{polling=false}
  }
  function point(goal){
    if(ui.manual||playback.replaying||goalLocked.value||!session.shown.map)return
    const [x,y]=goal,g=session.shown.map
    const i=Math.floor((x-g.x)/g.res),j=Math.floor((y-g.y)/g.res)
    if(i<0||j<0||i>=g.w||j>=g.h||atob(g.cells).charCodeAt(j*g.w+i)>24){
      fail('请在地图空闲区域选点');return
    }
    leave();session.notice=''
    ui.selected=[x,y,deg(goal[2])*Math.PI/180]
    ui.preset='custom'
  }
  function obstacle([x,y]){
    if(!boxLocked.value)act(()=>send('crate',{x,y}))
  }
  function leave(){
    playback.playing=playback.replaying=false
    if(session.live.phase){sample(session.live,session.shown);session.shown=session.live}
  }
  function replay(frames,start){
    if(!frames||session.live.active&&frames!==playback.clip)return
    session.notice=''
    playback.recording=frames
    playback.navStart=start
    if(playback.recording!==playback.clip){ui.selected=[5,0,Math.PI/2];ui.preset='5,0,90'}
    playback.replaying=true
    seek(playback.navStart,true)
  }
  function seek(index,play){
    playback.cursor=index
    since=performance.now()-playback.recording[playback.cursor].elapsed*1000
    playback.playing=play
  }
  function step(){
    const t=(performance.now()-since)/1000
    while(playback.cursor<playback.recording.length-1&&playback.recording[playback.cursor+1].elapsed<=t)playback.cursor++
    if(playback.cursor===playback.recording.length-1)playback.playing=false
  }
  watchEffect(cleanup=>{
    if(playback.replaying&&playback.playing){
      const timer=setInterval(step,48)
      cleanup(()=>clearInterval(timer))
    }
  })
  function shutdown(){
    clearKeys();finishCapture();leave()
    session.pending=null
    act(()=>send(session.live.active?'shutdown':'launch'))
  }
  function cancel(){session.pending=null;if(session.live.goal)act(()=>send('cancel'))}
  function rebuild(){leave();act(()=>send('rebuild'))}
  function chooseGoal(e){
    ui.preset=e.target.value
    leave();session.notice=''
    if(e.target.value!=='custom'){
      const [x,y,a]=e.target.value.split(',').map(Number)
      ui.selected=[x,y,a*Math.PI/180]
    }
  }
  // Keep draft input independent from incoming 10 Hz telemetry.
  Vue.watch(()=>ui.selected,goal=>ui.yaw=deg(goal[2]))
  function changeYaw(e){
    leave();const a=e.target.valueAsNumber
    if(!Number.isFinite(a)||Math.abs(a)>180){ui.yaw=deg(ui.selected[2]);fail('朝向范围 −180° 到 180°');return}
    ui.selected=[ui.selected[0],ui.selected[1],Math.round(a)*Math.PI/180]
  }
  ui.space=ui.manual
  let timer
  onMounted(async()=>{
    power.before(document.querySelector('.simActions'))
    power.addEventListener('click',shutdown,{signal})
    if(document.body.classList.contains('standalone')){
      document.querySelector('.sample-link').href='http://127.0.0.1:8765/pointcloud'
      el('experiment').href='http://127.0.0.1:8765/simulation?mode=mujoco'
    }
    mapper=chart(point,obstacle)
    clearKeys=teleop({
      available:()=>movable.value,act,signal,
      drive:params=>send('drive',params),
      takeover(){
        session.pending=null;session.notice=''
        if(!ui.manual)switchMode(true)
      },
      stop:brake
    })
    import('./world.js').then(m=>m.world()).then(w=>{
      if(signal.aborted)w.dispose()
      else ui.world=w
    }).catch(()=>{ui.modelHint='三维模型不可用，二维地图仍可操作'})
    await poll()
    if(signal.aborted)return
    timer=setInterval(poll,100)
    try{
      const response=await fetch('/api/replay',{signal})
      if(!response.ok)return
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
      const nav=expand(doc.frames,session.live.id===doc.id?{map:session.live.map}:{},survey.length?survey.at(-1).elapsed+.4:0)
      recordingId=doc.id
      playback.demo=nav.length?[...survey,...nav]:null
      playback.demo?.forEach((s,i)=>sample(s,playback.demo[i-1]))
    }catch(e){if(!signal.aborted)console.error(e.message)}
  })
  onUnmounted(()=>{
    clearInterval(timer)
    lifetime.abort()
    ui.world?.dispose()
  })
  return {
    ui,session,live,play:playback,frame:current,phases,source,message:phaseMessage,
    n,deg,xy,length,space:computed(()=>ui.space&&!!ui.world),
    metricsVisible,metrics:computed(()=>metrics(current.value)),feedback:computed(()=>feedback(current.value)),
    movable,lock,inflight,running,sameGoal,goalLocked,boxLocked,goLocked,canReplayClip,ended,
    manual,auto,experiment,restart,capture,closeFeedback,seek,replay,leave,
    act,send,plan,cancel,rebuild,chooseGoal,changeYaw
  }
}

function metrics(s){
  return [
    ['speed','线速度 · m/s',n(s.speed)],['spin','角速度 · rad/s',n(s.yaw_rate)],
    ['travel','行程 · m',n(s.travel)],['sigma','定位 σ · cm',s.uncertainty==null?'—':n(s.uncertainty*100,1)],
    ['contacts','碰撞接触',s.contacts??'—'],['clock','仿真时间 · s',n(s.t,1)]
  ]
}

function feedback(s){
  if(!s.motion)return {sensor:'',legs:{}}
  const {joints,height}=posture(s)
  const ranges=s.scan?.filter(v=>v>0)||[]
  const distance=ranges.length?n(Math.min(...ranges)):'—'
  const legs={}
  for(const [i,leg] of ['右前','左前','右后','左后'].entries()){
    legs[leg]=joints.slice(i*3,i*3+3).map(v=>n(v*180/Math.PI,1)+'°').join(' / ')
  }
  return {legs,sensor:'髋 / 大腿 / 小腿　腿部高度 '+n(height*100,1)+' cm　最近激光 '+distance+' m'}
}

const app=createApp({setup,render:AS2Views.navigation})
app.mount('main')
window.addEventListener('pagehide',e=>{if(!e.persisted)app.unmount()})
