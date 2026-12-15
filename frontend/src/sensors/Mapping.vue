<script setup>
import {computed,inject,shallowReactive,shallowRef,toRefs,onMounted,onBeforeUnmount,ref,watch,defineAsyncComponent,useTemplateRef} from 'vue'
import {useRouter} from 'vue-router'
import {SvgIcon,sensorRequest,mapMode} from '../workspace.js'
import {positions,previewPoints} from './pcd.js'
import {renderer} from '../renderers/mapRenderer.js'
import CumulativeCloud from './CumulativeCloud.vue'

const dialog=useTemplateRef('dropDialog')
const side=useTemplateRef('mapSide')
const canvas=useTemplateRef('mapGrid')
const cloudHost=useTemplateRef('mapCloud')
const registered=shallowRef(null),registeredView=useTemplateRef('registeredView')
const activeViewer=()=>registeredView.value??view
const viewport=useTemplateRef('mapViewport')
const scale=useTemplateRef('mapScale')
const Walk=defineAsyncComponent(()=>import('../pages/Walk.vue'))
const router=useRouter()
const bench=inject('bench')
const props=defineProps({hash:String})
const planning=computed(()=>props.hash.split('/')[1]==='plan')
const real=computed(()=>bench.env==='real')
const cut=ref(false),scaleLabel=ref(''),loading=ref(false),auto=ref(true)
const go=path=>router.push({query:router.currentRoute.value.query,hash:'#'+path})
const request=(url,payload)=>sensorRequest(url,payload,15000,url.startsWith('./maps/cloud')?positions:undefined)
const fmt=n=>n.toLocaleString('zh-CN')
const date=s=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const ui=shallowReactive({
  mode:'view',dim:2,job:{phase:'idle'},catalog:[],bags:[],grid:null,hasCloud:false,
  name:'',choice:'',bag:'',resolution:.05,pending:null,error:'',busy:false
})
let view,sequence=0,reading=false,activeKey='',loaded='',timer,visible=false
const seconds=ref(30),parent=ref('')
const titles={onboard:'录制与建图',view:'地图信息',offline:'录包建图'}
const labels={running:'建图中',stopping:'结束中',ready:'待保存',saved:'已保存',error:'已中断'}
const viewMode=computed(()=>ui.mode==='view')
const own=computed(()=>ui.mode===ui.job.mode&&ui.job.phase!=='saved'&&(ui.mode!=='onboard'||real.value))
const locked=computed(()=>['running','stopping','ready'].includes(ui.job.phase))
const other=computed(()=>locked.value&&!own.value)
const running=computed(()=>own.value&&['running','stopping'].includes(ui.job.phase))
const saved=computed(()=>ui.catalog.find(m=>m.id===ui.choice))
const candidates=computed(()=>ui.catalog.filter(m=>m.mode!=='pcd'&&m.hasGrid!==false&&m.plannable!==false&&!m.planIssue))
const pcd=computed(()=>viewMode.value&&(saved.value?.mode==='pcd'||saved.value?.hasGrid===false))
const dataset=computed(()=>ui.bags.find(b=>b.name===ui.bag))
const canStart=computed(()=>!ui.busy&&!locked.value&&(ui.mode==='onboard'?real.value&&(!auto.value||!!ui.name.trim()):
  ui.mode==='offline'&&!!dataset.value&&!dataset.value.mappingReason))
const fixed=computed(()=>running.value&&ui.mode==='onboard'&&['capture','sync'].includes(ui.job.stage))
const incoming=computed(()=>running.value&&!ui.job.frames&&ui.job.preview)
const planReason=computed(()=>{
  const map=saved.value,grid=ui.grid
  if(map?.planReason||map?.planIssue)return map.planReason||map.planIssue
  if(pcd.value)return '仅有三维点云，请用同次原始录包生成导航栅格。'
  if(map?.plannable===false)return '这张地图不支持路径规划。'
  if(!grid)return ''
  if(grid.yaw||grid.resolution<.025||grid.resolution>.10||grid.mode&&grid.mode!=='trinary')
    return '路径规划仅支持无旋转、分辨率 2.5 至 10 cm 的三值栅格。'
  if(grid.width*grid.height>100000)return '此图超过路径规划的 10 万格上限。'
  if(!grid.cells?.free)return '栅格中没有已观测的空闲区域。'
  return ''
})
const canPlan=computed(()=>viewMode.value&&!!saved.value&&!!ui.grid&&!planReason.value)
const retryable=computed(()=>own.value&&ui.job.phase==='error'&&ui.job.stage==='sync'&&ui.job.remote)
const captureLabel=computed(()=>{
  const j=ui.job
  if(!own.value)return '有线连接 · 录制时回传配准点云，原件保留在机器人上。'
  if(j.phase==='error')return retryable.value?'重试只同步已有录包，不会重新录制。':''
  if(j.stage==='capture')return j.parts?'已接收 '+j.parts+' 个分片 · '+(j.received/1048576).toFixed(1)+' MiB':'机载录制中，等待首个录包分片。'
  if(j.stage==='sync')return j.part_count?'已校验 '+j.checked+' / '+j.part_count+' 个分片':'正在核对机载录包清单'
  return '录包已校验并保存到数据中心。'
})
const data=computed(()=>viewMode.value?saved.value:own.value?ui.job:null)
const originalBag=computed(()=>data.value?.dataset||(data.value?.mode==='offline'&&data.value.source))
const message=computed(()=>{
  const d=data.value
  const gap=d?.total<d?.original?'雷达时间不连续，选用最长连续段 '+d.total+' 帧。':''
  if(other.value&&!real.value&&ui.job.mode==='onboard'&&!viewMode.value)return '机载建图任务仍在处理中，本机暂时无法启动新任务。'
  return ui.error||d?.message||(viewMode.value?planReason.value:ui.mode==='offline'?dataset.value?.mappingReason:'')||gap
})
const stats=computed(()=>{
  const d=data.value,{grid}=ui,rows=[]
  if(incoming.value)rows.push(['scan','预览点数',fmt(incoming.value.length/16)])
  if(d?.timing?.cloud&&d.timing.imu){
    rows.push(['clock','点云最大间隔',d.timing.cloud.max_ms+' ms'],['clock','IMU 最大间隔',d.timing.imu.max_ms+' ms'],
      ['pulse','点云新增滞后',d.timing.cloud.lag_ms+' ms'])
  }
  if(d?.remote)rows.push(['chip','机载原件',d.remote])
  if(d?.parent)rows.push(['layers','地图版本','第 '+d.revision+' 版'])
  if(d?.record_result)rows.push(['pulse','录包点云 / IMU',fmt(d.record_result.clouds)+' / '+fmt(d.record_result.imu)])
  if(d?.record_result?.dropped)rows.push(['warning','队列丢弃',fmt(d.record_result.dropped)])
  if(pcd.value){
    rows.push(['data','格式',d.format||'PCD'])
    if(ui.hasCloud)rows.push(['scan','点云数量',fmt(d.points)])
  }
  if(viewMode.value&&d?.source)rows.push(['data','来源',d.mode==='onboard'?'机载录制':d.mode==='offline'?'本地录包':({bridge:'本地 DDS 桥',wifi:'无线 DDS',wired:'有线 DDS'})[d.source]])
  if(d?.frames){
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
  if(incoming.value){
    const key='preview/'+ui.job.id
    if(activeKey!==key){
      registered.value=null
      activeKey=key;loaded='';ui.grid=null;ui.hasCloud=false;ui.pending=null
      view.setGrid(null)
      ui.dim=3
      view.dimension(3)
    }
    if(loaded!==incoming.value){
      const xyz=previewPoints(incoming.value)
      if(xyz){
        if(incoming.value.startsWith('pcl:'))registered.value={xyz,cameraInit:true}
        else{registered.value=null;view.renderCloud(xyz)}
        loaded=incoming.value
        ui.hasCloud=true
      }
    }
    return
  }
  const id=current()
  if(planning.value&&!candidates.value.some(item=>item.id===id))return
  if(pcd.value&&ui.dim!==3)return dimension(3)
  if(viewMode.value&&saved.value?.hasCloud===false&&ui.dim!==2)return dimension(2)
  const key=id+':'+(viewMode.value?0:ui.job.frames)+':'+ui.dim
  if(activeKey!==id){
    registered.value=null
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
    if(canPlan.value){
      bench.mapId=id
      bench.mapName=saved.value.name
    }
    // Only the Orin sync store uses pcd-<SHA256>. Imported PCD/PLY files
    // and levelled maps have their own coordinate systems.
    if(xyz&&pcd.value&&saved.value.mode==='pcd'&&/^pcd-[0-9a-f]{64}$/.test(id)){
      registered.value={xyz,cameraInit:true}
    }else if(xyz)view.renderCloud(xyz)
    if(pcd.value){saved.value.points=xyz.length/3;ui.hasCloud=true}
    loaded=key
  }catch(e){
    if(ui.pending===ticket)fail(e)
  }finally{
    if(ui.pending===ticket)ui.pending=null
  }
}
async function tick(){
  if(!visible||ui.busy||reading||document.hidden||planning.value)return
  reading=true
  const token=sequence
  try{
    const next=await request('./maps/status')
    if(token!==sequence||ui.busy||!visible)return
    if(viewMode.value&&loaded&&!ui.pending&&next.phase===ui.job.phase&&next.id===ui.job.id)return
    const completed=own.value&&next.auto&&next.phase==='saved'&&next.id===ui.job.id
    ui.job=next
    if(completed)return go('map/'+next.id)
    if(own.value&&locked.value){
      ui.resolution=next.resolution
      if(ui.mode==='offline')ui.bag=next.source
      if(next.seconds)seconds.value=next.seconds
      if(ui.mode==='onboard')auto.value=!!next.auto
      if(next.name&&running.value)ui.name=next.name
    }
    await preview()
  }catch(e){if(token===sequence)fail(e)}
  finally{reading=false}
}
async function action(op,retry=false){
  if(ui.busy||planning.value||(ui.mode==='onboard'&&!real.value)||op==='start'&&!canStart.value)return
  ui.busy=true;ui.error=''
  const token=++sequence
  try{
    const job=await request('./maps/action',{op,id:ui.job.id,mode:ui.mode,retry,seconds:seconds.value,auto:ui.mode==='onboard'&&auto.value,
      parent:op==='save'?parent.value:'',dataset:ui.bag,resolution:ui.resolution,name:ui.name.trim()})
    if(token!==sequence)return
    ui.job=job
    if(op==='save')go('map/'+job.id)
    else await preview()
  }catch(e){if(token===sequence)fail(e)}
  finally{ui.busy=false}
}
function discard(){
  dialog.value.returnValue=''
  dialog.value.showModal()
}
function pause(){
  visible=false
  ui.pending=null
  clearInterval(timer)
  sequence++
}
async function showPage(hash){
  const [,target,dataset]=hash.split('/')
  const token=++sequence
  if(mapMode(hash)==='onboard'&&!real.value){
    return router.replace({query:router.currentRoute.value.query,hash:'#map/offline'})
  }
  parent.value=''
  visible=true;loaded='';activeKey='';registered.value=null;loading.value=true
  const previous=ui.mode
  Object.assign(ui,{error:'',pending:null,grid:null,hasCloud:false,mode:mapMode(hash)})
  if(previous!==ui.mode)ui.resolution=ui.mode==='onboard'?0.1:0.05
  if(planning.value)ui.dim=2
  view.setGrid(null)
  view.dimension(ui.dim)
  if(!viewMode.value&&ui.job.phase==='saved'&&ui.name===ui.job.name)ui.name=''
  if(!ui.name)ui.name='室内地图 '+date(Date.now())
  clearInterval(timer)
  try{
    const [maps,records]=await Promise.all([request('./maps/list'),planning.value?[]:request('./library')])
    if(token!==sequence)return
    ui.catalog=maps;ui.bags=records
    const id=planning.value?dataset:viewMode.value?target:''
    if(planning.value||id){
      ui.choice=maps.some(m=>m.id===id)?id:''
      if(id&&!ui.choice)ui.error='所选地图已不可用，请重新选择。'
    }else{
      ui.choice=maps.find(m=>m.id===(ui.choice||bench.mapId))?.id||maps[0]?.id||''
    }
    if(planning.value){
      bench.mapId=bench.mapName=''
      if(ui.choice)await preview()
      return
    }
    if(!records.some(r=>r.name===ui.bag))ui.bag=records[0]?.name||''
    if(ui.mode==='offline'&&dataset){
      ui.bag=records.some(r=>r.name===dataset)?dataset:''
      if(!ui.bag)ui.error='所选录包已不可用'
    }
    side.value.scrollTop=0
    await tick()
    if(visible&&token===sequence)await preview()
  }catch(e){if(token===sequence)fail(e)}
  finally{
    if(visible&&token===sequence){
      loading.value=false
      if(!planning.value)timer=setInterval(tick,650)
    }
  }
}

const {mode,dim,job,catalog,bags,grid,hasCloud,name,choice,bag,resolution,error,busy}=toRefs(ui)
const title=computed(()=>titles[ui.mode])
const ready=computed(()=>own.value&&ui.job.phase==='ready')
const status=computed(()=>viewMode.value?other.value?'建图任务':'':!own.value?'':ui.job.stage==='verify'&&running.value?'校验原包':fixed.value?
  ui.job.stage==='capture'?(ui.job.parts?'录制与同步中':'机载录制中'):'校验同步中':labels[ui.job.phase]||'')
const empty=computed(()=>ui.grid||ui.hasCloud?'':ui.pending||loading.value?'加载地图…':viewMode.value?'暂无地图':
  fixed.value?'等待机载配准点云…':running.value?'正在融合点云…':
  ui.mode==='onboard'?'录制时在此查看机载点云':'选择已有录包开始建图')
const dimensions=computed(()=>ui.grid?(ui.grid.width*ui.grid.resolution).toFixed(2)+' × '+
  (ui.grid.height*ui.grid.resolution).toFixed(2)+' m　·　'+ui.grid.resolution*100+' cm / 格':'')
const exportUrl=computed(()=>'./maps/export?id='+encodeURIComponent(ui.choice))
function onDrop(event){
  if(event.target.returnValue==='drop')action('discard')
}
onMounted(()=>{
  view=renderer(scaleLabel,cut,{canvas:canvas.value,cloud:cloudHost.value,viewport:viewport.value,scale:scale.value})
  watch(cut,view.clip)
  watch(()=>props.hash,showPage,{immediate:true})
  watch(real,value=>{if(!value&&ui.mode==='onboard')go('map/offline')})
})
onBeforeUnmount(()=>{
  pause()
  view.dispose()
})
</script>

<template>
<div id="mapDesk" :class="{planning,three:dim===3}">
  <div v-if="planning" class="map-tools">
    <label for="planMapChoice">导航栅格</label>
    <select id="planMapChoice" :value="canPlan?choice:''" :disabled="loading||!candidates.length" @change="go('map/plan/'+$event.target.value)">
      <option value="" disabled>选择地图</option>
      <option v-for="item in candidates" :key="item.id" :value="item.id">{{ item.name }}</option>
    </select>
    <button v-if="choice" id="backMap" @click="go('map/'+choice)">返回地图</button>
  </div>
  <div ref="mapViewport" id="mapViewport">
    <canvas ref="mapGrid" id="mapGrid" :hidden="dim!==2" aria-label="二维栅格地图"></canvas>
    <div id="mapCloud" :hidden="dim!==3">
      <div ref="mapCloud" class="mapScene" :hidden="!!registered"></div>
      <CumulativeCloud v-if="registered" ref="registeredView" :frame="registered" :key="activeKey" external-reset/>
    </div>
    <div class="map-caption"><b id="mapCaption" v-text="viewMode?saved?.name||'':name.trim()||title"></b><span id="mapBadge" v-text="incoming?'机载配准预览':dim===2?'二维栅格':'三维点云'"></span></div>
    <div id="mapEmpty" v-text="empty"></div>
    <div ref="mapScale" id="mapScale" v-text="scaleLabel"></div>
    <button id="mapCut" :hidden="!!registered||dim!==3||!(grid||hasCloud)" :aria-pressed="cut" @click="cut=!cut" title="隐藏 1.6 米以上的点云">隐藏顶面</button>
    <div id="mapZoom" class="stage-zoom">
      <button class="ws-tool" aria-label="放大地图" title="放大地图" @click="activeViewer().zoom(.8)"><SvgIcon name="plus" :size="18"/></button>
      <button class="ws-tool" aria-label="缩小地图" title="缩小地图" @click="activeViewer().zoom(1.25)"><SvgIcon name="minus" :size="18"/></button>
      <button class="ws-tool" aria-label="重置视角" title="重置视角" @click="activeViewer().reset()"><SvgIcon name="reset" :size="18"/></button>
    </div>
  </div>
  <aside ref="mapSide" id="mapSide">
    <div class="ws-heading"><h2 id="mapTitle" v-text="title"></h2><span id="taskState" v-text="status"></span></div>
    <div v-if="real&&mode==='onboard'" id="mapOnboard">
      <label for="mapSeconds">机载录制时长</label>
      <select id="mapSeconds" v-model.number="seconds" :disabled="busy||locked">
        <option value="15">15 秒</option><option value="30">30 秒</option><option value="60">1 分钟</option><option value="120">2 分钟</option>
      </select>
      <ol v-if="own" id="mapSteps" aria-label="录制进度">
        <li v-for="(label,key) in {capture:'机载录制',sync:'同步校验',build:'本机建图'}" :key="key"
            :aria-current="job.stage===key?'step':null">{{ label }}</li>
      </ol>
      <p v-if="captureLabel" class="map-pair" id="onboardInfo" role="status">{{ captureLabel }}</p>
    </div>
    <div id="mapOffline" :hidden="mode!=='offline'">
      <label for="mapBag">本地录包</label><select id="mapBag" v-model="bag" :disabled="busy||locked" @change="error=''">
        <option v-for="item in bags" :key="item.name" :value="item.name">{{ item.title||date(item.created) }}</option>
      </select>
      <div class="map-pair"><span id="bagInfo" v-text="dataset?dataset.seconds.toFixed(2)+' s · '+fmt(dataset.count)+' 条消息':'暂无可选录包'"></span><a :href="bench.links.replay">数据中心</a></div>
    </div>
    <div id="mapSaved" :hidden="!viewMode">
      <label for="mapChoice">已保存的地图</label><select id="mapChoice" :value="choice" @change="go('map/'+$event.target.value)">
        <option v-if="!choice" value="" disabled>选择地图</option>
        <option v-for="item in catalog" :key="item.id" :value="item.id">{{ item.name }}</option>
      </select>
    </div>
    <div id="mapSetup" :hidden="viewMode">
      <label for="mapResolution">栅格分辨率</label>
      <select id="mapResolution" v-model.number="resolution" :disabled="busy||locked"><option value="0.05">5 cm / 格</option><option value="0.1">10 cm / 格</option></select>
      <label for="mapName">地图名称</label><input id="mapName" v-model="name" :disabled="busy||other||running&&job.auto" maxlength="50" autocomplete="off" placeholder="输入地图名称">
      <label v-if="mode==='onboard'&&real" class="map-auto"><input id="mapAuto" v-model="auto" :disabled="busy||locked" type="checkbox">校验通过后自动保存导航栅格与点云</label>
    </div>
    <div id="mapVersion" :hidden="!ready||!catalog.some(x=>x.id!=='walk')">
      <label for="mapParent">保存方式</label>
      <select id="mapParent" v-model="parent"><option value="">新地图</option>
        <option v-for="m in catalog.filter(x=>x.id!=='walk')" :key="m.id" :value="m.id">新版本 · {{ m.name }}</option>
      </select>
    </div>
    <dl id="mapResults" v-if="originalBag&&(viewMode||job.dataset)">
      <dt>原始录包</dt>
      <dd><a :href="'#view/'+originalBag" :title="originalBag">查看录包</a></dd>
      <template v-if="viewMode&&grid">
        <dt>三维点云</dt>
        <dd><button :disabled="saved?.hasCloud===false" @click="dimension(3)">{{ saved?.hasCloud===false?'未保存':'查看点云' }}</button></dd>
        <dt>导航栅格</dt>
        <dd><button @click="dimension(2)">{{ canPlan?'查看栅格':'仅预览' }}</button></dd>
      </template>
    </dl>
    <div id="mapStats" v-if="stats.length" class="reading-list">
      <div v-for="[key,label,value] in stats" :key="label"><svg-icon :name="key"></svg-icon>{{ label }}<b>{{ value }}</b></div>
    </div>
    <a v-if="data?.parent" :href="'#map/'+data.parent">查看上一版</a>
    <div id="mapMessage" v-text="message" role="status"></div>
    <div id="mapActions">
      <button v-if="real&&retryable" id="mapRetry" class="map-primary" :disabled="!canStart" @click="action('start',true)">重试同步</button>
      <button v-if="mode==='offline'||mode==='onboard'&&real" id="mapStart" :hidden="locked" :disabled="!canStart" @click="action('start')" :class="{'map-primary':!retryable}">{{ retryable?'重新录制':mode==='onboard'?'开始录制':'开始建图' }}</button>
      <button id="mapEnd" :hidden="!running||fixed" :disabled="busy||job.phase==='stopping'" @click="action('stop')">停止处理</button>
      <button id="mapSave" :hidden="!ready" :disabled="busy||!name.trim()" @click="action('save')" class="map-primary">保存地图</button>
      <button id="mapDiscard" :hidden="!ready" @click="discard">放弃预览</button>
      <button v-if="other&&(real||job.mode==='offline')" id="mapResume" @click="go('map/'+job.mode)">返回建图任务</button>
      <button id="mapPlan" :hidden="!viewMode||!grid" :disabled="busy||!canPlan" @click="go('map/plan/'+choice)" class="map-primary">导航规划</button>
      <a v-if="pcd" :href="bench.links.offline">已有录包建图</a>
      <a id="mapExport" :hidden="!viewMode||!(grid||hasCloud)" :href="exportUrl" v-text="pcd?'下载 '+(saved?.format||'PCD'):'导出地图'" download></a>
    </div>
  </aside>
  <div id="mapBottom">
    <div id="mapLegend"><span>障碍物</span><span>空闲</span><span>未知</span><span id="trackKey" :hidden="!grid?.track?.length">雷达轨迹</span></div>
    <span id="mapSize" v-text="dimensions"></span>
    <div class="ws-switch" id="dimensions" role="group" aria-label="地图维度">
      <button data-dim="2" :aria-pressed="dim===2" @click="dimension(2)" :disabled="pcd||!!incoming">2D</button>
      <button data-dim="3" :disabled="viewMode&&saved?.hasCloud===false" :aria-pressed="dim===3" @click="dimension(3)">3D</button>
    </div>
  </div>
  <Walk v-if="planning&&canPlan" id="mapPlanner" :key="choice" :map="grid"/>
  <section v-else-if="planning" class="mapChooser" aria-label="选择导航栅格">
    <p v-if="loading" role="status">正在读取导航栅格…</p>
    <template v-else>
      <p v-if="message" role="status">{{ message }}</p>
      <h2>{{ candidates.length?'选择用于规划的地图':'暂无可用的导航栅格' }}</h2>
      <button v-for="item in candidates" :key="item.id" @click="go('map/plan/'+item.id)">
        <SvgIcon name="map" :size="19"/><b>{{ item.name }}</b>
        <small v-if="item.resolution">{{ item.resolution*100 }} cm / 格</small><SvgIcon name="next"/>
      </button>
      <div><a :href="bench.links.offline">从录包建图</a><a :href="bench.links.replay">到数据中心导入地图</a></div>
    </template>
  </section>
  <dialog ref="dropDialog" id="dropDialog" @close="onDrop" class="ws-modal"><h2>放弃未保存的地图？</h2><form method="dialog"><button value="cancel">取消</button><button value="drop">放弃预览</button></form></dialog>
</div>
</template>
