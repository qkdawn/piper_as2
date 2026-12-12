const el=id=>document.getElementById(id)
const write=(id,t)=>{el(id).textContent=t}
const number=(n,suffix,places=0)=>Number.isFinite(n)?n.toFixed(places)+suffix:'—'
const date=d=>new Date(d).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})
const time=d=>new Date(d).toLocaleTimeString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
let showModel
function display(snapshot){
  const samples=snapshot?.samples||{}
  const low=samples['rt/lf/lowstate'],sport=samples['rt/lf/sportmodestate']
  const b=samples['rt/lf/bmsstate'],mb=samples['rt/lf/mainboardstate']
  const imu=[low,sport].map(v=>v?.imu_state).find(v=>{
    const q=v?.quaternion
    return q?.length===4&&q.every(Number.isFinite)&&Math.abs(Math.hypot(...q)-1)<.06
  })
  showModel?.(imu?.quaternion,low?.motor_state)
  write('mode',sport?'FSM '+sport.mode:'—')
  write('angles',['横滚','俯仰','偏航'].map((k,i)=>k+' '+number(imu?.rpy?.[i]*180/Math.PI,'°',2)).join('　　 '))
  write('snapDate',snapshot?date(snapshot.ended):'暂无快照')
  write('soc',number(b?.soc,'%'))
  write('voltage',number(b?.bmsvoltage?.[0]/1000,' V',2))
  el('batteryMeter').hidden=!Number.isFinite(b?.soc)
  el('batteryMeter').value=b?.soc||0
  const maxTemp=(a,count)=>Math.max(...(a||[]).slice(0,count).filter(Number.isFinite))
  write('bms',number(maxTemp(b?.temperature,4),' °C'))
  write('board',number(maxTemp(mb?.temperature,2),' °C'))
  write('height',number(sport?.position?.[2]*100,' cm',1))
  el('legGrid').replaceChildren()
  for(const [i,label] of ['右前腿','左前腿','右后腿','左后腿'].entries()){
    const group=document.createElement('div'),title=document.createElement('b')
    title.textContent=label;group.append(title)
    for(const [j,part] of ['髋','大腿','小腿'].entries()){
      const v=low?.motor_state?.[3*i+j]?.q
      const row=document.createElement('div'),val=document.createElement('span')
      val.textContent=number(Number.isFinite(v)?v*180/Math.PI:NaN,'°',1)
      row.append(part,val);group.append(row)
    }
    el('legGrid').append(group)
  }
}

async function init(){
  const res=await fetch('/api/overview')
  if(!res.ok)throw Error()
  const {snapshots,recordings,sensors}=await res.json()
  const picker=el('snapshot')
  for(const [i,s] of snapshots.entries())picker.add(new Option('快照 '+time(s.ended),i))
  if(!snapshots.length){picker.add(new Option('暂无快照'));picker.disabled=true}
  picker.onchange=()=>display(snapshots[picker.selectedIndex])
  picker.onchange()
  if(!recordings.length)write('recentList','暂无录制')
  for(const rec of recordings){
    const iso=rec.name.replace(/^as2-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-\d+Z$/,'$1-$2-$3T$4:$5:$6Z')
    const link=document.createElement('a'),caption=document.createElement('small')
    link.href=sensors+'/?replay='+encodeURIComponent(rec.name)
    link.title=date(iso)+' '+time(iso)+' · '+rec.count+' 条消息'
    caption.textContent=number(rec.seconds,' s',2)
    link.append(time(iso),caption)
    el('recentList').append(link)
  }
  try{
    const {body}=await import('/twin.js')
    showModel=body()
    picker.onchange()
  }catch{
    write('robotMsg','模型暂不可用')
  }
}
init().catch(()=>write('robotMsg','本地快照读取失败'))
