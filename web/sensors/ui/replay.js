import {icon,tool,pageHeading,timeline} from '/workspace.js'
import {request} from './api.js'
import {node,createLibrary,toast} from './library.js'
import {mapReview} from './review.js'
import {simReview} from './sim-review.js'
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
  const start=events[0][0],end=events.at(-1)[0]||duration
  const w=canvas.width=880,h=canvas.height=540
  const ctx=canvas.getContext('2d')
  const x=ms=>44+(ms-start)/Math.max(1,end-start)*(w-52)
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

const walkPanel=document.getElementById('walkPanel')
let maps
function openMap(){
  if(!maps){
    maps=import('./mapping.js').then(module=>module.mount(walkPanel)).catch(()=>{
      walkPanel.textContent='地图工作区加载失败，请刷新'
      maps=null
    })
  }
  maps.then(view=>{if(!walkPanel.hidden)view?.show(location.hash)})
}

function setupPlayback({el,browser}){
  const panel=el('recordingPanel')
  panel.append(el('playbackTemplate').content.cloneNode(true))
  const find=selector=>panel.querySelector(selector)
  const more=el('qMore')
  more.insertAdjacentHTML('beforeend',icon('up',14))
  more.onclick=()=>{
    const extra=el('qExtra')
    extra.hidden=!extra.hidden
    more.setAttribute('aria-expanded',!extra.hidden)
    more.firstChild.textContent=extra.hidden?'更多统计':'收起统计'
  }
  el('topicPane').append(find('.browser'))
  const tabs=[...el('analysisTabs').children]
  tabs.forEach((b,index)=>b.onclick=()=>{
    tabs.forEach((t,i)=>t.setAttribute('aria-pressed',i===index))
    el('signals').hidden=el('bagSummary').hidden=index!==0
    el('topicPane').hidden=index!==1
    el('inspection').hidden=index!==2
    el('playSide').scrollTop=0
    if(index===1)browser()
  })
  tabs[0].click()
  el('selectBag').innerHTML=icon('data',17)
  el('selectBag').append(el('bag'))
  el('pointOptions').append(el('color'),el('density'))
  el('bagSummary').append(find('.kpis'))
  el('signals').append(el('imuPanel'))
  el('playScene').append(el('cloud'),el('cloudTopic'),find('.sub'))
  const zoom=document.createElement('div')
  zoom.className='stage-zoom'
  for(const [id,key,title] of [['zoomIn','plus','放大'],['zoomOut','minus','缩小'],['reset','reset','复位']]){
    const button=el(id)||tool(key,title)
    button.id=id;button.className='ws-tool'
    button.setAttribute('aria-label',title);button.title=title
    button.innerHTML=icon(key)
    zoom.append(button)
  }
  el('playScene').append(zoom)
  el('pointOptions').append(tool('fold','切换分析面板',()=>el('playback').classList.toggle('wide')))
  for(const id of ['seek','play','elapsed','speed'])el(id).remove()
  el('cloudMsg').textContent=''
  el('imuTitle').textContent='雷达 IMU 加速度'
  el('imuSource').textContent=''
  el('imu').hidden=true
  set('#imuPanel .legend','独立刻度 · m/s²')
  const captions=['点云帧数','雷达 IMU 帧数','点云均值 · Hz','录制时长 · s','IMU 均值 · Hz']
  panel.querySelectorAll('.kpis small').forEach((x,i)=>x.textContent=captions[i])
}

export function start(requested,ui){
  const {el,txt}=ui,panel=el('recordingPanel'),assets=el('libraryPanel')
  const view=node('div');view.id='localReview';assets.after(view)
  const library=createLibrary(assets,r=>{location.hash='view/'+r.id})
  const exp=el('resourceExport')
  exp.insertAdjacentHTML('afterbegin',icon('download',16))
  let dispose,version=0,ready=false
  const positions=new Map()
  const toList=()=>{location.hash='library'}
  const headingFor=name=>pageHeading('数据中心',name,toList,'showLibrary')
  async function select(){
    const token=++version
    dispose?.();dispose=null
    view.replaceChildren()
    if(ready)panel.querySelector('#transportBar')?.replaceChildren()
    el('replayDiagnostics')?.close()
    const hash=location.hash.slice(1),map=hash==='map'||hash.startsWith('map/'),files=hash==='library'||hash==='trash'
    panel.hidden=assets.hidden=view.hidden=true
    walkPanel.hidden=!map
    document.body.classList.toggle('mapping',map)
    const heading=map?'地图导航':'数据中心'
    if(map||files)pageHeading(heading)
    if(hash==='trash')headingFor('回收站')
    for(const a of document.querySelectorAll('.rail [data-page]')){
      if(a.dataset.page===(map?'map':'replay'))a.setAttribute('aria-current','page')
      else a.removeAttribute('aria-current')
      if(a.dataset.page==='replay')a.setAttribute('href','#library')
      if(a.dataset.page==='map')a.setAttribute('href','#map')
    }
    el('resourceHeader').hidden=map
    el('resourceImport').hidden=!files
    exp.hidden=true
    if(map){library.pause();openMap();return}
    maps?.then(v=>v?.pause())
    if(files){
      assets.hidden=false
      await library.show(hash==='trash')
      return
    }
    library.pause()
    if(!library.items().length)await library.refresh()
    if(token!==version)return
    const id=hash.startsWith('view/')?hash.slice(5):requested
    const rows=library.items().filter(x=>!x.deleted)
    const r=rows.find(x=>id==='latest'?x.type==='bag':x.id===id)
    if(!r){toast('没有可查看的资源');location.replace('#library');return}
    headingFor(r.name)
    exp.hidden=false;exp.onclick=()=>library.export(r)
    if(r.type!=='bag'){
      view.hidden=false;view.replaceChildren()
      dispose=r.type==='map'?mapReview(view,r):simReview(view,r)
      return
    }
    panel.hidden=false
    if(!ready){setupPlayback(ui);ready=true}
    const bag=el('bag')
    bag.replaceChildren(...rows.filter(x=>x.type==='bag').map(x=>new Option(x.name,x.id,false,r.id===x.id)))
    bag.onchange=()=>{location.hash='view/'+bag.value}
    const ac=new AbortController()
    dispose=()=>{ac.abort();ui.clear()}
    try{
      const player=await loadRecording(r.id,ui,ac.signal,positions.get(r.id)||0)
      if(!ac.signal.aborted)dispose=()=>{positions.set(r.id,player.time());player.dispose();ac.abort();ui.clear()}
    }catch(e){if(!ac.signal.aborted){txt('origin','');txt('note',e.message);txt('cloudTopic','无法预览')}}
  }
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!e.defaultPrevented&&!e.target.closest('input,textarea,select')&&!el('resourceHeader').hidden&&!document.querySelector('dialog[open]')&&!e.wasImmersive)el('showLibrary')?.click()
  })
  window.addEventListener('hashchange',select)
  select()
}

async function loadRecording(name,{el,txt,fmt,num,setup,draw},signal,start){
  txt('note','');txt('origin','正在读取录包…');txt('cloudTopic','');txt('imuSource','')
  el('imu').hidden=true;el('timing').hidden=true
  el('transportBar').replaceChildren()
  for(const key of ['topics','rate','alarm','battery','throughput'])txt(key,'—')
  const query='?dataset='+encodeURIComponent(name)
  const readAt=at=>request('/replay'+query+'&at='+Math.floor(at),null,signal)
  let data=await readAt(start)
  if(signal.aborted)return
  const {duration,start:epoch}=data
  let rows,pc,imu,frames,cursor,quality,player,page,waiting,prefetch,latest=start,delay
  function step(dir){
    const ms=player.time()
    const i=dir>0?countAt(frames,ms):countAt(frames,ms-.0001)-1
    const candidate=frames[i]?.[0]??(dir>0?page.next:page.prev)
    if(candidate!=null)player.go(candidate)
  }
  let currentFrame,activeIssue,markers
  function install(data){
    page=data;quality=data.quality
    rows=data.streams.map(s=>({...s,frames:0,hz:s.mean_hz,mbps:s.mean_mbps,interval_ms:s.mean_interval_ms,
      selected:true,supported:true,present:true,origin:[name],publishers:['rosbag2']}))
    pc=rows.find(r=>r.type.endsWith('/PointCloud2'));imu=rows.find(r=>r.type.endsWith('/Imu'))
    frames=pc?.events||imu?.events||[]
    setup(rows)
    txt('origin','')
    txt('battery',fmt(duration/1000,2))
    txt('topics',num(pc?.total));txt('throughput',num(imu?.total))
    txt('rate',fmt(pc?.hz));txt('alarm',fmt(imu?.hz))
    const range=data.partial?'当前片段 '+fmt(data.begin/1000,1)+' – '+fmt(data.end/1000,1)+' s':'全段'
    const total=rows.reduce((sum,r)=>sum+r.total,0)
    txt('qScope',data.partial?'当前片段':fmt(duration/1000,2)+' s · '+num(total)+' 条消息')
    txt('qRange',data.partial?range:'全段')
    const metrics=(id,fields)=>{
      const target=el(id)
      target.replaceChildren()
      for(const [label,key,unit] of fields){
        const tr=target.insertRow(),th=node('th',label)
        th.scope='row'
        if(unit)th.append(node('small',unit))
        tr.append(th)
        for(const r of [pc,imu]){
          const v=r?.[key]
          const cell=tr.insertCell()
          cell.textContent=unit?fmt(v):num(v)
          if(r)cell.title=r.topic
        }
      }
    }
    metrics('qBase',[['平均频率','mean_hz','Hz'],['平均间隔','mean_interval_ms','ms'],['最大间隔','max_gap_ms','ms']])
    metrics('qExtra',[['P95 间隔','p95_ms','ms'],['P99 间隔','p99_ms','ms'],['时间倒退','backwards'],['重复时间','duplicates'],['中断 > 2.5 s','gaps_over_2500ms'],['解码错误','errors']])
    set('.browser footer',range+' · 平均频率与负载')
    el('imu').hidden=!imu?.events.length
    cursor=imu?.events.length?traces(el('imu'),imu.events,duration):null
    if(!cursor)txt('imuSource','当前片段无雷达 IMU')
    el('issue').replaceChildren()
    el('scanTime').hidden=true
    el('timing').hidden=!quality
    currentFrame=null
    activeIssue=null
    markers=new Map()
    if(quality){
      const {cloud,covered,continuous,sufficient}=quality
      const choices=el('issue')
      const status=el('continuity')
      status.dataset.state=!sufficient?'unknown':continuous?'good':'warn'
      status.textContent=!sufficient?'样本不足':continuous?'设备时间连续':'设备时间不连续'
      status.insertAdjacentHTML('afterbegin',icon(!sufficient?'clock':continuous?'checked':'warning',17))
      txt('qMax',fmt(cloud.device.max_gap_ms,1))
      el('qMax').nextElementSibling.hidden=cloud.device.max_gap_ms==null
      txt('qCovered',cloud.count?num(covered):'—')
      txt('qCount',cloud.count?'/ '+num(cloud.count)+' 帧':'')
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
        const channel=isCloud?pc:imu
        const frame=(isCloud?'点云':'IMU')+' #'+(channel.offset+index)
        options.push({at:channel.events[index-1][0],stream,index,frame,label,delta,priority:isCloud&&!!delta?0:1})
      }
      options.sort((a,b)=>a.priority-b.priority||a.at-b.at)
      el('qIssues').hidden=!options.length
      txt('qIssueCount',options.length+' 处')
      for(const o of options){
        const button=node('button')
        const detail=o.frame+' · '+o.label+o.delta
        button.title=detail+' · '+fmt(o.at/1000,3)+' s'
        button.setAttribute('aria-label','跳转并暂停，'+detail)
        button.append(node('b',o.frame),node('span',o.label))
        if(o.delta)button.append(node('small',o.delta.trim()))
        button.insertAdjacentHTML('beforeend',icon('next',14))
        button.onclick=()=>player.go(o.at)
        markers.set(o.stream+':'+o.index,button)
        choices.append(button)
      }
      choices.scrollTop=0
      player.tracks([['点云',pc?.events.map(e=>e[0])||[],'#2358cb'],['IMU',imu?.events.map(e=>e[0])||[],'#0b9281'],['异常',options.map(o=>o.at),'#d35521']])
    }
  }
  function update(ms){
    latest=ms
    if(signal.aborted)return
    if(ms<page.begin||ms>page.end){
      clearTimeout(delay)
      if(!waiting)delay=setTimeout(async()=>{
        waiting=true
        try{
          const next=await (prefetch&&latest>=page.end&&latest<page.end+4000?prefetch:readAt(latest))
          if(!signal.aborted){prefetch=null;if(next)install(next)}
        }catch(e){if(!signal.aborted){toast(e.message);player.go(page.begin)}}
        finally{waiting=false;if(!signal.aborted)player.draw()}
      },10)
      return
    }
    if(!prefetch&&page.end<duration&&ms>page.end-1200)prefetch=readAt(page.end+1).catch(()=>null)
    for(const row of rows){
      const n=row.frames=countAt(row.events,ms)
      const event=row.events[n-1]
      row.sample=event?.[2];row.last_size=event?.[1]
      row.last_wall=event?(epoch+event[0])/1000:null
    }
    const marker=markers.get('imu:'+imu?.frames)||markers.get('cloud:'+pc?.frames)
    if(marker!==activeIssue){
      activeIssue?.removeAttribute('aria-current')
      marker?.setAttribute('aria-current','true')
      activeIssue=marker
    }
    if(pc?.events.length){
      const n=pc.frames||1
      const scan=quality?.cloud.frames[pc.frames-1]
      if(currentFrame!==scan){
        currentFrame=scan
        el('scanTime').hidden=!scan
        if(scan){
          const gap=x=>x==null?'—':fmt(x,2)+' ms'
          txt('qFrame','点云 #'+(n+pc.offset))
          txt('qDevice',gap(scan.device_delta_ms))
          txt('qArrival',gap(scan.arrival_delta_ms))
          txt('qPoints',scan.point_range_ns?scan.point_range_ns.map(t=>fmt(t/1e9,6)).join(' – ')+' s':'—')
          const covered=scan.imu_covered
          txt('qImu',covered?'IMU 已覆盖':scan.issues.some(k=>k.startsWith('imu_'))?'IMU 覆盖不足':'IMU 未知')
          el('qImu').dataset.state=covered?'good':'unknown'
        }
      }
      pc.url='/replay-cloud'+query+'&frame='+(n+pc.offset)
      txt('cloudTopic',(pc.frames?'第 '+(n+pc.offset)+' / '+pc.total+' 帧':'首帧预览')+'　·　'+fmt(pc.events[n-1][0]/1000,3)+' s')
      draw({...pc,frames:n+pc.offset})
    }else{draw(null);txt('cloudMsg','未录制点云')}
    if(cursor){
      cursor(ms)
      const a=imu.sample?.linear_acceleration
      txt('imuSource',a?['x','y','z'].map(k=>k.toUpperCase()+' '+fmt(a[k],3)).join('　　'):'等待首帧')
    }

    el('previousScan').disabled=ms<=(frames[0]?.[0]??0)&&page.prev==null
    el('nextScan').disabled=ms>=(frames.at(-1)?.[0]??duration)&&page.next==null
  }
  signal.addEventListener('abort',()=>clearTimeout(delay))
  el('analysisTabs').firstElementChild.click()
  el('density').selectedIndex=1
  player=timeline(el('transportBar'),duration,update,step,start)
  install(data)
  player.go(start||pc?.events[0]?.[0]||0)
  return player
}
