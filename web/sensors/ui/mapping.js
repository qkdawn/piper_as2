import {icon,tool,pageHeading} from '/workspace.js'
import * as T from './three.module.min.js'
import {cloudViewport,gridTile} from './scene.js'

import {request as json,cloud as loadCloud} from './api.js'
const request=(url,payload)=>json(url,payload,AbortSignal.timeout(15000),'请求失败')
const byId=id=>document.getElementById(id)
const fmt=n=>n.toLocaleString('zh-CN')
const date=s=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const bagTime=s=>date(s.replace(/^as2-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-\d+Z$/,'$1-$2-$3T$4:$5:$6Z'))
const text=(key,value)=>{byId(key).textContent=value}
const show=(key,on)=>{byId(key).hidden=!on}
function renderer(){
  const canvas=byId('mapGrid'),ctx=canvas.getContext('2d')
  let grid,tile,dim=2,ratio=1,tx=0,ty=0,drag,scene3d,route
  function draw(){
    if(dim===3)return scene3d?.draw()
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(!w||!h)return
    const dpr=Math.min(2,window.devicePixelRatio)
    canvas.width=w*dpr;canvas.height=h*dpr
    ctx.scale(dpr,dpr)
    const cx=w/2+tx,cy=h/2+ty
    const scale=ratio*(grid?Math.min((w-64)/grid.width,(h-90)/grid.height):24)
    const step=grid?scale/grid.resolution:48
    const unit=2**Math.floor(Math.log2(90/step)),spacing=unit*step
    ctx.strokeStyle='#dae5f1';ctx.beginPath()
    for(let x=cx%spacing;x<w;x+=spacing){ctx.moveTo(x,0);ctx.lineTo(x,h)}
    for(let y=cy%spacing;y<h;y+=spacing){ctx.moveTo(0,y);ctx.lineTo(w,y)}
    ctx.stroke()
    if(!grid){text('mapScale','');return}
    const left=cx-grid.width*scale/2,top=cy-grid.height*scale/2
    ctx.imageSmoothingEnabled=false
    ctx.drawImage(tile,left,top,grid.width*scale,grid.height*scale)
    ctx.strokeStyle='#2562d0';ctx.lineWidth=2.5;ctx.beginPath()
    let last
    for(const [x,y] of grid.track||[]){
      last=[left+(x-grid.origin[0])*step,top+grid.height*scale-(y-grid.origin[1])*step]
      ctx.lineTo(...last)
    }
    ctx.stroke()
    if(last){
      ctx.fillStyle='#2562d0';ctx.strokeStyle='#fff';ctx.beginPath()
      ctx.arc(...last,5,0,Math.PI*2);ctx.fill();ctx.stroke()
    }
    const length=[.01,.02,.05,.1,.2,.5,1,2,5,10,20,50].filter(n=>n*step<=110).pop()||.01
    byId('mapScale').style.setProperty('--scale',length*step+'px')
    text('mapScale',length>=1?length+' m':Math.round(length*100)+' cm')
  }
  function reset(){
    ratio=1;tx=ty=0;scene3d?.view.reset();draw()
  }
  function zoom(f){
    if(dim===3)return scene3d?.view.zoom(1/f)
    ratio=Math.max(.25,Math.min(12,ratio*f));draw()
  }
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]}
  canvas.onlostpointercapture=canvas.onpointerup=()=>{drag=null}
  canvas.onpointermove=e=>{
    if(!drag)return
    tx+=e.clientX-drag[0];ty+=e.clientY-drag[1]
    drag=[e.clientX,e.clientY];draw()
  }
  canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-e.deltaY*.001))}
  byId('mapZoom').append(tool('plus','放大地图',()=>zoom(1.25)),tool('minus','缩小地图',()=>zoom(.8)),tool('reset','重置视角',reset))
  new ResizeObserver(draw).observe(byId('mapViewport'))
  function clear3d(){
    scene3d?.update(null)
    if(route){
      scene3d.scene.remove(route)
      route.geometry.dispose();route.material.dispose()
      route=null
    }
  }
  const cut=byId('mapCut')
  const ceiling=new T.Plane(new T.Vector3(0,0,-1),1.6)
  cut.onclick=()=>{
    const on=cut.getAttribute('aria-pressed')!=='true'
    cut.setAttribute('aria-pressed',String(on))
    if(scene3d)scene3d.renderer.clippingPlanes=on?[ceiling]:[]
    draw()
  }
  function renderCloud(points){
    clear3d()
    scene3d??=cloudViewport('mapCloud',{eye:[2,-3,4],bg:0x101e32,grid:[60,0x42607e,0x243852,-.035],
      angles:[-1.08,.8],range:[1/12,4],limits:[.02,1.56],size:2.25})
    scene3d.update(points,3,(c,p,i)=>c.setHSL(.61-T.MathUtils.clamp(p[i+2]/2.2,0,1)*.57,.9,.61),true)
    if(grid?.track?.length>1){
      route=new T.Line(new T.BufferGeometry().setFromPoints(grid.track.map(([x,y])=>new T.Vector3(x,y,.08))),
        new T.LineBasicMaterial({color:0x57e4ff,depthTest:false}))
      route.renderOrder=2
      scene3d.scene.add(route)
    }
    draw()
  }
  function setGrid(data){
    grid=data
    if(!data){clear3d();reset();return}
    tile=gridTile(data,0xff6b4c31,0xffe6d9cd)
    draw()
  }
  return {setGrid,renderCloud,reset,dimension(n){
    dim=n;show('mapGrid',dim===2);show('mapCloud',dim===3)
    byId('mapDesk').classList.toggle('three',dim===3)
    reset()
  }}
}

function script(src){
  return new Promise((resolve,reject)=>{
    const tag=document.createElement('script')
    tag.src=src;tag.onload=resolve;tag.onerror=reject;document.head.append(tag)
  })
}
async function plan(grid){
  const host=byId('mapPlanner')
  const root=host.shadowRoot||host.attachShadow({mode:'open'})
  const [html]=await Promise.all([
    fetch('/walk/index.html').then(res=>res.text()),
    window.initPlanner||script('/walk/ui.js'),
    typeof WalkPlan==='undefined'&&script('/walk/planner.js')
  ])
  const style=document.createElement('link')
  style.rel='stylesheet';style.href='/walk/style.css'
  root.replaceChildren(style,new DOMParser().parseFromString(html,'text/html').getElementById('routePlanner'))
  return window.initPlanner(grid,root)
}

export async function mount(host){
  const html=await fetch('/mapping.html')
  if(!html.ok)throw Error()
  host.innerHTML=await html.text()
  const view=renderer(),desk=byId('mapDesk')
  const choice=byId('mapChoice'),bag=byId('mapBag'),source=byId('mapSource'),name=byId('mapName'),res=byId('mapResolution')
  let mode='view',dim=2,job={phase:'idle'},catalog=[],bags=[],sensor={},grid,visible=false
  let activeKey='',loaded='',pending='',error='',busy=false,planner,interval,sequence=0,reading=false
  const titles={onboard:'机载录制',view:'地图信息',live:'实时建图',offline:'离线建图'}
  const labels={running:'建图中',stopping:'结束中',ready:'待保存',saved:'已保存',error:'已中断'}
  const own=()=>mode===job.mode&&job.phase!=='saved'
  const locked=()=>['running','stopping','ready'].includes(job.phase)
  const current=()=>mode==='view'?choice.value:own()&&job.frames?job.id:''
  const fail=e=>{error=e.message||'服务未响应';render()}
  function row(iconName,label,value){
    const el=document.createElement('div'),b=document.createElement('b')
    el.innerHTML=icon(iconName,16)
    b.textContent=value
    el.append(label,b)
    return el
  }
  function render(){
    const saved=catalog.find(m=>m.id===choice.value),data=mode==='view'?saved:own()?job:null
    const running=own()&&['running','stopping'].includes(job.phase),ready=own()&&job.phase==='ready'
    const other=locked()&&!own(),link=sensor.source
    const cloud=sensor.rows?.find(r=>r.topic==='rt/utlidar/cloud_livox_mid360')
    const dataset=bags.find(b=>b.name===bag.value)
    const viewMode=mode==='view'
    for(const el of desk.querySelectorAll('[data-mode]'))el.setAttribute('aria-pressed',String(el.dataset.mode===mode))
    for(const el of desk.querySelectorAll('[data-dim]'))el.setAttribute('aria-pressed',String(+el.dataset.dim===dim))
    text('mapTitle',titles[mode])
    show('mapOnboard',mode==='onboard')
    const fixed=running&&mode==='onboard'&&['capture','sync'].includes(job.stage)
    byId('mapSeconds').disabled=busy||locked()
    if(own()&&job.seconds&&locked())byId('mapSeconds').value=String(job.seconds)
    text('onboardInfo',fixed?(job.stage==='capture'?'正在请求机载录制 · 到时自动同步':'正在同步并校验 SHA-256'):'通过有线连接定时录制，结束后自动同步到电脑建图。保留机载原件。')
    text('mapStart',mode==='onboard'?'录制并建图':'开始建图')
    show('mapLive',mode==='live');show('mapOffline',mode==='offline')
    show('mapSaved',viewMode);show('mapSetup',!viewMode)
    text('taskState',viewMode?other?'建图任务':'':own()?labels[job.phase]||'':'')
    text('mapCaption',viewMode?saved?.name||'':name.value.trim()||titles[mode])
    text('mapBadge',dim===2?'二维栅格':'三维点云')
    const wait=pending?'加载地图…':fixed?(job.stage==='capture'?'等待机载录制完成':'校验录包中'):running?'等待有效点云':viewMode?'暂无地图':mode==='onboard'?'等待机载录制':mode==='live'?'等待实时建图':'等待离线建图'
    text('mapEmpty',grid||loaded?'':wait)
    text('mapSize',grid?(grid.width*grid.resolution).toFixed(2)+' × '+(grid.height*grid.resolution).toFixed(2)+' m　·　'+grid.resolution*100+' cm / 格':'')
    show('mapCut',dim===3&&!!grid)
    show('trackKey',!!grid?.track?.length)
    for(const option of source.options)option.disabled=!!sensor.sources&&!sensor.sources.includes(option.value)
    if(link)source.value=link
    if(!link&&source.selectedOptions[0]?.disabled)source.value=[...source.options].find(o=>!o.disabled)?.value||''
    source.disabled=busy||!!link
    text('mapConnect',link?'断开':'连接')
    byId('mapConnect').disabled=busy||running||!!sensor.record?.recording||(!link&&!source.value)
    text('mapLink',!link?'未连接':link==='rtc'?'WebRTC 不提供雷达点云':sensor.body_only?'仅连接机身':cloud&&!cloud.selected?'未订阅雷达点云':cloud?.fresh?'点云 '+Number(cloud.hz).toFixed(1)+' Hz':'等待雷达点云')
    text('bagInfo',dataset?dataset.seconds.toFixed(2)+' s · '+fmt(dataset.count)+' 条消息':'暂无可选录包')
    res.disabled=bag.disabled=busy||locked()
    name.disabled=busy||other
    show('mapStart',!viewMode&&!locked())
    const oldServer=['live','onboard'].includes(mode)&&!Object.hasOwn(sensor,'onboard')
    byId('mapStart').disabled=oldServer||busy||(mode==='onboard'?false:mode==='offline'?!dataset:(!link&&!source.value)||link==='rtc'||sensor.body_only)
    show('mapRetry',own()&&job.phase==='error'&&job.stage==='sync'&&!!job.remote)
    show('mapEnd',running&&!fixed);text('mapEnd',mode==='live'?'结束建图':'停止处理')
    byId('mapEnd').disabled=busy||job.phase==='stopping'
    show('mapVersion',ready&&catalog.some(m=>m.id!=='walk'))
    show('mapSave',ready);byId('mapSave').disabled=busy||!name.value.trim()
    show('mapDiscard',ready);show('mapResume',other)
    show('mapPlan',viewMode&&!!grid);show('mapExport',viewMode&&!!(grid||loaded))
    const large=grid&&grid.width*grid.height>100000
    const previewOnly=grid&&(grid.yaw||grid.resolution<.025||grid.resolution>.10||grid.mode&&grid.mode!=='trinary')
    byId('mapPlan').disabled=busy||!!large||!!previewOnly
    byId('mapExport').href='/maps/export?id='+encodeURIComponent(choice.value)
    text('mapRecordHint',!own()&&link?'复用当前连接，保留已有录制和订阅':running?(job.owns_recording?'电脑录制中 · 随建图结束':'沿用手动录制 · 结束后继续'):
      ready?'录包已关联到本次任务':'开始时自动连接，在电脑录制点云和雷达 IMU')
    const stats=[]
    if(data?.timing){
      stats.push(row('clock','点云最大间隔',data.timing.cloud.max_ms+' ms'))
      stats.push(row('clock','IMU 最大间隔',data.timing.imu.max_ms+' ms'))
      stats.push(row('pulse','点云新增滞后',data.timing.cloud.lag_ms+' ms'))
    }
    if(data?.remote)stats.push(row('chip','机载原件',data.remote))
    if(data?.parent){
      const prev=catalog.find(m=>m.id===data.parent)
      stats.push(row('layers','地图版本','第 '+data.revision+' 版'))
      if(prev){
        const a=document.createElement('a')
        a.href='#map/'+prev.id
        a.textContent='查看上一版 · '+prev.name
        stats.push(a)
      }
    }
    if(data?.dataset)stats.push(row('data','关联录包',bagTime(data.dataset)))
    if(data?.record_result)stats.push(row('pulse','录包点云 / IMU',fmt(data.record_result.clouds)+' / '+fmt(data.record_result.imu)))
    if(data?.record_result?.dropped)stats.push(row('warning','队列丢弃',fmt(data.record_result.dropped)))
    if(viewMode&&data?.source)stats.push(row('data','来源',data.mode==='onboard'?'机载录制':data.mode==='offline'?bagTime(data.source):({wifi:'无线 DDS',wired:'有线 DDS',bridge:'Zenoh Bridge'})[data.source]))
    if(!viewMode||data?.frames){
      stats.push(row('layers','融合帧数',fmt(data?.frames||0)+(data?.original?' / '+data.original:'')))
      stats.push(row('scan','点云数量',fmt(data?.points||0)))
    }
    if(grid){
      stats.push(row('grid','已观测面积',((grid.cells.free+grid.cells.occupied)*grid.resolution**2).toFixed(2)+' m²'))
      stats.push(row('map','栅格尺寸',grid.width+' × '+grid.height))
      if(data?.rmse!=null)stats.push(row('pulse','末帧配准误差',(data.rmse*100).toFixed(1)+' cm'))
    }
    if(data?.created)stats.push(row('clock','保存时间',date(data.created)))
    byId('mapStats').replaceChildren(...stats)
    const gap=data?.total<data?.original?'雷达时间不连续，选用最长连续段 '+data.total+' 帧。':''
    text('mapMessage',error||(oldServer&&sensor.sources?'采集服务版本较旧，请重启后使用自动录制。':'')||data?.message||(mode==='live'&&sensor.error)||
      (previewOnly&&viewMode?'路径规划仅支持无旋转、分辨率 2.5 至 10 cm 的三值栅格。当前地图可预览和导出。':large&&viewMode?'此图超过路径规划的 10 万格上限，可查看或导出。':gap))
  }

  async function preview(){
    const id=current(),saved=mode==='view'&&catalog.find(m=>m.id===id)
    const onlyCloud=saved?.hasGrid===false
    for(const b of desk.querySelectorAll('[data-dim]'))b.disabled=+b.dataset.dim===2?onlyCloud:saved?.hasCloud===false
    if(onlyCloud||saved?.hasCloud===false){
      const next=onlyCloud?3:2
      if(dim!==next)view.dimension(dim=next)
    }
    const key=id+':'+(mode==='view'?0:job.frames)+':'+dim
    if(activeKey!==id){
      activeKey=id;loaded='';grid=null;pending=''
      view.setGrid(null)
    }
    if(!id||pending||key===loaded){render();return}
    pending=key;render()
    const query='?id='+encodeURIComponent(id)
    try{
      const [data,xyz]=await Promise.all([onlyCloud?null:request('/maps/grid'+query),dim===3?loadCloud('/maps/cloud'+query,AbortSignal.timeout(15000)):null])
      if(pending!==key||current()!==id)return
      grid=data
      view.setGrid(data)
      if(xyz)view.renderCloud(xyz)
      loaded=key
    }catch(e){
      if(pending===key)error=e.message||'地图渲染失败'
    }finally{
      if(pending===key)pending=''
      render()
    }
  }
  function mapHeading(){
    if(!visible||host.hidden)return
    const selected=location.hash.split('/')[1]
    const current=mode==='view'?catalog.find(m=>m.id===selected)?.name:titles[mode]
    pageHeading('地图导航',current,()=>{location.hash='map'})
  }
  function leavePlan(){
    planner?.dispose()
    planner=null
    desk.classList.remove('planning')
    show('mapPlanner',false)
    mapHeading()
  }
  function options(select,items,value,caption){
    select.replaceChildren(...items.map(x=>new Option(caption(x),value(x))))
  }
  async function refreshList(id,token){
    const [maps,records]=await Promise.all([request('/maps/list'),request('/library')])
    if(token!==sequence)return
    const previous=bag.value
    catalog=maps;bags=records
    options(choice,maps,m=>m.id,m=>m.name+(m.revision?' · v'+m.revision:''))
    options(byId('mapParent'),[{id:'',name:'新地图'},...maps.filter(m=>m.id!=='walk')],m=>m.id,m=>m.id?'保留原图，另存为新版 · '+m.name:m.name)
    if(maps.some(m=>m.id===id))choice.value=id
    options(bag,bags,b=>b.name,b=>b.title||(b.name.startsWith('as2-')?bagTime(b.name):b.name))
    if(records.some(b=>b.name===previous))bag.value=previous
  }
  async function tick(){
    if(!visible||busy||reading||document.hidden)return
    reading=true
    const token=sequence
    try{
      const [next,link]=await Promise.all([request('/maps/status'),['live','onboard'].includes(mode)?request('/state'):null])
      if(token!==sequence||busy||!visible)return
      if(mode==='view'&&loaded&&!pending&&next.phase===job.phase&&next.id===job.id)return
      job=next
      if(link)sensor=link
      if(own()&&locked()){
        res.value=String(job.resolution)
        if(mode==='offline')bag.value=job.source
      }
      await preview()
    }catch(e){if(token===sequence)fail(e)}
    finally{reading=false}
  }
  async function action(op,retry=false){
    if(busy)return
    busy=true;error='';sequence++;render()
    try{
      if(op==='connect'){
        sensor=await request(sensor.source?'/stop':'/start',sensor.source?{}:{source:source.value,body_only:false})
      }else{
        job=await request('/maps/action',{op,id:job.id,mode,retry,seconds:+byId('mapSeconds').value,parent:op==='save'?byId('mapParent').value:'',source:source.value,dataset:bag.value,resolution:+res.value,name:name.value.trim()})
        if(op==='save'){
          location.hash='map/'+job.id
          return
        }
        await preview()
      }
    }catch(e){fail(e)}
    finally{busy=false;render()}
  }
  for(const b of desk.querySelectorAll('[data-mode]')){
    b.insertAdjacentHTML('afterbegin',icon(b.dataset.icon,16))
    b.onclick=()=>{
      leavePlan()
      const next=b.dataset.mode
      if(next!==mode)location.hash=next==='view'?'map':'map/'+next
    }
  }
  for(const b of desk.querySelectorAll('[data-dim]'))b.onclick=()=>{
    dim=+b.dataset.dim;pending='';error=''
    view.dimension(dim);preview()
  }
  byId('mapConnect').onclick=()=>action('connect')
  byId('mapRetry').onclick=()=>action('start',true)
  byId('mapStart').onclick=()=>action('start')
  byId('mapEnd').onclick=()=>action('stop')
  byId('mapSave').onclick=()=>action('save')
  byId('mapDiscard').onclick=()=>{
    byId('dropDialog').returnValue=''
    byId('dropDialog').showModal()
  }
  byId('dropDialog').onclose=e=>{if(e.target.returnValue==='drop')action('discard')}
  byId('mapResume').onclick=()=>{location.hash='map/'+job.mode}
  byId('mapPlan').onclick=async()=>{
    if(!grid||busy)return
    busy=true;render()
    try{
      const planGrid=grid
      const next=await plan(planGrid)
      if(grid!==planGrid||!visible||mode!=='view'){next.dispose();return}
      planner=next;desk.classList.add('planning');show('mapPlanner',true)
      pageHeading('地图导航','离线路径规划',leavePlan,'backMap')
    }catch{fail(Error('规划器加载失败'))}
    finally{busy=false;render()}
  }
  choice.onchange=()=>{location.hash='map/'+choice.value}
  bag.onchange=()=>{error='';render()}
  name.oninput=render
  function pause(){
    visible=false;planner?.pause();clearInterval(interval);sequence++
  }
  async function showPage(hash){
    const [,target,dataset]=hash.split('/')
    const token=++sequence
    visible=true;error='';pending='';loaded=''
    mode=['live','offline','onboard'].includes(target)?target:'view'
    leavePlan()
    if(mode!=='view'&&job.phase==='saved'&&name.value===job.name)name.value=''
    if(!name.value)name.value='室内地图 '+date(Date.now())
    clearInterval(interval)
    try{
      await refreshList(target||choice.value,token)
      if(token!==sequence)return
      mapHeading()
      if(mode==='offline'&&dataset&&!locked()){
        bag.value=dataset
        if(!bag.value)error='所选录包已不可用'
      }
      byId('mapSide').scrollTop=0
      await tick()
      if(visible&&token===sequence)await preview()
    }catch(e){fail(e)}
    finally{
      if(visible&&token===sequence)interval=setInterval(tick,650)
    }
  }
  return {show:showPage,pause}
}
