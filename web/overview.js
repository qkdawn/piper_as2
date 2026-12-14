import {SvgIcon,hideRecent,text} from '/workspace.js'
const number=(n,suffix,places=0)=>Number.isFinite(n)?n.toFixed(places)+suffix:'—'
const date=d=>new Date(d).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})
const time=d=>new Date(d).toLocaleTimeString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const modes={0:'阻尼',1:'趴下',2:'站立',3:'普通步态',4:'跑步步态',5:'攀爬步态',12:'恢复站立',13:'机身高度控制',15:'机身姿态控制',23:'坐姿'}

const {createApp, ref, shallowRef, computed, watchEffect, onMounted, onUnmounted} = Vue

async function model(){
  const [{body},{posture},{Euler,Quaternion}]=await Promise.all([
    import('/twin.js'),import('/nav/gait.js'),import('/three.module.min.js')
  ])
  const previewJoints=posture({truth:[0,0,0],motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
  const render=body({previewJoints})
  let last
  return (angles,joints)=>{
    const key=JSON.stringify([angles,joints])
    if(last===key)return
    last=key
    const q=angles&&new Quaternion().setFromEuler(new Euler(...angles.map(x=>x*Math.PI/180),'ZYX'))
    render(q&&[q.w,q.x,q.y,q.z],joints?.map(q=>({q})))
  }
}

function setup(){
  const device=shallowRef(), visible=ref(!document.hidden), draw=shallowRef()
  const recordings=shallowRef([]), empty=ref('')
  const status=computed(()=>device.value===undefined?'—':!device.value?'服务不可用':device.value.connected?'已连接':'未连接')
  const motionMode=computed(()=>{
    const mode=device.value?.mode
    return mode==null?'—':modes[mode]||'FSM '+mode
  })
  function vector(field,size){
    return computed(()=>{
      const v=device.value?.[field]
      return device.value?.connected&&v?.length===size&&v.every(Number.isFinite)&&(size===3||v.some(Boolean))?v:null
    })
  }
  const angles=vector('rpy_deg',3), joints=vector('joints_rad',12)
  const update=()=>{visible.value=!document.hidden}
  const controller=new AbortController()
  onMounted(()=>{
    document.addEventListener('visibilitychange',update)
    recent(controller.signal).then(list=>{
      recordings.value=list
      empty.value='暂无录制'
    }).catch(()=>{empty.value='录制列表暂不可用'})
    model().then(render=>{draw.value=render}).catch(()=>text('robotMsg','模型暂不可用'))
    watchEffect(()=>{
      text('mode',angles.value||joints.value?'实时数据':'模型预览')
      text('angles',['横滚','俯仰','偏航'].map((k,i)=>k+' '+number(angles.value?.[i],'°',2)).join('　　 '))
      draw.value?.(angles.value,joints.value)
    })
  })
  onUnmounted(()=>{
    document.removeEventListener('visibilitychange',update)
    controller.abort()
  })
  watchEffect(cleanup=>{
    if(!visible.value){device.value=null;return}
    const lifetime=new AbortController()
    let timer
    cleanup(()=>{clearTimeout(timer);lifetime.abort()})
    async function poll(){
      const signal=AbortSignal.any([lifetime.signal,AbortSignal.timeout(1800)])
      let data=null
      try{
        const res=await fetch('/api/overview/live',{cache:'no-store',signal})
        if(res.ok)data=await res.json()
      }catch{}
      if(lifetime.signal.aborted)return
      device.value=data
      timer=setTimeout(poll,data?.connected?500:2000)
    }
    poll()
  })
  return {device,status,motionMode,joints,angles,recordings,empty,hideRecent,number}
}

async function recent(signal){
  const response=await fetch('/api/overview',{cache:'no-store',signal})
  if(!response.ok)throw Error()
  const {recordings,sensors}=await response.json()
  return recordings.map(({name,created,count,seconds})=>({
    name,link:sensors+'/?replay='+encodeURIComponent(name),
    label:date(created)+'  '+time(created), title:date(created)+' '+time(created)+' · '+count+' 条消息',
    caption:'录制数据 · '+number(seconds,' s',2)
  }))
}

const app=createApp({setup,components:{SvgIcon},render:AS2Views.overview})
app.mount('.main')
window.addEventListener('pagehide',event=>{if(!event.persisted)app.unmount()})
