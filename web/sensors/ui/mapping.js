import {positions} from './pcd.js'
import {icon,tool,el as byId,text} from '/workspace.js'
import * as T from './three.module.min.js'
import {viewport,dragView,pointLayer} from './scene.js'

async function request(url,payload){
  const options={cache:'no-store',signal:AbortSignal.timeout(15000)}
  if(payload)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
  const response=await fetch(url,options)
  if(!response.ok)throw Error((await response.json()).error||'请求失败')
  return url.startsWith('./maps/cloud')?await positions(response):response.json()
}
const fmt=n=>n.toLocaleString('zh-CN')
const date=s=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const show=(key,on)=>{byId(key).hidden=!on}
function renderer(){
  const canvas=byId('mapGrid'),ctx=canvas.getContext('2d')
  const tile=document.createElement('canvas')
  let grid,dim=2,ratio=1,tx=0,ty=0,az=-1.08,elev=.8,scene3d,cloud,route,reference
  function draw(){
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(dim===3){
      if(!scene3d)return
      const {camera,draw,dom}=scene3d
      const [x,y,r]=reference||[0,0,5],d=r/ratio*Math.max(1,dom.clientHeight/Math.max(1,dom.clientWidth))
      camera.position.set(x+d*Math.cos(az)*Math.cos(elev),y+d*Math.sin(az)*Math.cos(elev),d*Math.sin(elev))
      camera.lookAt(x,y,0)
      draw()
      return
    }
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
    ratio=1;tx=ty=0;az=-1.08;elev=.8;draw()
  }
  function zoom(f){ratio=Math.max(.25,Math.min(12,ratio*f));draw()}
  for(const el of [canvas,byId('mapCloud')]){
    dragView(el,(dx,dy)=>{
      if(dim===2){tx+=dx;ty+=dy}
      else{az-=dx*.008;elev=Math.max(.02,Math.min(1.56,elev+dy*.008))}
      draw()
    },delta=>zoom(Math.exp(-delta)))
  }
  byId('mapZoom').append(tool('plus','放大地图',()=>zoom(1.25)),tool('minus','缩小地图',()=>zoom(.8)),tool('reset','重置视角',reset))
  new ResizeObserver(draw).observe(byId('mapViewport'))
  function clear3d(){
    for(const obj of [cloud,route])if(obj){
      scene3d.scene.remove(obj);obj.geometry.dispose();obj.material.dispose()
    }
    cloud=route=reference=null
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
    if(!scene3d){
      scene3d=viewport('mapCloud',[2,-3,4],0x101e32)
      const grid3=new T.GridHelper(60,60,0x42607e,0x243852)
      grid3.rotation.x=Math.PI/2
      grid3.position.z=-.035
      scene3d.scene.add(grid3)
    }
    cloud=pointLayer(scene3d.scene,2.25)
    const geom=cloud.geometry,colors=new Float32Array(points.length),color=new T.Color()
    geom.setAttribute('position',new T.BufferAttribute(points,3))
    for(let i=0;i<points.length;i+=3){
      color.setHSL(.61-Math.min(1,Math.max(0,points[i+2]/2.2))*.57,.9,.61).toArray(colors,i)
    }
    geom.setAttribute('color',new T.BufferAttribute(colors,3))
    geom.computeBoundingBox()
    const center=geom.boundingBox.getCenter(new T.Vector3()),size=geom.boundingBox.getSize(new T.Vector3())
    reference=[center.x,center.y,Math.max(2,size.x,size.y,size.z)*1.56]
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
    tile.width=grid.width;tile.height=grid.height
    const c=tile.getContext('2d'),im=c.createImageData(tile.width,tile.height)
    const pixels=new Uint32Array(im.data.buffer)
    for(let y=0;y<tile.height;y++)for(let x=0;x<tile.width;x++){
      const v=data.pixels[(tile.height-1-y)*tile.width+x]
      pixels[y*tile.width+x]=v===0?0xff6b4c31:v===254?0xffffffff:0xffe6d9cd
    }
    c.putImageData(im,0,0);draw()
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
    fetch('./walk/index.html').then(res=>res.text()),
    window.initPlanner||script('./walk/ui.js'),
    typeof WalkPlan==='undefined'&&script('./walk/planner.js')
  ])
  const style=document.createElement('link')
  style.rel='stylesheet';style.href='./walk/style.css'
  root.replaceChildren(style,new DOMParser().parseFromString(html,'text/html').getElementById('routePlanner'))
  return window.initPlanner(grid,root)
}

export async function mount(host){
  const html=await fetch('./mapping.html')
  if(!html.ok)throw Error()
  host.innerHTML=await html.text()
  const view=renderer(),desk=byId('mapDesk')
  const choice=byId('mapChoice'),bag=byId('mapBag'),source=byId('mapSource'),name=byId('mapName'),res=byId('mapResolution')
  let mode='view',dim=2,job={phase:'idle'},catalog=[],bags=[],sensor={},grid,visible=false
  let activeKey='',loaded='',pending='',error='',busy=false,planner,interval,sequence=0,reading=false
  const titles={view:'地图信息',live:'实时建图',offline:'离线建图'}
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
    const viewMode=mode==='view',pcd=viewMode&&saved?.mode==='pcd'
    desk.querySelector('[data-dim="2"]').disabled=!!pcd
    const hasCloud=pcd&&loaded&&activeKey===choice.value
    for(const el of desk.querySelectorAll('[data-mode]'))el.setAttribute('aria-pressed',String(el.dataset.mode===mode))
    for(const el of desk.querySelectorAll('[data-dim]'))el.setAttribute('aria-pressed',String(+el.dataset.dim===dim))
    text('mapTitle',titles[mode])
    show('mapLive',mode==='live');show('mapOffline',mode==='offline')
    show('mapSaved',viewMode);show('mapSetup',!viewMode)
    text('taskState',viewMode?other?'建图任务':'':own()?labels[job.phase]||'':'')
    text('mapCaption',viewMode?saved?.name||'':name.value.trim()||titles[mode])
    text('mapBadge',dim===2?'二维栅格':'三维点云')
    const wait=pending?'加载地图…':running?'等待有效点云':viewMode?'暂无地图':mode==='live'?'等待实时建图':'等待离线建图'
    text('mapEmpty',grid||hasCloud?'':wait)
    text('mapSize',grid?(grid.width*grid.resolution).toFixed(2)+' × '+(grid.height*grid.resolution).toFixed(2)+' m　·　'+grid.resolution*100+' cm / 格':'')
    show('mapCut',dim===3&&!!(grid||hasCloud))
    show('trackKey',!!grid?.track?.length)
    for(const option of source.options)option.disabled=!!sensor.sources&&!sensor.sources.includes(option.value)
    if(link)source.value=link
    if(!link&&source.selectedOptions[0]?.disabled)source.value=[...source.options].find(o=>!o.disabled)?.value||''
    source.disabled=busy||!!link
    text('mapConnect',link?'断开':'连接')
    byId('mapConnect').disabled=busy||running||!!sensor.record?.recording||(!link&&!source.value)
    text('mapLink',!link?'未连接':link==='rtc'?'WebRTC 不提供雷达点云':cloud&&!cloud.selected?'未订阅雷达点云':cloud?.fresh?'点云 '+Number(cloud.hz).toFixed(1)+' Hz':'等待雷达点云')
    text('bagInfo',dataset?dataset.seconds.toFixed(2)+' s · '+fmt(dataset.count)+' 条消息':'暂无可选录包')
    res.disabled=bag.disabled=busy||locked()
    name.disabled=busy||other
    show('mapStart',!viewMode&&!locked())
    byId('mapStart').disabled=busy||(mode==='offline'?!dataset:!link||link==='rtc'||!cloud?.fresh)
    show('mapEnd',running);text('mapEnd',mode==='live'?'结束建图':'停止处理')
    byId('mapEnd').disabled=busy||job.phase==='stopping'
    show('mapSave',ready);byId('mapSave').disabled=busy||!name.value.trim()
    show('mapDiscard',ready);show('mapResume',other)
    show('mapPlan',viewMode&&!!grid);show('mapExport',viewMode&&!!(grid||hasCloud))
    text('mapExport',pcd?'下载 PCD':'导出地图')
    const large=grid&&grid.width*grid.height>100000
    byId('mapPlan').disabled=busy||!!large
    byId('mapExport').href='./maps/export?id='+encodeURIComponent(choice.value)
    const stats=[]
    if(pcd){
      stats.push(row('data','来源','Orin · FAST-LIO'))
      if(hasCloud)stats.push(row('scan','点云数量',fmt(saved.points)))
    }
    if(viewMode&&data?.source)stats.push(row('data','来源',data.mode==='offline'?data.source:({wifi:'无线 DDS',wired:'有线 DDS'})[data.source]))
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
    text('mapMessage',error||data?.message||(mode==='live'&&sensor.error)||
      (large&&viewMode?'此图超过路径规划的 10 万格上限，可查看或导出。':gap))
  }

  async function preview(){
    const id=current(),pcd=mode==='view'&&catalog.find(m=>m.id===id&&m.mode==='pcd')
    if(pcd&&dim!==3){dim=3;view.dimension(3)}
    const key=id+':'+(mode==='view'?0:job.frames)+':'+dim
    if(activeKey!==id){
      activeKey=id;loaded='';grid=null;pending=''
      view.setGrid(null)
    }
    if(!id||pending||key===loaded){render();return}
    pending=key;render()
    const query='?id='+encodeURIComponent(id)
    try{
      const [data,xyz]=await Promise.all([pcd?null:request('./maps/grid'+query),dim===3?request('./maps/cloud'+query):null])
      if(pending!==key||current()!==id)return
      if(pcd)pcd.points=xyz.length/3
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
  function leavePlan(){
    planner?.dispose()
    planner=null
    desk.classList.remove('planning')
    show('mapPlanner',false);show('backMap',false)
  }
  function options(select,items,value,caption){
    select.replaceChildren(...items.map(x=>new Option(caption(x),value(x))))
  }
  async function refreshList(id,token){
    const [maps,records]=await Promise.all([request('./maps/list'),request('./library')])
    if(token!==sequence)return
    const previous=bag.value
    catalog=maps;bags=records
    options(choice,maps,m=>m.id,m=>m.name)
    if(maps.some(m=>m.id===id))choice.value=id
    options(bag,bags,b=>b.name,b=>date(b.created))
    if(records.some(b=>b.name===previous))bag.value=previous
  }
  async function tick(){
    if(!visible||busy||reading||document.hidden)return
    reading=true
    const token=sequence
    try{
      const [next,link]=await Promise.all([request('./maps/status'),mode==='live'?request('./state'):null])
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
  async function action(op){
    if(busy)return
    busy=true;error='';sequence++;render()
    try{
      if(op==='connect'){
        sensor=await request(sensor.source?'./stop':'./start',sensor.source?{}:{source:source.value})
      }else{
        job=await request('./maps/action',{op,id:job.id,mode,dataset:bag.value,resolution:+res.value,name:name.value.trim()})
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
      planner=next;desk.classList.add('planning');show('mapPlanner',true);show('backMap',true)
    }catch{fail(Error('规划器加载失败'))}
    finally{busy=false;render()}
  }
  byId('backMap').onclick=leavePlan
  choice.onchange=()=>{location.hash='map/'+choice.value}
  bag.onchange=()=>{error='';render()}
  name.oninput=render
  function pause(){
    visible=false;planner?.pause();clearInterval(interval);sequence++
  }
  async function showPage(hash){
    const [,target,dataset]=hash.split('/')
    const token=++sequence
    leavePlan();visible=true;error='';pending='';loaded=''
    mode=['live','offline'].includes(target)?target:'view'
    if(mode!=='view'&&job.phase==='saved'&&name.value===job.name)name.value=''
    if(!name.value)name.value='室内地图 '+date(Date.now())
    clearInterval(interval)
    try{
      await refreshList(target||choice.value,token)
      if(token!==sequence)return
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
