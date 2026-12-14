import {icon} from '/workspace.js'
const el=id=>document.getElementById(id)
const write=(id,t)=>{el(id).textContent=t}
const number=(n,suffix,places=0)=>Number.isFinite(n)?n.toFixed(places)+suffix:'—'
const date=d=>new Date(d).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})
const time=d=>new Date(d).toLocaleTimeString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const modes={0:'阻尼',1:'趴下',2:'站立',3:'普通步态',4:'跑步步态',5:'攀爬步态',12:'恢复站立',13:'机身高度控制',15:'机身姿态控制',23:'坐姿'}
const jointCells=[]
for(const label of ['右前腿','左前腿','右后腿','左后腿']){
  const group=document.createElement('div'),title=document.createElement('b')
  title.textContent=label
  group.append(title)
  for(const part of ['髋','大腿','小腿']){
    const row=document.createElement('div'),val=document.createElement('span')
    row.append(part,val)
    group.append(row)
    jointCells.push(val)
  }
  el('legGrid').append(group)
}

let showModel
function display(data){
  const {connected,ip,mode,age_ms,rpy_deg,joints_rad}=data||{}
  const angles=connected&&rpy_deg?.length===3&&rpy_deg.every(Number.isFinite)?rpy_deg:null
  const joints=connected&&joints_rad?.length===12&&joints_rad.every(Number.isFinite)&&joints_rad.some(Boolean)?joints_rad:null
  write('connection',!data?'服务不可用':connected?'已连接':'未连接')
  el('connection').classList.toggle('online',!!connected)
  write('address',ip||'—')
  write('motionMode',mode==null?'—':modes[mode]||'FSM '+mode)
  write('feedback',number(age_ms,' ms 前'))
  for(const [i,id] of ['roll','pitch','yaw'].entries())write(id,number(angles?.[i],'°',2))
  write('jointReading',joints?'12 / 12':'—')
  write('mode',angles||joints?'实时数据':'模型预览')
  write('angles',['横滚','俯仰','偏航'].map((k,i)=>k+' '+number(angles?.[i],'°',2)).join('　　 '))
  document.querySelector('.legs').hidden=!joints
  jointCells.forEach((cell,i)=>cell.textContent=number(joints?.[i]*180/Math.PI,'°',1))
  showModel?.(angles,joints)
}

async function model(){
  const [{body},{posture},{Euler,Quaternion}]=await Promise.all([
    import('/twin.js'),import('/nav/gait.js'),import('/three.module.min.js')
  ])
  const previewJoints=posture({truth:[0,0,0],motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
  const render=body({previewJoints})
  let last
  showModel=(angles,joints)=>{
    const key=JSON.stringify([angles,joints])
    if(last===key)return
    last=key
    const q=angles&&new Quaternion().setFromEuler(new Euler(...angles.map(x=>x*Math.PI/180),'ZYX'))
    render(q&&[q.w,q.x,q.y,q.z],joints?.map(q=>({q})))
  }
}

let pending,timer
async function poll(){
  clearTimeout(timer)
  pending?.abort()
  if(document.hidden){display(null);return}
  const request=pending=new AbortController()
  const timeout=setTimeout(()=>request.abort(),1800)
  let data=null
  try{
    const res=await fetch('/api/overview/live',{cache:'no-store',signal:request.signal})
    if(res.ok)data=await res.json()
  }catch{}finally{clearTimeout(timeout)}
  if(request!==pending||document.hidden)return
  display(data)
  timer=setTimeout(poll,data?.connected?500:2000)
}

async function recent(){
  const res=await fetch('/api/overview',{cache:'no-store'})
  if(!res.ok)throw Error()
  const {recordings,sensors}=await res.json()
  if(!recordings.length)write('recentList','暂无录制')
  for(const rec of recordings){
    const iso=rec.name.replace(/^as2-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-\d+Z$/,'$1-$2-$3T$4:$5:$6Z')
    const link=document.createElement('a'),caption=document.createElement('small')
    link.href=sensors+'/?replay='+encodeURIComponent(rec.name)
    link.title=date(iso)+' '+time(iso)+' · '+rec.count+' 条消息'
    link.className='asset-card scan'
    link.innerHTML='<span>'+icon('scan',24)+'</span><div><b></b></div>'+icon('next',16)
    link.querySelector('b').textContent=rec.title||date(iso)+'  '+time(iso)
    caption.textContent='录制数据 · '+number(rec.seconds,' s',2)
    link.querySelector('div').append(caption)
    el('recentList').append(link)
  }
}
recent().catch(()=>write('recentList','录制列表暂不可用'))
model().then(poll).catch(()=>write('robotMsg','模型暂不可用'))
document.addEventListener('visibilitychange',poll)
poll()
