// A browser-local timeline. No connection, subscription or recording commands.
const time = date => new Date(date).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
const set = (selector,value) => {document.querySelector(selector).textContent=value}

async function read(url){
  const res=await fetch(url,{signal:AbortSignal.timeout(15000)})
  const data=await res.json()
  if(!res.ok)throw Error(data.error||'录包读取失败')
  return data
}

// Search arrival times, including simultaneous frames. No interpolation across gaps.
function countAt(events,ms){
  let a=0,b=events.length
  while(a<b){
    const i=(a+b)>>>1
    if(events[i][0]<=ms)a=i+1
    else b=i
  }
  return a
}

function traces(canvas,events,duration){
  const w=canvas.width=880,h=canvas.height=228
  const ctx=canvas.getContext('2d')
  const x=ms=>44+ms/Math.max(1,duration)*(w-52)
  ctx.font='bold 22px sans-serif'
  for(const [i,key] of ['x','y','z'].entries()){
    const ys=events.map(e=>e[2].linear_acceleration[key])
    const valid=ys.filter(Number.isFinite)
    if(!valid.length)continue
    const min=Math.min(...valid),max=Math.max(...valid),mid=(min+max)/2
    const center=(i+.5)*h/3
    ctx.fillStyle='#f4f7fb';ctx.fillRect(41,center-35,w-41,70)
    ctx.fillStyle=ctx.strokeStyle=['#008676','#3465e6','#d07423'][i]
    ctx.fillText(key.toUpperCase(),5,center+8)
    ctx.lineWidth=2;ctx.beginPath()
    ys.forEach((y,j)=>{
      if(!Number.isFinite(y))return
      const method=!j||!Number.isFinite(ys[j-1])||events[j][0]-events[j-1][0]>50?'moveTo':'lineTo'
      ctx[method](x(events[j][0]),center-(y-mid)*58/Math.max(.02,max-min))
    })
    ctx.stroke()
  }
  const bg=ctx.getImageData(0,0,w,h)
  return ms=>{
    ctx.putImageData(bg,0,0)
    ctx.fillStyle='#172b49';ctx.fillRect(x(ms),0,3,h)
  }
}

export async function start(requested,{el,txt,fmt,num,setup,draw}){
  txt('link','')
  txt('origin','读取本机 rosbag2…')
  const {record}=await read('/state')
  const names=record.datasets
  if(!names.length){txt('origin','未找到本地数据');throw Error('本地还没有已完成的录包')}
  const name=requested==='latest'?names[0]:requested
  const url=n=>'/?replay='+encodeURIComponent(n)
  for(const n of names){
    const date=n.replace(/^as2-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-\d+Z$/,'$1-$2-$3T$4:$5:$6Z')
    el('bag').add(new Option(new Date(date).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})+'  '+time(date),n,false,name===n))
  }
  el('bag').onchange=()=>location.assign(url(el('bag').value))
  const query='?dataset='+encodeURIComponent(name)
  const {start:epoch,duration,streams,body,quality,snapshots=body?[body]:[]}=await read('/replay'+query)
  history.replaceState(null,'',url(name))
  const rows=streams.map(s=>({...s,frames:0,hz:s.mean_hz,mbps:s.mean_mbps,interval_ms:s.mean_interval_ms,
    selected:true,supported:true,present:true,origin:[name],publishers:['rosbag2']}))
  const pc=rows.find(r=>r.type.endsWith('/PointCloud2')), imu=rows.find(r=>r.type.endsWith('/Imu'))
  el('density').selectedIndex=1
  const picker=el('snapshot')
  for(const [i,s] of snapshots.entries()){
    const mode=s.samples['rt/lf/sportmodestate'].mode
    picker.add(new Option('快照 '+time(s.ended)+' · FSM '+mode,i))
  }
  if(!snapshots.length){picker.add(new Option('无快照'));picker.disabled=true}
  function selectSnapshot(){
    const item=snapshots[picker.selectedIndex]
    setup(rows,item)
    const snap=item?'机身快照与雷达回放不同步':'无机身快照'
    txt('origin',snap)
    el('origin').title=name+(item?' / '+item.file:'')
    txt('health',name+(item?'　·　机身快照来自 '+item.file+'，采集结束于 '+time(item.ended):''))
  }
  picker.onchange=selectSnapshot
  selectSnapshot()
  const labels=['点云帧数','雷达 IMU 帧数','点云均值 · Hz','电量 · 快照','IMU 均值 · Hz']
  document.querySelectorAll('.kpis small').forEach((x,i)=>x.textContent=labels[i])
  txt('topics',num(pc?.events.length));txt('throughput',num(imu?.events.length))
  txt('rate',fmt(pc?.hz));txt('alarm',fmt(imu?.hz))
  txt('poseTitle','数字孪生')
  set('.body .legend','独立刻度 · m/s²')
  txt('imuTitle','雷达 IMU 加速度')
  txt('jointTitle','关节与电机 · 快照')
  txt('positionTitle','机身位置 · 单帧')
  txt('deviceTitle','设备状态 · 快照')
  set('.quality h2','录包采样间隔')
  txt('runtime',fmt(duration/1000,3)+' s · '+rows.reduce((sum,r)=>sum+r.events.length,0)+' 条雷达消息')
  set('.quality footer','频率和间隔按本机录制时间计算，间隔超过 2.5 秒计作中断。')
  set('.browser footer','频率和负载为全段平均值。')
  const cursor=imu?traces(el('imu'),imu.events,duration):null
  if(!imu){el('imu').hidden=true;txt('imuSource','未录制雷达 IMU')}
  const seek=el('seek'),play=el('play')
  seek.max=duration;seek.step='any';seek.disabled=play.disabled=duration<=0
  let ms=0,playing=duration>0,last=performance.now()
  if(quality){
    const {cloud,covered,continuous,sufficient}=quality
    const choices=el('issue')
    el('timing').hidden=false
    txt('continuity',!sufficient?'样本不足':continuous?'设备时间连续':'设备时间不连续')
    el('continuity').className=continuous?'good':'bad'
    const max=cloud.device.max_gap_ms
    txt('coverage','点云最大间隔 '+(max==null?'—':fmt(max,1)+' ms')+'　IMU 覆盖 '+covered+' / '+cloud.count+' 帧')
    const labels={device_gap:'间隔过长',device_duplicate:'重复时间',device_backwards:'时间倒退',
      imu_unbracketed:'IMU 未覆盖首尾',imu_internal_gap:'IMU 中间缺帧',invalid_header:'消息时间无效',
      point_clock_mismatch:'逐点时基异常',point_time_flat:'逐点时间相同'}
    const options=[]
    for(const {stream,index,reasons} of quality.issues){
      const reason=reasons.filter(x=>!x.startsWith('arrival_'))
      if(!reason.length)continue
      const isCloud=stream==='cloud',row=quality[stream].frames[index-1]
      const label=reason.map(x=>labels[x]||'逐点时间无效').join('、')
      const delta=reason.includes('device_gap')?' '+fmt(row.device_delta_ms,1)+' ms':''
      const event=(isCloud?pc:imu).events[index-1]
      options.push({at:event[0],label:(isCloud?'点云':'IMU')+' #'+index+' · '+label+delta,
        priority:isCloud&&!!delta?0:1})
    }
    options.sort((a,b)=>a.priority-b.priority||a.at-b.at)
    for(const o of options)choices.add(new Option(o.label,o.at))
    choices.hidden=el('jump').hidden=!options.length
    el('jump').onclick=()=>{playing=false;ms=Number(choices.value);update()}
  }
  function update(){
    for(const row of rows){
      const n=row.frames=countAt(row.events,ms)
      const event=row.events[n-1]
      row.sample=event?.[2];row.last_size=event?.[1]
      row.last_wall=event?(epoch+event[0])/1000:null
    }
    if(pc){
      const n=pc.frames||1
      const scan=quality?.cloud.frames[pc.frames-1]
      const gap=x=>x==null?'—':fmt(x,2)+' ms'
      txt('scanTime',scan?'点云 #'+n+'　设备间隔 '+gap(scan.device_delta_ms)+'　到达间隔 '+gap(scan.arrival_delta_ms)+
        '　逐点时间 '+(scan.point_range_ns?.map(t=>fmt(t/1e9,6)).join(' – ')||'—')+' s　IMU '+(scan.imu_covered?'已覆盖':'覆盖不足或未知'):'等待首帧')
      pc.url='/replay-cloud'+query+'&frame='+n
      txt('cloudTopic',(pc.frames?'第 '+n+' / '+pc.events.length+' 帧':'首帧预览')+'　·　'+fmt(pc.events[n-1][0]/1000,3)+' s')
      draw(pc.frames?pc:{...pc,frames:1})
    }else{draw(null);txt('cloudMsg','未录制点云')}
    if(imu){
      cursor(ms)
      const a=imu.sample?.linear_acceleration
      txt('imuSource',a?['x','y','z'].map(k=>k.toUpperCase()+' '+fmt(a[k],3)).join('　　'):'等待首帧')
    }
    seek.value=ms
    txt('elapsed',fmt(ms/1000)+' / '+fmt(duration/1000)+' s')
    txt('play',playing?'暂停':'播放')
  }
  play.onclick=()=>{playing=!playing;last=performance.now();update()}
  seek.oninput=()=>{playing=false;ms=Number(seek.value);update()}
  update()
  setInterval(()=>{
    if(playing){
      const now=performance.now()
      ms=(ms+(now-last)*Number(el('speed').value))%duration
      last=now
      update()
    }
  },60)
}
