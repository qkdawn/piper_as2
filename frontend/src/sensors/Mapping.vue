<script setup>
import {computed,shallowReactive,toRefs,onMounted,onBeforeUnmount,ref,watch,defineAsyncComponent,useTemplateRef} from 'vue'
import {useRouter} from 'vue-router'
import {SvgIcon,sensorRequest} from '../workspace.js'
import {positions} from './pcd.js'
import {renderer} from '../renderers/mapRenderer.js'

const dialog=useTemplateRef('dropDialog')
const side=useTemplateRef('mapSide')
const canvas=useTemplateRef('mapGrid')
const cloudHost=useTemplateRef('mapCloud')
const viewport=useTemplateRef('mapViewport')
const scale=useTemplateRef('mapScale')
const Walk=defineAsyncComponent(()=>import('../pages/Walk.vue'))
const router=useRouter()
const props=defineProps({hash:String})
const planning=ref(false),cut=ref(false),scaleLabel=ref('')
const go=path=>router.push({query:router.currentRoute.value.query,hash:'#'+path})
const request=(url,payload)=>sensorRequest(url,payload,15000,url.startsWith('./maps/cloud')?positions:undefined)
const fmt=n=>n.toLocaleString('zh-CN')
const date=s=>new Date(s).toLocaleString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const ui=shallowReactive({
  mode:'view',dim:2,job:{phase:'idle'},catalog:[],bags:[],sensor:{},grid:null,hasCloud:false,
  name:'',choice:'',source:'wifi',bag:'',resolution:.05,pending:null,error:'',busy:false
})
let view,sequence=0,reading=false,activeKey='',loaded='',timer,visible=false
const seconds=ref(30),parent=ref('')
const titles={onboard:'机载录制',view:'地图信息',live:'实时建图',offline:'离线建图'}
const labels={running:'建图中',stopping:'结束中',ready:'待保存',saved:'已保存',error:'已中断'}
const viewMode=computed(()=>ui.mode==='view')
const own=computed(()=>ui.mode===ui.job.mode&&ui.job.phase!=='saved')
const locked=computed(()=>['running','stopping','ready'].includes(ui.job.phase))
const other=computed(()=>locked.value&&!own.value)
const running=computed(()=>own.value&&['running','stopping'].includes(ui.job.phase))
const saved=computed(()=>ui.catalog.find(m=>m.id===ui.choice))
const pcd=computed(()=>viewMode.value&&(saved.value?.mode==='pcd'||saved.value?.hasGrid===false))
const dataset=computed(()=>ui.bags.find(b=>b.name===ui.bag))
const cloud=computed(()=>ui.sensor.rows?.find(r=>r.topic==='rt/utlidar/cloud_livox_mid360'))
const sources=computed(()=>['bridge','wifi','wired'].filter(x=>!ui.sensor.sources||ui.sensor.sources.includes(x)))
const canStart=computed(()=>!ui.busy&&(ui.mode==='offline'?!!dataset.value:
  ui.mode==='onboard'||((ui.sensor.source||ui.source)&&ui.sensor.source!=='rtc'&&!ui.sensor.body_only)))
const fixed=computed(()=>running.value&&ui.mode==='onboard'&&['capture','sync'].includes(ui.job.stage))
const previewOnly=computed(()=>ui.grid&&(ui.grid.yaw||ui.grid.resolution<.025||ui.grid.resolution>.10||ui.grid.mode&&ui.grid.mode!=='trinary'))
const recordHint=computed(()=>!own.value&&ui.sensor.source?'复用当前连接，保留已有录制和订阅':
  running.value?(ui.job.owns_recording?'电脑录制中 · 随建图结束':'沿用手动录制 · 结束后继续'):
  ready.value?'录包已关联到本次任务':'开始时自动连接，在电脑录制点云和雷达 IMU')
const link=computed(()=>!ui.sensor.source?'未连接':ui.sensor.source==='rtc'?'WebRTC 不提供雷达点云':
  ui.sensor.body_only?'仅连接机身':cloud.value&&!cloud.value.selected?'未订阅雷达点云':cloud.value?.fresh?'点云 '+Number(cloud.value.hz).toFixed(1)+' Hz':'等待雷达点云')
const large=computed(()=>ui.grid&&ui.grid.width*ui.grid.height>100000)
const data=computed(()=>viewMode.value?saved.value:own.value?ui.job:null)
const message=computed(()=>{
  const d=data.value
  const gap=d?.total<d?.original?'雷达时间不连续，选用最长连续段 '+d.total+' 帧。':''
  return ui.error||d?.message||(ui.mode==='live'&&ui.sensor.error)||
    (previewOnly.value&&viewMode.value?'路径规划仅支持无旋转、分辨率 2.5 至 10 cm 的三值栅格。当前地图可预览和导出。':large.value&&viewMode.value?'此图超过路径规划的 10 万格上限，可查看或导出。':gap)
})
const stats=computed(()=>{
  const d=data.value,{grid}=ui,rows=[]
  if(d?.timing){
    rows.push(['clock','点云最大间隔',d.timing.cloud.max_ms+' ms'],['clock','IMU 最大间隔',d.timing.imu.max_ms+' ms'],
      ['pulse','点云新增滞后',d.timing.cloud.lag_ms+' ms'])
  }
  if(d?.remote)rows.push(['chip','机载原件',d.remote])
  if(d?.parent)rows.push(['layers','地图版本','第 '+d.revision+' 版'])
  if(d?.dataset)rows.push(['data','关联录包',d.dataset])
  if(d?.record_result)rows.push(['pulse','录包点云 / IMU',fmt(d.record_result.clouds)+' / '+fmt(d.record_result.imu)])
  if(d?.record_result?.dropped)rows.push(['warning','队列丢弃',fmt(d.record_result.dropped)])
  if(pcd.value){
    rows.push(['data','格式',d.format||'PCD'])
    if(ui.hasCloud)rows.push(['scan','点云数量',fmt(d.points)])
  }
  if(viewMode.value&&d?.source)rows.push(['data','来源',d.mode==='onboard'?'机载录制':d.mode==='offline'?d.source:({bridge:'Zenoh Bridge',wifi:'无线 DDS',wired:'有线 DDS'})[d.source]])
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
  if(viewMode.value&&saved.value?.hasCloud===false&&ui.dim!==2)return dimension(2)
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
function leavePlan(){planning.value=false}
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
    const [next,link]=await Promise.all([request('./maps/status'),['live','onboard'].includes(ui.mode)?request('./state'):null])
    if(token!==sequence||ui.busy||!visible)return
    if(viewMode.value&&loaded&&!ui.pending&&next.phase===ui.job.phase&&next.id===ui.job.id)return
    ui.job=next
    if(link)setSensor(link)
    if(own.value&&locked.value){
      ui.resolution=next.resolution
      if(ui.mode==='offline')ui.bag=next.source
      if(next.seconds)seconds.value=next.seconds
    }
    await preview()
  }catch(e){if(token===sequence)fail(e)}
  finally{reading=false}
}
async function action(op,retry=false){
  if(ui.busy)return
  ui.busy=true;ui.error=''
  const token=++sequence
  try{
    if(op==='connect'){
      const state=await request(ui.sensor.source?'./stop':'./start',ui.sensor.source?{}:{source:ui.source,body_only:false})
      if(token===sequence)setSensor(state)
    }else{
      const job=await request('./maps/action',{op,id:ui.job.id,mode:ui.mode,retry,seconds:seconds.value,
        parent:op==='save'?parent.value:'',source:ui.source,dataset:ui.bag,resolution:ui.resolution,name:ui.name.trim()})
      if(token!==sequence)return
      ui.job=job
      if(op==='save')go('map/'+job.id)
      else await preview()
    }
  }catch(e){if(token===sequence)fail(e)}
  finally{ui.busy=false}
}
function switchMode(mode){
  leavePlan()
  if(mode!==ui.mode)go(mode==='view'?'map':'map/'+mode)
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
  parent.value=''
  leavePlan();visible=true;loaded='';activeKey=''
  Object.assign(ui,{error:'',pending:null,grid:null,hasCloud:false,mode:['live','offline','onboard'].includes(target)?target:'view'})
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
    side.value.scrollTop=0
    await tick()
    if(visible&&token===sequence)await preview()
  }catch(e){if(token===sequence)fail(e)}
  finally{
    if(visible&&token===sequence)timer=setInterval(tick,650)
  }
}

const {mode,dim,job,catalog,bags,sensor,grid,hasCloud,name,choice,source,bag,resolution,error,busy}=toRefs(ui)
const title=computed(()=>titles[ui.mode])
const ready=computed(()=>own.value&&ui.job.phase==='ready')
const status=computed(()=>viewMode.value?other.value?'建图任务':'':own.value?labels[ui.job.phase]||'':'')
const empty=computed(()=>ui.grid||ui.hasCloud?'':ui.pending?'加载地图…':running.value?'等待有效点云':
  viewMode.value?'暂无地图':ui.mode==='live'?'等待实时建图':'等待离线建图')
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
})
onBeforeUnmount(()=>{
  pause()
  view.dispose()
})
</script>

<template>
<div id="mapDesk" :class="{planning,three:dim===3}">
  <div class="map-tools">
    <div class="ws-switch" role="group" aria-label="地图功能">
      <button data-mode="live" :aria-pressed="mode==='live'" @click="switchMode('live')"><svg-icon name="scan"></svg-icon>实时建图</button>
      <button data-mode="onboard" :aria-pressed="mode==='onboard'" @click="switchMode('onboard')"><SvgIcon name="chip"/>机载录制</button>
      <button data-mode="offline" :aria-pressed="mode==='offline'" @click="switchMode('offline')"><svg-icon name="layers"></svg-icon>离线建图</button>
      <button data-mode="view" :aria-pressed="mode==='view'" @click="switchMode('view')"><svg-icon name="map"></svg-icon>地图查看</button>
    </div>
    <div class="ws-switch" id="dimensions" role="group" aria-label="地图维度">
      <button data-dim="2" :aria-pressed="dim===2" @click="dimension(2)" :disabled="pcd">2D</button>
      <button data-dim="3" :disabled="viewMode&&saved?.hasCloud===false" :aria-pressed="dim===3" @click="dimension(3)">3D</button>
    </div>
    <button id="backMap" @click="leavePlan" :hidden="!planning">返回地图</button>
  </div>
  <div ref="mapViewport" id="mapViewport">
    <canvas ref="mapGrid" id="mapGrid" :hidden="dim!==2" aria-label="二维栅格地图"></canvas>
    <div ref="mapCloud" id="mapCloud" :hidden="dim!==3"></div>
    <div class="map-caption"><b id="mapCaption" v-text="viewMode?saved?.name||'':name.trim()||title"></b><span id="mapBadge" v-text="dim===2?'二维栅格':'三维点云'"></span></div>
    <div id="mapEmpty" v-text="empty"></div>
    <div ref="mapScale" id="mapScale" v-text="scaleLabel"></div>
    <button id="mapCut" :hidden="dim!==3||!(grid||hasCloud)" :aria-pressed="cut" @click="cut=!cut" title="隐藏 1.6 米以上的点云">隐藏顶面</button>
    <div id="mapZoom" class="stage-zoom">
      <button class="ws-tool" aria-label="放大地图" title="放大地图" @click="view.zoom(.8)"><SvgIcon name="plus" :size="18"/></button>
      <button class="ws-tool" aria-label="缩小地图" title="缩小地图" @click="view.zoom(1.25)"><SvgIcon name="minus" :size="18"/></button>
      <button class="ws-tool" aria-label="重置视角" title="重置视角" @click="view.reset()"><SvgIcon name="reset" :size="18"/></button>
    </div>
  </div>
  <aside ref="mapSide" id="mapSide">
    <div class="ws-heading"><h2 id="mapTitle" v-text="title"></h2><span id="taskState" v-text="status"></span></div>
    <div id="mapLive" :hidden="mode!=='live'">
      <div class="map-pair" id="mapRecordHint">{{ recordHint }}</div>
      <label for="mapSource">采集来源</label>
      <div class="map-input"><select id="mapSource" v-model="source" :disabled="busy||!!sensor.source"><option value="bridge" :disabled="!sources.includes('bridge')">Zenoh Bridge</option><option value="wifi" :disabled="!sources.includes('wifi')">CycloneDDS 无线</option><option value="wired" :disabled="!sources.includes('wired')">CycloneDDS 有线</option></select><button id="mapConnect" :disabled="busy||running||!!sensor.record?.recording||(!sensor.source&&!source)" @click="action('connect')" v-text="sensor.source?'断开':'连接'"></button></div>
      <div class="map-pair"><span id="mapLink" v-text="link"></span><a href="./">感知采集</a></div>
    </div>
    <div id="mapOnboard" :hidden="mode!=='onboard'">
      <label for="mapSeconds">定时录制</label>
      <select id="mapSeconds" v-model.number="seconds" :disabled="busy||locked">
        <option value="15">15 秒</option><option value="30">30 秒</option><option value="60">1 分钟</option><option value="120">2 分钟</option>
      </select>
      <p class="map-pair" id="onboardInfo">{{ fixed?(job.stage==='capture'?'正在请求机载录制 · 到时自动同步':'正在同步并校验 SHA-256'):'通过有线连接定时录制，结束后自动同步到电脑建图。保留机载原件。' }}</p>
    </div>
    <div id="mapOffline" :hidden="mode!=='offline'">
      <label for="mapBag">本地录包</label><select id="mapBag" v-model="bag" :disabled="busy||locked" @change="error=''">
        <option v-for="item in bags" :key="item.name" :value="item.name">{{ item.title||date(item.created) }}</option>
      </select>
      <div class="map-pair"><span id="bagInfo" v-text="dataset?dataset.seconds.toFixed(2)+' s · '+fmt(dataset.count)+' 条消息':'暂无可选录包'"></span><a href="./?replay=latest#library">数据中心</a></div>
    </div>
    <div id="mapSaved" :hidden="!viewMode">
      <label for="mapChoice">已保存的地图</label><select id="mapChoice" :value="choice" @change="go('map/'+$event.target.value)">
        <option v-for="item in catalog" :key="item.id" :value="item.id">{{ item.name }}</option>
      </select>
    </div>
    <div id="mapSetup" :hidden="viewMode">
      <label for="mapResolution">栅格分辨率</label>
      <select id="mapResolution" v-model.number="resolution" :disabled="busy||locked"><option value="0.05">5 cm / 格</option><option value="0.1">10 cm / 格</option></select>
      <label for="mapName">地图名称</label><input id="mapName" v-model="name" :disabled="busy||other" maxlength="50" autocomplete="off" placeholder="输入地图名称">
    </div>
    <div id="mapVersion" :hidden="!ready||!catalog.some(x=>x.id!=='walk')">
      <label for="mapParent">保存方式</label>
      <select id="mapParent" v-model="parent"><option value="">新地图</option>
        <option v-for="m in catalog.filter(x=>x.id!=='walk')" :key="m.id" :value="m.id">新版本 · {{ m.name }}</option>
      </select>
    </div>
    <div id="mapStats" class="reading-list">
      <div v-for="[key,label,value] in stats" :key="label"><svg-icon :name="key"></svg-icon>{{ label }}<b>{{ value }}</b></div>
    </div>
    <a v-if="data?.parent" :href="'#map/'+data.parent">查看上一版</a>
    <div id="mapMessage" v-text="message" role="status"></div>
    <div id="mapActions">
      <button id="mapRetry" :hidden="!(own&&job.phase==='error'&&job.stage==='sync'&&job.remote)" @click="action('start',true)">重试同步</button>
      <button id="mapStart" :hidden="viewMode||locked" :disabled="!canStart" @click="action('start')" class="map-primary">{{ mode==='onboard'?'录制并建图':'开始建图' }}</button>
      <button id="mapEnd" :hidden="!running||fixed" :disabled="busy||job.phase==='stopping'" @click="action('stop')" v-text="mode==='live'?'结束建图':'停止处理'"></button>
      <button id="mapSave" :hidden="!ready" :disabled="busy||!name.trim()" @click="action('save')" class="map-primary">保存地图</button>
      <button id="mapDiscard" :hidden="!ready" @click="discard">放弃预览</button>
      <button id="mapResume" :hidden="!other" @click="go('map/'+job.mode)">返回建图任务</button>
      <button id="mapPlan" :hidden="!viewMode||!grid" :disabled="busy||large||!!previewOnly" @click="planning=true" class="map-primary">离线路径规划</button>
      <a id="mapExport" :hidden="!viewMode||!(grid||hasCloud)" :href="exportUrl" v-text="pcd?'下载 '+(saved?.format||'PCD'):'导出地图'" download></a>
    </div>
  </aside>
  <div id="mapBottom">
    <div id="mapLegend"><span>障碍物</span><span>空闲</span><span>未知</span><span id="trackKey" :hidden="!grid?.track?.length">雷达轨迹</span></div>
    <span id="mapSize" v-text="dimensions"></span>
  </div>
  <Walk v-if="planning&&grid" id="mapPlanner" :map="grid"/>
  <dialog ref="dropDialog" id="dropDialog" @close="onDrop" class="ws-modal"><h2>放弃未保存的地图？</h2><form method="dialog"><button value="cancel">取消</button><button value="drop">放弃预览</button></form></dialog>
</div>
</template>
