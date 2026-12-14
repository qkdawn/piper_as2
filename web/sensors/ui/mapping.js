import {positions} from './pcd.js'
import {SvgIcon,tool,el as byId,text,sensorRequest} from '/workspace.js'
import * as T from './three.module.min.js'
import {stage,dragView,groundGrid,orbit,pointLayer,trajectory} from './scene.js'

const request=(url,payload)=>sensorRequest(url,payload,15000,url.startsWith('./maps/cloud')?positions:undefined)
const fmt=n=>n.toLocaleString('zh-CN')
const date=s=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const show=(key,on)=>{byId(key).hidden=!on}
function renderer(){
  const canvas=byId('mapGrid'),ctx=canvas.getContext('2d')
  const tile=document.createElement('canvas')
  let grid,dim=2,tx=0,ty=0,scene3d,cloud,route,reference
  const controls=orbit(byId('mapCloud'),draw,{home:[-1.08,.8,1],tilt:[.02,1.56],range:[1/12,4],step:.008})
  function draw(){
    const w=canvas.clientWidth,h=canvas.clientHeight
    if(dim===3){
      if(!scene3d)return
      const {camera,dom}=scene3d
      const [x,y,r]=reference||[0,0,5],d=r*controls.radius*Math.max(1,dom.clientHeight/Math.max(1,dom.clientWidth))
      camera.position.set(x,y,0).add(controls.offset(d))
      camera.lookAt(x,y,0)
      return scene3d.draw()
    }
    if(!w||!h)return
    const dpr=Math.min(2,window.devicePixelRatio)
    canvas.width=w*dpr;canvas.height=h*dpr
    ctx.scale(dpr,dpr)
    const cx=w/2+tx,cy=h/2+ty
    const scale=(grid?Math.min((w-64)/grid.width,(h-90)/grid.height):24)/controls.radius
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
  function reset(){tx=ty=0;controls.reset()}
  dragView(canvas,(dx,dy)=>{tx+=dx;ty+=dy;draw()},delta=>controls.zoom(Math.exp(delta)))
  byId('mapZoom').append(tool('plus','放大地图',()=>controls.zoom(.8)),tool('minus','缩小地图',()=>controls.zoom(1.25)),tool('reset','重置视角',reset))
  const resize=new ResizeObserver(draw)
  resize.observe(byId('mapViewport'))
  Vue.onUnmounted(()=>{resize.disconnect();scene3d?.renderer.dispose()})
  const cut=byId('mapCut')
  const ceiling=new T.Plane(new T.Vector3(0,0,-1),1.6)
  cut.onclick=()=>{
    const on=cut.getAttribute('aria-pressed')!=='true'
    cut.setAttribute('aria-pressed',String(on))
    if(scene3d)scene3d.renderer.clippingPlanes=on?[ceiling]:[]
    draw()
  }
  function renderCloud(points){
    if(!scene3d){
      scene3d=stage('mapCloud',{bg:0x101e32})
      const {scene}=scene3d
      groundGrid(scene,60,60,0x42607e,0x243852,-.035)
      cloud=pointLayer(scene,2.25,(c,z)=>c.setHSL(.61-T.MathUtils.clamp(z/2.2,0,1)*.57,.9,.61))
      route=trajectory(scene,0x57e4ff,.08,true)
    }
    cloud(points)
    route(grid?.track)
    const box=new T.Box3().setFromArray(points)
    const center=box.getCenter(new T.Vector3()),size=box.getSize(new T.Vector3())
    reference=[center.x,center.y,Math.max(2,size.x,size.y,size.z)*1.56]
    draw()
  }
  function release(){
    cloud?.(null)
    route?.()
    reference=null
  }
  function setGrid(data){
    grid=data
    if(!data){release();reset();return}
    tile.width=grid.width;tile.height=grid.height
    const c=tile.getContext('2d'),im=c.createImageData(tile.width,tile.height)
    const pixels=new Uint32Array(im.data.buffer)
    for(let y=0;y<tile.height;y++)for(let x=0;x<tile.width;x++){
      const v=data.pixels[(tile.height-1-y)*tile.width+x]
      pixels[y*tile.width+x]=v===0?0xff6b4c31:v===254?0xffffffff:0xffe6d9cd
    }
    c.putImageData(im,0,0);draw()
  }
  return {setGrid,renderCloud,release,dimension(n){
    if(n===2)release()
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
  await Promise.all([
    window.initPlanner||script('./walk/ui.js'),
    typeof WalkPlan==='undefined'&&script('./walk/planner.js')
  ])
  const style=document.createElement('link')
  style.rel='stylesheet';style.href='./walk/style.css'
  const panel=document.createElement('main')
  panel.id='routePlanner'
  root.replaceChildren(style,panel)
  return window.initPlanner(grid,root)
}

const {createApp,computed,shallowReactive,toRefs,onMounted,onUnmounted,onScopeDispose}=Vue
export function mount(host,scope){
  if(!scope.active)return
  const app=createApp({
    components:{SvgIcon},
    setup,render:AS2Views.mapping
  })
  scope.run(()=>onScopeDispose(()=>app.unmount()))
  return app.mount(host)
}

function setup(_, {expose}){
  const ui=shallowReactive({
    mode:'view',dim:2,job:{phase:'idle'},catalog:[],bags:[],sensor:{},grid:null,hasCloud:false,
    name:'',choice:'',source:'wifi',bag:'',resolution:.05,pending:null,error:'',busy:false
  })
  let view,planner,sequence=0,reading=false,activeKey='',loaded='',timer,visible=false
  const titles={view:'地图信息',live:'实时建图',offline:'离线建图'}
  const labels={running:'建图中',stopping:'结束中',ready:'待保存',saved:'已保存',error:'已中断'}
  const viewMode=computed(()=>ui.mode==='view')
  const own=computed(()=>ui.mode===ui.job.mode&&ui.job.phase!=='saved')
  const locked=computed(()=>['running','stopping','ready'].includes(ui.job.phase))
  const other=computed(()=>locked.value&&!own.value)
  const running=computed(()=>own.value&&['running','stopping'].includes(ui.job.phase))
  const saved=computed(()=>ui.catalog.find(m=>m.id===ui.choice))
  const pcd=computed(()=>viewMode.value&&saved.value?.mode==='pcd')
  const dataset=computed(()=>ui.bags.find(b=>b.name===ui.bag))
  const cloud=computed(()=>ui.sensor.rows?.find(r=>r.topic==='rt/utlidar/cloud_livox_mid360'))
  const sources=computed(()=>['wifi','wired'].filter(x=>!ui.sensor.sources||ui.sensor.sources.includes(x)))
  const canStart=computed(()=>!ui.busy&&(ui.mode==='offline'?!!dataset.value:
    !!ui.sensor.source&&ui.sensor.source!=='rtc'&&!!cloud.value?.fresh))
  const link=computed(()=>!ui.sensor.source?'未连接':ui.sensor.source==='rtc'?'WebRTC 不提供雷达点云':
    cloud.value&&!cloud.value.selected?'未订阅雷达点云':cloud.value?.fresh?'点云 '+Number(cloud.value.hz).toFixed(1)+' Hz':'等待雷达点云')
  const large=computed(()=>ui.grid&&ui.grid.width*ui.grid.height>100000)
  const data=computed(()=>viewMode.value?saved.value:own.value?ui.job:null)
  const message=computed(()=>{
    const d=data.value
    const gap=d?.total<d?.original?'雷达时间不连续，选用最长连续段 '+d.total+' 帧。':''
    return ui.error||d?.message||(ui.mode==='live'&&ui.sensor.error)||
      (large.value&&viewMode.value?'此图超过路径规划的 10 万格上限，可查看或导出。':gap)
  })
  const stats=computed(()=>{
    const d=data.value,{grid}=ui,rows=[]
    if(pcd.value){
      rows.push(['data','来源','Orin · FAST-LIO'])
      if(ui.hasCloud)rows.push(['scan','点云数量',fmt(d.points)])
    }
    if(viewMode.value&&d?.source)rows.push(['data','来源',d.mode==='offline'?d.source:({wifi:'无线 DDS',wired:'有线 DDS'})[d.source]])
    if(!viewMode.value||d?.frames){
      rows.push(['layers','融合帧数',fmt(d?.frames||0)+(d?.original?' / '+d.original:'')])
      rows.push(['scan','点云数量',fmt(d?.points||0)])
    }
    if(grid){
      rows.push(['grid','已观测面积',((grid.cells.free+grid.cells.occupied)*grid.resolution**2).toFixed(2)+' m²'])
      rows.push(['map','栅格尺寸',grid.width+' × '+grid.height])
      if(d?.rmse!=null)rows.push(['pulse','末帧配准误差',(d.rmse*100).toFixed(1)+' cm'])
    }
    if(d?.created)rows.push(['clock','保存时间',date(d.created)])
    return rows
  })
  const current=()=>viewMode.value?ui.choice:own.value&&ui.job.frames?ui.job.id:''
  const fail=e=>{ui.error=e.message||'服务未响应'}
  function dimension(dim){
    ui.dim=dim;ui.pending=null;loaded='';ui.error=''
    view.dimension(dim)
    preview()
  }
  async function preview(){
    if(!visible)return
    const id=current()
    if(pcd.value&&ui.dim!==3)return dimension(3)
    const key=id+':'+(viewMode.value?0:ui.job.frames)+':'+ui.dim
    if(activeKey!==id){
      activeKey=id;loaded='';ui.grid=null;ui.hasCloud=false;ui.pending=null
      view.setGrid(null)
    }
    if(!id||ui.pending||key===loaded)return
    const ticket=ui.pending=Symbol(key)
    const query='?id='+encodeURIComponent(id)
    try{
      const [grid,xyz]=await Promise.all([pcd.value?null:request('./maps/grid'+query),ui.dim===3?request('./maps/cloud'+query):null])
      if(ui.pending!==ticket||current()!==id)return
      ui.grid=grid
      view.setGrid(grid)
      if(xyz)view.renderCloud(xyz)
      if(pcd.value){saved.value.points=xyz.length/3;ui.hasCloud=true}
      loaded=key
    }catch(e){
      if(ui.pending===ticket)fail(e)
    }finally{
      if(ui.pending===ticket)ui.pending=null
    }
  }
  function leavePlan(){
    planner?.dispose()
    planner=null
    byId('mapDesk').classList.remove('planning')
    show('mapPlanner',false);show('backMap',false)
  }
  function setSensor(state){
    ui.sensor=state
    if(state.source)ui.source=state.source
    else if(!sources.value.includes(ui.source))ui.source=sources.value[0]||''
  }
  async function tick(){
    if(!visible||ui.busy||reading||document.hidden)return
    reading=true
    const token=sequence
    try{
      const [next,link]=await Promise.all([request('./maps/status'),ui.mode==='live'?request('./state'):null])
      if(token!==sequence||ui.busy||!visible)return
      if(viewMode.value&&loaded&&!ui.pending&&next.phase===ui.job.phase&&next.id===ui.job.id)return
      ui.job=next
      if(link)setSensor(link)
      if(own.value&&locked.value){
        ui.resolution=next.resolution
        if(ui.mode==='offline')ui.bag=next.source
      }
      await preview()
    }catch(e){if(token===sequence)fail(e)}
    finally{reading=false}
  }
  async function action(op){
    if(ui.busy)return
    ui.busy=true;ui.error=''
    const token=++sequence
    try{
      if(op==='connect'){
        const state=await request(ui.sensor.source?'./stop':'./start',ui.sensor.source?{}:{source:ui.source})
        if(token===sequence)setSensor(state)
      }else{
        const job=await request('./maps/action',{op,id:ui.job.id,mode:ui.mode,dataset:ui.bag,resolution:ui.resolution,name:ui.name.trim()})
        if(token!==sequence)return
        ui.job=job
        if(op==='save')location.hash='map/'+job.id
        else await preview()
      }
    }catch(e){if(token===sequence)fail(e)}
    finally{ui.busy=false}
  }
  function switchMode(mode){
    leavePlan()
    if(mode!==ui.mode)location.hash=mode==='view'?'map':'map/'+mode
  }
  function discard(){
    byId('dropDialog').returnValue=''
    byId('dropDialog').showModal()
  }
  async function planRoute(){
    if(!ui.grid||ui.busy)return
    ui.busy=true
    try{
      const grid=ui.grid
      const next=await plan(grid)
      if(ui.grid!==grid||!visible||!viewMode.value){next.dispose();return}
      planner=next;byId('mapDesk').classList.add('planning');show('mapPlanner',true);show('backMap',true)
    }catch{fail(Error('规划器加载失败'))}
    finally{ui.busy=false}
  }
  function pause(){
    visible=false;ui.pending=null;view.release()
    planner?.pause();clearInterval(timer);sequence++
  }
  async function showPage(hash){
    const [,target,dataset]=hash.split('/')
    const token=++sequence
    leavePlan();visible=true;loaded='';activeKey=''
    Object.assign(ui,{error:'',pending:null,grid:null,hasCloud:false,mode:['live','offline'].includes(target)?target:'view'})
    if(!viewMode.value&&ui.job.phase==='saved'&&ui.name===ui.job.name)ui.name=''
    if(!ui.name)ui.name='室内地图 '+date(Date.now())
    clearInterval(timer)
    try{
      const [maps,records]=await Promise.all([request('./maps/list'),request('./library')])
      if(token!==sequence)return
      ui.catalog=maps;ui.bags=records
      const id=target||ui.choice
      ui.choice=maps.some(m=>m.id===id)?id:maps[0]?.id||''
      if(!records.some(r=>r.name===ui.bag))ui.bag=records[0]?.name||''
      if(ui.mode==='offline'&&dataset&&!locked.value){
        ui.bag=records.some(r=>r.name===dataset)?dataset:''
        if(!ui.bag)ui.error='所选录包已不可用'
      }
      byId('mapSide').scrollTop=0
      await tick()
      if(visible&&token===sequence)await preview()
    }catch(e){if(token===sequence)fail(e)}
    finally{
      if(visible&&token===sequence)timer=setInterval(tick,650)
    }
  }
  expose({show:showPage,pause})
  onMounted(()=>{view=renderer()})
  onUnmounted(()=>{pause();planner?.dispose()})
  return {
    ...toRefs(ui),viewMode,saved,pcd,stats,fmt,date,other,locked,running,sources,canStart,link,large,dataset,message,
    dimension,action,discard,planRoute,switchMode,leavePlan,
    title:computed(()=>titles[ui.mode]),ready:computed(()=>own.value&&ui.job.phase==='ready'),
    status:computed(()=>viewMode.value?other.value?'建图任务':'':own.value?labels[ui.job.phase]||'':''),
    empty:computed(()=>ui.grid||ui.hasCloud?'':ui.pending?'加载地图…':running.value?'等待有效点云':
      viewMode.value?'暂无地图':ui.mode==='live'?'等待实时建图':'等待离线建图'),
    dimensions:computed(()=>ui.grid?(ui.grid.width*ui.grid.resolution).toFixed(2)+' × '+
      (ui.grid.height*ui.grid.resolution).toFixed(2)+' m　·　'+ui.grid.resolution*100+' cm / 格':''),
    exportUrl:computed(()=>'./maps/export?id='+encodeURIComponent(ui.choice)),
    selectMap:event=>{location.hash='map/'+event.target.value},
    onDrop:event=>{if(event.target.returnValue==='drop')action('discard')},
    resume:()=>{location.hash='map/'+ui.job.mode}
  }
}
