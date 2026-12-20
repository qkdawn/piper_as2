<script setup>
import {computed,inject,ref,shallowRef,watch} from 'vue'
import PatrolStops from './PatrolStops.vue'
import {maxLoops} from './patrol.js'
import {bindingKey, loadPatrols, savePatrol} from './patrolStore.js'

const props=defineProps({
  teaching:String,
  onboard:Boolean, unavailable:Boolean, binding:Object, points:{type:Array,default:()=>[]}, patrol:Boolean,
  locked:Boolean, executing:Boolean, manual:Boolean, review:Boolean,
  route:Object
})
const emit=defineEmits(['mode','apply','route','edit','change'])
const selectedStation=defineModel('selected',{default:-1})
const loops=defineModel('loops',{default:1})
const bench=inject('bench',null)
const key=computed(()=>bench?bindingKey(props.binding):'')
const store=shallowRef(null), busy=ref(false), notice=ref(''), error=ref(false)
const pointId=ref(''),routeId=ref(''),form=ref(''),name=ref(''),choice=ref(-1)
const matches=item=>key.value&&bindingKey(item.binding)===key.value
const points=computed(()=>store.value?.points.filter(matches)||[])
const byId=computed(()=>new Map(points.value.map(p=>[p.id,p])))
const routes=computed(()=>store.value?.routes.filter(matches)||[])
const existing=computed(()=>routes.value.find(r=>r.id===routeId.value))
const index=computed(()=>{
  const last=props.points.length-1
  if(form.value==='point'&&choice.value>=0)return choice.value
  return choice.value<0?last:Math.min(last,choice.value)
})
const selected=computed(()=>props.points[index.value])
const complete=p=>p&&[p.x,p.y].every(Number.isFinite)&&(p.yaw===null||Number.isFinite(p.yaw))
const same=(a,b)=>complete(a)&&complete(b)&&Math.hypot(a.x-b.x,a.y-b.y)<1e-5&&
  (a.yaw===b.yaw||a.yaw!=null&&b.yaw!=null&&Math.abs(a.yaw-b.yaw)<1e-4)
function reusable(p){
  const saved=byId.value.get(p?.pointId)
  return same(saved,p)?saved:points.value.find(a=>same(a,p))
}
const valid=computed(()=>props.points.length>=2&&props.points.every(complete))
const action=p=>props.onboard?p.action||'arrive':'dwell'
const currentPoint=computed(()=>reusable(selected.value))
const canUpdate=computed(()=>form.value==='route'?existing.value:byId.value.get(pointId.value))
const locked=computed(()=>busy.value||props.locked||props.executing||props.manual)
const routeMatch=computed(()=>{
  const r=existing.value
  return props.patrol&&r&&valid.value&&r.loops===loops.value&&r.stops.length===props.points.length&&
    r.stops.every((stop,i)=>stop.action===action(props.points[i])&&
      (!props.points[i].pointId||props.points[i].pointId===stop.pointId)&&
      same(byId.value.get(stop.pointId),props.points[i]))?r:null
})
watch(routeMatch,r=>emit('route',r))
const names=computed(()=>props.points.map(p=>reusable(p)?.name||''))
function note(text,bad=false){notice.value=text;error.value=bad}
function update(patrol,places,cycles=1,at=0){
  if(locked.value)return
  form.value=''
  choice.value=at
  emit('apply',{patrol,points:places,loops:cycles})
}
function chooseRoute(id){
  if(locked.value)return
  const route=routes.value.find(r=>r.id===id)
  if(!route)return note('路线与地图版本或坐标系不匹配，请切换至原地图。',true)
  const places=route.stops.map(s=>{
    const p=byId.value.get(s.pointId)
    return p?{...p,pointId:p.id,action:s.action}:null
  })
  if(!places.every(complete))return note('路线引用的巡检点不可用，请在数据中复核。',true)
  routeId.value=id
  pointId.value=''
  update(true,places,route.loops)
  note('')
}
function choosePoint(id,append=false){
  if(locked.value)return
  const p=byId.value.get(id)
  if(!p)return note('巡检点与地图版本或坐标系不匹配，请切换至原地图。',true)
  const list=props.patrol?[...props.points]:[]
  let at=props.patrol&&append?list.length:Math.max(0,index.value)
  const vacant=list.findIndex(place=>!complete(place))
  if(append&&vacant>=0)at=vacant
  pointId.value=p.id
  list[at]={...p,pointId:p.id,action:action(list[at]||{})}
  update(props.patrol,list,loops.value,at)
  note('')
}
let revision=0
async function syncCatalog(request,apply){
  const ticket=++revision
  busy.value=true
  try{
    const data=await request()
    if(ticket!==revision)return
    store.value=data
    busy.value=false
    apply(data)
  }catch(e){if(ticket===revision)note(e.message,true)}
  finally{if(ticket===revision)busy.value=false}
}
function refresh(){
  if(!key.value)return
  return syncCatalog(loadPatrols,()=>{
    if(props.route?.id&&routes.value.some(r=>r.id===props.route.id))routeId.value=props.route.id
    note('')
  })
}
const requested=computed(()=>{
  // A data-library link can only fill an idle editor. It never starts a worker or task.
  if(!bench||bench.active!=='map')return ''
  const params=new URLSearchParams(bench.navigationQuery||'')
  return params.has('patrolRoute')?'route:'+params.get('patrolRoute'):
    params.has('patrolPoint')?'point:'+params.get('patrolPoint'):''
})
let opened=''
watch(key,()=>{
  ++revision
  store.value=null;busy.value=false
  form.value=pointId.value=routeId.value=opened=''
  choice.value=-1
  note('')
  refresh()
},{immediate:true})
watch([requested,store,locked],([req,data,block])=>{
  if(!req){opened='';return}
  if(!data||block||req===opened)return
  opened=req
  const [type,id]=req.split(':')
  if(type==='route')chooseRoute(id)
  else choosePoint(id)
},{immediate:true,flush:'post'})
watch(()=>props.patrol,()=>{form.value='';choice.value=-1})
function edit(kind){
  if(locked.value)return
  if(form.value===kind){form.value='';return}
  choice.value=selectedStation.value>=0?selectedStation.value:index.value
  form.value=kind
  note('')
  if(kind==='point'&&currentPoint.value)pointId.value=currentPoint.value.id
  name.value=canUpdate.value?.name||''
}
function save(replace){
  const kind=form.value,title=name.value.trim()
  if(locked.value||!title||!store.value||!key.value)return
  const editing=props.points
  const entry={name:title,binding:props.binding}
  if(replace&&canUpdate.value)entry.id=canUpdate.value.id
  if(kind==='route'){
    if(!valid.value)return note('请先在地图上选择至少两个完整站点。',true)
    entry.loops=loops.value
    entry.stops=props.points.map((p,i)=>{
      const found=reusable(p)
      if(found)return {pointId:found.id,action:action(p)}
      return {point:{name:title.slice(0,38)+' · '+(i+1),x:p.x,y:p.y,yaw:p.yaw},action:action(p)}
    })
  }else{
    if(!complete(selected.value))return note('请先在地图上选择位置。',true)
    const {x,y,yaw}=selected.value
    Object.assign(entry,{x,y,yaw})
  }
  return syncCatalog(()=>savePatrol(kind,entry,store.value.revision),next=>{
    // Bind newly created points by ID, even when two stations have identical poses.
    if(props.points===editing&&!locked.value){
      if(kind==='route')chooseRoute(next.saved.id)
      else choosePoint(next.saved.id)
    }
    form.value=''
    note('已保存「'+next.saved.name+'」')
  })
}
const manage=()=>bench.open(bench.links.replay.replace('#library','#patrol/'+(props.patrol?'routes':'points')))
</script>

<template>
  <aside class="navigationPanel" :class="{activeTask:manual||executing}" aria-label="导航任务">
    <div class="navPanelTitle">
      <strong>{{review?'回放详情':manual?'人工接管':executing?'任务执行':'任务设置'}}</strong>
      <button v-if="key&&!executing&&!manual&&!review" class="navText" @click="manage"
        :title="points.length+' 个巡检点 · '+routes.length+' 条路线'">管理巡检</button>
      <slot name="status"/>
    </div>
    <slot name="caption"/>
    <div v-if="$slots.manual" v-show="manual" class="navManual"><slot name="manual"/></div>
    <div v-if="$slots.review" v-show="review"><slot name="review"/></div>
    <div v-if="unavailable&&!manual&&!executing&&!review" class="navEmpty"><slot name="empty"/></div>
    <div v-show="!manual&&!executing&&!review&&!unavailable" class="navSetup">
      <div class="taskModes" role="group" aria-label="导航任务类型">
        <button id="singleMode" :disabled="locked" :aria-pressed="!patrol" @click="emit('mode',false)">单点导航</button>
        <button id="patrolMode" :disabled="locked" :aria-pressed="patrol" @click="emit('mode',true)">多点巡检</button>
      </div>
      <div v-if="key" class="navSaved">
        <div v-if="patrol" class="navField">
          <label for="savedRoute">巡检路线</label>
          <select id="savedRoute" :disabled="locked||!routes.length" :value="routeId" @change="chooseRoute($event.target.value)">
            <option value="" disabled>{{routes.length?'选择已存路线':'新路线'}}</option>
            <option v-for="r in routes" :key="r.id" :value="r.id">{{r.name}} · {{r.stops.length}} 站</option>
          </select>
        </div>
        <div class="navField">
          <label for="savedPoint">巡检点</label>
          <select id="savedPoint" :value="patrol?'':currentPoint?.id||''" :disabled="locked||!points.length"
                  @change="choosePoint($event.target.value,patrol);if(patrol)$event.target.value=''">
            <option value="" disabled>{{!points.length?'尚无已存点':patrol?'选择并添加到路线':'选择已存点'}}</option>
            <option v-for="p in points" :key="p.id" :value="p.id">{{p.name}}</option>
          </select>
          <button class="navText" :disabled="locked||!complete(selected)" id="namePoint" :aria-expanded="form==='point'" @click="edit('point')">保存点</button>
        </div>
      </div>
      <slot name="editor"/>
      <PatrolStops v-model:selected="selectedStation" :points="props.points" :single="!patrol" :required-single="!onboard" :names="names" :locked="locked"
                   @edit="(i,key,value)=>emit('edit',i,key,value)" @change="emit('change',$event)">
        <template #tools><slot name="tools"/></template>
      </PatrolStops>
      <div v-if="patrol" class="navField navCycles">
        <label for="patrolLoops">巡检圈数</label>
        <input v-if="onboard" id="patrolLoops" type="number" min="1" step="1" :disabled="locked" v-model.number="loops">
        <select v-else id="patrolLoops" :disabled="locked" v-model.number="loops">
          <option v-for="n in maxLoops" :key="n" :value="n">{{n}} 圈</option>
        </select>
        <button v-if="key" id="nameRoute" :disabled="locked||!valid" :aria-expanded="form==='route'" @click="edit('route')">保存路线</button>
      </div>
      <form v-if="form&&key" class="patrolNaming" @submit.prevent="save(false)">
        <label v-if="patrol&&form==='point'" class="navField">保存站点
          <select :disabled="locked" :value="index" @change="choice=Number($event.target.value);pointId=currentPoint?.id||'';name=currentPoint?.name||''">
            <option v-for="(place,i) in props.points" :key="i" :value="i" :disabled="!place">第 {{i+1}} 站</option>
          </select>
        </label>
        <input id="patrolName" :aria-label="form==='point'?'巡检点名称':'路线名称'" v-model="name" maxlength="40"
               :placeholder="form==='point'?'输入巡检点名称':'输入路线名称'" :disabled="locked" autocomplete="off">
        <small v-if="canUpdate&&form==='point'">更新「{{canUpdate.name}}」会同步影响引用它的路线。</small>
        <div>
          <button type="submit" class="navPrimary" :disabled="locked||!name.trim()">{{canUpdate?'另存':'保存'}}</button>
          <button type="button" v-if="canUpdate" :disabled="locked||!name.trim()" @click="save(true)">更新{{form==='point'?'点':'路线'}}</button>
          <button type="button" @click="form=''">取消</button>
        </div>
      </form>
      <div v-if="key&&notice" class="navCatalog">
        <span role="status" :class="{navError:error}">{{notice}}</span>
        <button v-if="error" class="navText" @click="refresh">刷新</button>
      </div>
    </div>
    <div v-if="executing&&!manual" class="navExecution">
      <div class="navSummary">
        <b>{{teaching||routeMatch?.name||route?.name||(patrol?'多点巡检':'单点导航')}}</b>
      </div>
      <slot name="execution" :names="names"/>
    </div>
    <slot name="details"/>
    <div v-if="$slots.actions" v-show="!manual&&!review" class="navExecutionControls"><slot name="actions"/></div>
    <details v-if="$slots.advanced" v-show="!manual" class="navAdvanced">
      <summary>高级设置</summary><slot name="advanced"/>
    </details>
  </aside>
</template>

<style src="../../shared/styles/navigation-panel.css"></style>
