import {SvgIcon,icon,tool,sensorRequest as read} from '/workspace.js'
import {stamp,createLibrary} from './library.js'
// A browser-local timeline. No connection, subscription or recording commands.
const set = (selector,value) => {document.querySelector(selector).textContent=value}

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
  const w=canvas.width=880,h=canvas.height=540
  const ctx=canvas.getContext('2d')
  const x=ms=>44+ms/Math.max(1,duration)*(w-52)
  ctx.font='bold 22px sans-serif'
  for(const [i,key] of ['x','y','z'].entries()){
    const ys=events.map(e=>e[2].linear_acceleration[key])
    const valid=ys.filter(Number.isFinite)
    if(!valid.length)continue
    const min=Math.min(...valid),max=Math.max(...valid),mid=(min+max)/2
    const center=(i+.5)*h/3
    ctx.fillStyle='#f4f7fb';ctx.fillRect(41,center-80,w-41,160)
    ctx.fillStyle=ctx.strokeStyle=['#008676','#3465e6','#d07423'][i]
    ctx.fillText(key.toUpperCase(),5,center+8)
    ctx.lineWidth=2;ctx.beginPath()
    ys.forEach((y,j)=>{
      if(!Number.isFinite(y))return
      const method=!j||!Number.isFinite(ys[j-1])||events[j][0]-events[j-1][0]>50?'moveTo':'lineTo'
      ctx[method](x(events[j][0]),center-(y-mid)*140/Math.max(.02,max-min))
    })
    ctx.stroke()
  }
  const bg=ctx.getImageData(0,0,w,h)
  return ms=>{
    ctx.putImageData(bg,0,0)
    ctx.fillStyle='#172b49';ctx.fillRect(x(ms),0,3,h)
  }
}

const {ref,watch,getCurrentScope,onScopeDispose}=Vue
const walkPanel=document.getElementById('walkPanel')
let maps
function openMap(hash,scope){
  if(!maps){
    maps=import('./mapping.js').then(module=>module.mount(walkPanel,scope)).catch(()=>{
      walkPanel.textContent='地图工作区加载失败，请刷新'
      maps=null
    })
  }
  maps.then(view=>{if(scope.active&&!walkPanel.hidden&&location.hash===hash)view?.show(hash)})
}

export function setupPlayback({el,browser}){
  for(const control of el('transportBar').querySelectorAll('input,button'))control.disabled=true
  el('elapsed').textContent='读取中…'
  const dialog=el('replayDiagnostics')
  dialog.querySelector('.ws-heading').append(tool('close','关闭话题详情',()=>dialog.close()))
  el('inspectPlayback').onclick=()=>{browser();dialog.showModal()}
  el('selectBag').insertAdjacentHTML('afterbegin',icon('data',17))
}

export function start(requested,ui){
  const {el,txt}=ui
  const panel=el('recordingPanel'),assets=el('libraryPanel')
  const library=createLibrary(assets,read)
  el('collectData').insertAdjacentHTML('afterbegin',icon('scan',16))
  let started=false,player
  const scope=getCurrentScope(),route=ref(location.hash)
  const select=()=>{route.value=location.hash}
  watch(route,hash=>{
    const map=hash==='#map'||hash.startsWith('#map/'),files=hash==='#library'
    panel.hidden=map||files
    assets.hidden=!files
    walkPanel.hidden=!map
    const heading=map?'地图导航':'数据中心'
    document.title=heading+' · Unitree AS2'
    document.querySelector('.platform-head h1').textContent=heading
    for(const a of document.querySelectorAll('.rail [data-page]')){
      if(a.dataset.page===(map?'map':'replay'))a.setAttribute('aria-current','page')
      else a.removeAttribute('aria-current')
    }
    el('showRecording').setAttribute('aria-pressed',String(!panel.hidden))
    el('showLibrary').setAttribute('aria-pressed',String(files))
    el('showMap').setAttribute('aria-pressed',String(map))
    if(panel.hidden){
      player?.pause()
      el('replayDiagnostics')?.close()
    }
    if(!files)library.pause()
    document.body.classList.toggle('mapping',map)
    if(!map)maps?.then(view=>view?.pause())
    if(map)openMap(hash,scope)
    else if(files)library.show()
    else if(!started){
      started=true
      loadRecording(requested,ui,scope).then(value=>{player=value}).catch(e=>{
        txt('note',e.message)
        txt('origin','')
        txt('elapsed','无法预览')
      })
    }
  },{immediate:true})
  el('showRecording').onclick=()=>{location.hash=''}
  el('showLibrary').onclick=()=>{location.hash='library'}
  el('showMap').onclick=()=>{location.hash='map'}
  window.addEventListener('hashchange',select)
  onScopeDispose(()=>window.removeEventListener('hashchange',select))
}

async function loadRecording(requested,{el,txt,fmt,num,setup,draw},scope){
  txt('origin','读取本机 rosbag2…')
  const records=await read('./library')
  if(!records.length){txt('origin','未找到本地数据');throw Error('本地还没有已完成的录包')}
  const name=requested==='latest'?records[0].name:requested
  const url=n=>'./?replay='+encodeURIComponent(n)
  for(const {name:n,created} of records){
    el('bag').add(new Option(stamp(new Date(created)),n,false,name===n))
  }
  el('bag').onchange=()=>location.assign(url(el('bag').value))
  const query='?dataset='+encodeURIComponent(name)
  const {start:epoch,duration,streams,quality,indexed,imuCount}=await read('./replay'+query)
  history.replaceState(null,'',url(name)+location.hash)
  const rows=streams.map(s=>({...s,frames:0,hz:s.mean_hz,mbps:s.mean_mbps,interval_ms:s.mean_interval_ms,
    selected:true,supported:true,present:true,origin:[name],publishers:['rosbag2']}))
  const pc=rows.find(r=>r.type.endsWith('/PointCloud2')), imu=rows.find(r=>r.type.endsWith('/Imu'))
  el('density').selectedIndex=1
  setup(rows)
  txt('origin','')
  txt('health',name)
  txt('battery',fmt(duration/1000,2))
  txt('topics',num(pc?.events.length));txt('throughput',num(imuCount??imu?.events.length))
  txt('rate',fmt(pc?.hz));txt('alarm',fmt(imu?.hz))
  set('.quality h2','录包采样间隔')
  txt('runtime',indexed?'按需回放 · IMU 已抽样，未做全量时序检测':fmt(duration/1000,3)+' s · '+rows.reduce((sum,r)=>sum+r.events.length,0)+' 条雷达消息')
  set('.quality footer','频率和间隔按本机录制时间计算，间隔超过 2.5 秒计作中断。')
  set('.browser footer','频率和负载为全段平均值。')
  el('inspectPlayback').disabled=false
  el('imu').hidden=!imu
  const cursor=imu?traces(el('imu'),imu.events,duration):null
  if(!imu){el('imu').hidden=true;txt('imuSource','未录制雷达 IMU')}
  const position=ref(0),running=ref(duration>0&&!el('recordingPanel').hidden)
  function jump(ms){
    running.value=false
    position.value=ms
  }
  const frames=pc?.events||imu?.events||[]
  const speed=ref(1)
  const elapsed=Vue.computed(()=>fmt(position.value/1000)+' / '+fmt(duration/1000)+' s')
  function step(forward){
    const i=forward?countAt(frames,position.value):countAt(frames,position.value-.0001)-1
    jump(frames[Math.max(0,Math.min(frames.length-1,i))][0])
  }
  el('previousScan').onclick=()=>step(false)
  el('nextScan').onclick=()=>step(true)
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
    el('jump').onclick=()=>jump(Number(choices.value))
  }
  function update(ms){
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
      pc.url='./replay-cloud'+query+'&frame='+n
      txt('cloudTopic',(pc.frames?'第 '+n+' / '+pc.events.length+' 帧':'首帧预览')+'　·　'+fmt(pc.events[n-1][0]/1000,3)+' s')
      draw(pc.frames?pc:{...pc,frames:1})
    }else{draw(null);txt('cloudMsg','未录制点云')}
    if(imu){
      cursor(ms)
      const a=imu.sample?.linear_acceleration
      txt('imuSource',a?['x','y','z'].map(k=>k.toUpperCase()+' '+fmt(a[k],3)).join('　　'):'等待首帧')
    }
  }
  scope.run(()=>{
    const transport=Vue.createApp({components:{SvgIcon},render:AS2Views.transport,
      setup:()=>({frames,position,duration,running,jump,step,speed,elapsed})})
    transport.mount(el('transportBar'))
    onScopeDispose(()=>transport.unmount())
    watch(position,update,{immediate:true})
    watch(running,(playing,_,cleanup)=>{
      if(!playing)return
      let last=performance.now()
      const timer=setInterval(()=>{
        const now=performance.now()
        position.value=(position.value+(now-last)*speed.value)%duration
        last=now
      },60)
      cleanup(()=>clearInterval(timer))
    },{immediate:true})
  })
  return {pause(){running.value=false}}
}
