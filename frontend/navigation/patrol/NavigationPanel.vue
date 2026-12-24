<script setup>
import Button from '../../shared/ui/Button.vue'
import Input from '../../shared/ui/Input.vue'
import {MapPin,Route,Ellipsis,Plus,ListChecks,Trash2} from '@lucide/vue'
import {useEventListener} from '@vueuse/core'
import {computed,inject,ref,shallowRef,useId,watch} from 'vue'
import RouteLibrary from './RouteLibrary.vue'
import PointLibrary from './PointLibrary.vue'
import PatrolStops from './PatrolStops.vue'
import {maxLoops} from './patrol.js'
import {bindingKey, loadPatrols, savePoints, savePatrol, patrolAction} from './patrolStore.js'

const props=defineProps({
  contains:Function,teaching:String,
  onboard:Boolean, unavailable:Boolean, binding:Object, points:{type:Array,default:()=>[]}, patrol:Boolean,
  locked:Boolean, executing:Boolean, manual:Boolean, review:Boolean,
  route:Object
})
const emit=defineEmits(['mode','apply','route','edit','change','orient','pick','catalogChange'])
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
const routeMenuId=useId()
const routeMenu=ref()
function selectRoute(id){
  routeMenu.value.hidePopover()
  if(id===routeId.value)return
  if(id)chooseRoute(id)
  else{
    clearRoute()
    if(props.onboard)emit('pick')
  }
}
function focusRoute(event){
  const buttons=[...routeMenu.value.querySelectorAll('button:enabled')]
  if(!buttons.length)return
  const i=buttons.indexOf(document.activeElement)
  const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:
    (i+(event.key==='ArrowUp'?-1:1)+buttons.length)%buttons.length
  buttons[next].focus()
}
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
const canUpdate=computed(()=>form.value==='route'?existing.value:form.value==='point'&&byId.value.get(pointId.value))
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
  leaveBatch()
  picking.value=false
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
    const previous=byId.value
    store.value=data
    busy.value=false
    apply(data)
    if(previous.size)emit('catalogChange',previous,byId.value)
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
  if(kind==='point')pointId.value=currentPoint.value?.id||''
  name.value=canUpdate.value?.name||''
}
function save(replace){
  const kind=form.value,title=name.value.trim()
  if(locked.value||!title||!store.value||!key.value)return
  if(kind==='points'||kind==='subset')return saveSelection(kind,title)
  const editing=props.points
  const entry={name:title,binding:props.binding}
  if(replace&&canUpdate.value)entry.id=canUpdate.value.id
  if(kind==='route'){
    if(!valid.value)return note('请先在地图上选择至少两个完整站点。',true)
    entry.loops=loops.value
    entry.stops=routeStops(props.points,title)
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
    note('')
  })
}
const more=ref(null),dialog=ref(null)
watch(form,kind=>{
  if(kind)dialog.value.showModal()
  else dialog.value.close()
},{flush:'post'})
watch(()=>props.executing||props.manual||props.review||props.unavailable,hidden=>{if(hidden)form.value=''})
function clearRoute(){
  if(locked.value)return
  finishPick()
  routeId.value=form.value=pointId.value=''
  selectedStation.value=-1
  emit('change',[])
  note('')
}
function savePoint(i){
  selectedStation.value=i
  form.value=''
  edit('point')
}
const tab=ref('任务'),library=ref(null),routeLibrary=ref(null)
const picking=ref(false)
function startPick(){
  if(locked.value)return
  leaveBatch()
  picking.value=true
  emit('pick')
}
function finishPick(){
  picking.value=false
}
function setMode(patrol){
  emit('mode',patrol)
  if(props.onboard&&!patrol)startPick()
  else finishPick()
}
watch([key,tab,locked,()=>props.unavailable],finishPick)
const board=ref(null),ids=ref(null),angle=ref(0)
const newRoute=computed(()=>props.onboard&&props.patrol&&!existing.value)
const mapPicking=computed(()=>{
  if(library.value)return library.value.placing
  if(tab.value!=='任务'||locked.value||props.review||props.unavailable||ids.value)return false
  return newRoute.value||picking.value
})
const canSelect=computed(()=>props.onboard&&props.patrol&&tab.value==='任务'&&!props.locked&&
  !props.executing&&!props.manual&&!props.review&&!props.unavailable&&props.points.length>0)
const chosen=computed(()=>props.points.filter((_,i)=>ids.value?.has(i)))
function selectMany(indices){
  if(!canSelect.value||busy.value)return
  finishPick()
  selectedStation.value=-1
  ids.value=new Set(indices)
}
function toggle(i){
  const next=new Set(ids.value??(selectedStation.value<0?[]:[selectedStation.value]))
  if(next.has(i))next.delete(i)
  else next.add(i)
  selectMany(next)
}
function selectAll(all){selectMany(all?props.points.keys():[])}
function leaveBatch(){ids.value=null}
watch([key,canSelect,()=>props.points.length,()=>props.patrol],leaveBatch)
function changeSelected(fn){
  if(locked.value||!ids.value?.size)return
  emit('change',props.points.map((p,i)=>ids.value.has(i)?fn(p,i):p).filter(Boolean))
}
const batch=computed(()=>canSelect.value&&!busy.value?{
  ids:ids.value,toggle,select:selectMany,exit:leaveBatch,
  move:positions=>changeSelected((p,i)=>({...p,...positions.get(i)}))
}:null)
useEventListener(window,'keydown',e=>{
  if(!batch.value||!board.value?.getClientRects().length||document.querySelector('dialog[open],:popover-open')||
     e.target.closest?.('input,textarea,select,[contenteditable]'))return
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'){
    e.preventDefault()
    selectAll(true)
  }else if(e.key==='Escape')leaveBatch()
})
function setHeading(yaw){
  if(yaw!==null&&(!Number.isFinite(yaw)||Math.abs(yaw)>180))return
  changeSelected(p=>({...p,yaw}))
  form.value=''
}
function routeStops(list,title){
  return list.map((p,i)=>{
    const found=reusable(p)
    if(found)return {pointId:found.id,action:action(p)}
    return {point:{name:title.slice(0,38)+' · '+(i+1),x:p.x,y:p.y,yaw:p.yaw},action:action(p)}
  })
}
function saveSelection(kind,title){
  const list=chosen.value,binding=props.binding,rev=store.value.revision
  if(!list.length||!list.every(complete))return
  const request=kind==='points'
    ?()=>savePoints(binding,list.map(({x,y,yaw},i)=>({name:title+' · '+(i+1),x,y,yaw})),rev)
    :()=>savePatrol('route',{binding,name:title,loops:loops.value,stops:routeStops(list,title)},rev)
  return syncCatalog(request,()=>{
    form.value=''
    leaveBatch()
    note('')
  })
}
defineExpose({batch,saving:busy,library,finishPick,picking:mapPicking,
  editingRoute:computed(()=>!!routeLibrary.value?.editing),
  routePreview:computed(()=>routeLibrary.value?.preview),
  browsingRoutes:computed(()=>tab.value==='路线')})
const canBrowse=computed(()=>key.value&&!props.unavailable&&!props.executing&&!props.manual&&!props.review)
watch([key,canBrowse],()=>{tab.value='任务'})
function openTab(value){
  if(tab.value===value)return
  tab.value=value
  if(value==='点位'&&!props.onboard)emit('pick')
}
function usePoint(id){
  choosePoint(id,props.patrol)
  if(!error.value)tab.value='任务'
}
function useRoute(id){
  chooseRoute(id)
  if(!error.value)tab.value='任务'
}
function writeRoute(entry){
  if(locked.value||!store.value)return
  syncCatalog(()=>savePatrol('route',{...entry,binding:props.binding},store.value.revision),next=>{
    note('')
    routeLibrary.value?.saved(next.saved.id)
  })
}
function trashAsset(type,id){
  if(locked.value||!store.value)return
  syncCatalog(async()=>{
    await patrolAction('trash',[{type,id}],store.value.revision)
    return loadPatrols()
  },()=>{
    note('')
    if(type==='point')library.value?.saved()
    else{
      if(routeId.value===id)routeId.value=''
      routeLibrary.value?.saved('')
    }
  })
}
function writePoint(point){
  if(locked.value||!store.value)return
  syncCatalog(()=>savePatrol('point',{...point,binding:props.binding},store.value.revision),()=>{
    note('')
    library.value?.saved()
  })
}
</script>

<template>
  <aside ref="board" class="navigationPanel" :class="{activeTask:manual||executing,browsing:tab!=='任务'&&canBrowse}" aria-label="导航任务">
    <div v-if="canBrowse" class="navTabs" role="group" aria-label="导航工作区">
      <button v-for="item in ['任务','点位','路线']" :key="item" :aria-pressed="tab===item"
        :disabled="busy||(library?.editing||routeLibrary?.editing)&&tab!==item" @click="openTab(item)">{{item}}</button>
    </div>
    <template v-if="tab!=='任务'&&canBrowse">
      <PointLibrary v-if="tab==='点位'" ref="library" :points="points" :routes="routes" :disabled="locked||!store"
        :patrol="patrol" :contains="contains" @clear="note('')" @pick="emit('pick')" @use="usePoint" @save="writePoint" @trash="trashAsset('point',$event)"/>
      <RouteLibrary v-else ref="routeLibrary" :routes="routes" :points="byId" :onboard="onboard"
        :disabled="locked||!store" :current="routeMatch?.id" @use="useRoute" @save="writeRoute" @trash="trashAsset('route',$event)"/>
      <div v-if="error&&notice" class="navCatalog"><span role="alert">{{notice}}</span>
        <Button variant="ghost" size="sm" :disabled="busy" @click="refresh">刷新</Button>
      </div>
    </template>
    <div class="navPanelTitle">
      <strong>{{review?'回放详情':manual?'人工接管':executing?'任务执行':'任务设置'}}</strong>
      <slot name="status"/>
      <template v-if="!executing&&!manual&&!review&&!unavailable">
        <Button size="icon-sm" variant="ghost" class="navMore" aria-label="更多任务操作" aria-haspopup="true" @click="more.togglePopover()"><Ellipsis/></Button>
        <div ref="more" popover="auto" class="navMenu ws-menu" @click="more.hidePopover()">
          <button v-if="key&&patrol&&existing" :disabled="locked||!valid" @click="edit('route')">另存路线</button>
          <slot name="tools"/>
          <button v-if="patrol" id="patrolClear" :disabled="locked||!props.points.length" @click="clearRoute">清空站点</button>
          <slot name="more"/>
        </div>
      </template>
    </div>
    <slot name="caption"/>
    <div v-if="$slots.manual" v-show="manual" class="navManual"><slot name="manual"/></div>
    <div v-if="$slots.review" v-show="review"><slot name="review"/></div>
    <div v-if="unavailable&&!manual&&!executing&&!review" class="navEmpty"><slot name="empty"/></div>
    <div v-show="!manual&&!executing&&!review&&!unavailable" class="navSetup">
      <div class="taskModes" role="group" aria-label="导航任务类型">
        <Button size="sm" variant="ghost" id="singleMode" :disabled="locked" :aria-pressed="!patrol" @click="setMode(false)"><MapPin/>单点导航</Button>
        <Button size="sm" variant="ghost" id="patrolMode" :disabled="locked" :aria-pressed="patrol" @click="setMode(true)"><Route/>多点巡检</Button>
      </div>
      <div v-if="ids" class="batchBar">
        <label><input type="checkbox" aria-label="全选站点" :checked="ids.size===props.points.length"
          :indeterminate="ids.size>0&&ids.size<props.points.length" @change="selectAll($event.target.checked)"/>全选</label>
        <b>{{ids.size}} / {{props.points.length}}</b>
        <Button size="sm" variant="ghost" @click="leaveBatch">完成</Button>
      </div>
      <div v-else-if="patrol" class="routeTitle">
        <button type="button" id="savedRoute" :popovertarget="routeMenuId" :disabled="locked||!routes.length"
                :aria-label="'巡检路线，'+(existing?.name||'新路线')+'，'+props.points.length+' 站'">
          <b :title="existing?.name">{{existing?.name||'新路线'}}</b>
          <span>{{props.points.length}} 站</span>
          <svg v-if="routes.length" viewBox="0 0 20 20"><path d="m5 8 5 5 5-5"/></svg>
        </button>
        <div :id="routeMenuId" ref="routeMenu" class="navMenu routeMenu ws-menu" popover="auto" role="group" aria-label="巡检路线"
             @toggle="$event.newState==='open'&&routeMenu.querySelector('[aria-current=true]')?.focus()"
             @keydown.down.prevent="focusRoute" @keydown.up.prevent="focusRoute"
             @keydown.home.prevent="focusRoute" @keydown.end.prevent="focusRoute">
          <button type="button" class="newRoute" :disabled="locked" :aria-current="!existing" @click="selectRoute('')">
            <svg viewBox="0 0 20 20"><path d="M4 10h12M10 4v12"/></svg>新路线
          </button>
          <button v-for="r in routes" :key="r.id" type="button" :disabled="locked" :aria-current="r.id===routeId" @click="selectRoute(r.id)">
            <svg viewBox="0 0 20 20"><path v-if="r.id===routeId" d="m4 10 4 4 8-8"/></svg>
            <b>{{r.name}}</b><span>{{r.stops.length}} 站</span>
          </button>
        </div>
        <template v-if="onboard&&props.points.length">
          <Button v-if="!newRoute&&!picking" size="icon-sm" variant="ghost" :disabled="locked" title="追加站点" aria-label="追加站点" @click="startPick"><Plus/></Button>
          <Button size="sm" variant="ghost" :disabled="locked" title="多选 · Shift 拖动框选" @click="selectMany([])"><ListChecks/>多选</Button>
        </template>
        <Button size="sm" variant="ghost" v-if="key&&valid&&!routeMatch" class="navText" id="nameRoute" :disabled="locked" @click="edit('route')">保存</Button>
      </div>
      <slot name="editor"/>
      <div v-if="onboard&&!props.points.length" class="patrolEditor startPicking">
        <span v-if="newRoute">点击地图添加站点</span>
        <Button v-else size="sm" variant="ghost" :disabled="locked" @click="picking?finishPick():startPick()">
          <MapPin v-if="picking"/><Plus v-else/>
          {{picking?'在地图上选点 · Esc 退出':patrol?'追加站点':'选择目标'}}
        </Button>
      </div>
      <PatrolStops v-else :batch="batch" v-model:selected="selectedStation" :points="props.points" :single="!patrol" :required-single="!onboard" :coordinates="onboard"
                   :names="names" :locked="locked" :can-save="!!key" @save="savePoint" @orient="emit('orient',$event)"
                   @edit="(i,key,value)=>emit('edit',i,key,value)" @change="form='';emit('change',$event)"/>
      <div v-if="ids" class="batchActions">
        <Button size="sm" variant="outline" :disabled="!ids.size||locked" @click="angle=chosen[0].yaw??0;edit('heading')">统一朝向</Button>
        <Button size="sm" variant="outline" :disabled="!key||!ids.size||locked" @click="edit('points')">存为点位</Button>
        <Button size="sm" variant="outline" :disabled="!key||ids.size<2||locked" @click="edit('subset')">生成路线</Button>
        <Button size="icon-sm" variant="ghost" title="从路线移除" aria-label="从路线移除" :disabled="!ids.size||locked" @click="changeSelected(()=>null)"><Trash2/></Button>
      </div>
      <div v-else-if="patrol" class="navCycles">
        <label for="patrolLoops">巡检圈数</label>
        <div>
          <Button size="icon-sm" variant="ghost" aria-label="减少圈数" :disabled="locked||loops<=1" @click="loops--">−</Button>
          <input v-if="onboard" id="patrolLoops" type="number" min="1" step="1" :disabled="locked" v-model.number="loops">
          <input v-else id="patrolLoops" type="number" min="1" :max="maxLoops" :value="loops" readonly>
          <Button size="icon-sm" variant="ghost" aria-label="增加圈数" :disabled="locked||!onboard&&loops>=maxLoops" @click="loops++">+</Button>
        </div>
      </div>
      <dialog ref="dialog" class="taskDialog" @cancel="form=''" @click.self="form=''">
        <form v-if="form==='heading'" class="patrolNaming" @submit.prevent="setHeading(angle)">
          <strong>统一朝向（°）</strong>
          <input class="angleInput" type="number" required autofocus min="-180" max="180" step="any" v-model.number="angle" aria-label="朝向角度"/>
          <div>
            <Button class="navPrimary" size="sm" type="submit">应用</Button>
            <Button size="sm" type="button" variant="outline" @click="setHeading(null)">自由朝向</Button>
            <Button size="sm" type="button" variant="ghost" @click="form=''">取消</Button>
          </div>
        </form>
        <form v-else-if="form&&key" class="patrolNaming" @submit.prevent="save(false)">
          <strong>{{form==='route'||form==='subset'?'保存路线':'存入点位库'}}</strong>
          <Input autofocus id="patrolName" :aria-label="form==='points'?'点位名前缀':form==='point'?'巡检点名称':'路线名称'" v-model="name" maxlength="40"
                 :placeholder="form==='points'?'点位名前缀':form==='point'?'输入巡检点名称':'输入路线名称'" :disabled="locked" autocomplete="off"/>
          <small v-if="form==='points'">{{name.trim()||'点位'}} · 1 … 共 {{ids?.size}} 个</small>
          <small v-if="canUpdate&&form==='point'">更新「{{canUpdate.name}}」会同步影响引用它的路线。</small>
          <span v-if="error&&notice" role="alert">{{notice}}</span>
          <div>
            <Button size="sm" type="submit" class="navPrimary" :disabled="locked||!name.trim()">{{canUpdate?'另存':'保存'}}</Button>
            <Button size="sm" variant="outline" type="button" v-if="canUpdate" :disabled="locked||!name.trim()" @click="save(true)">更新{{form==='point'?'点':'路线'}}</Button>
            <Button size="sm" variant="ghost" type="button" @click="form=''">取消</Button>
          </div>
        </form>
      </dialog>
      <div v-if="key&&notice&&error" class="navCatalog">
        <span role="status" :class="{navError:error}">{{notice}}</span>
        <Button size="sm" variant="ghost" v-if="error" class="navText" @click="refresh">刷新</Button>
      </div>
    </div>
    <div v-if="executing&&!manual" class="navExecution">
      <slot v-if="$slots.liveExecution" name="liveExecution" :catalog="points" :routes="routes"/>
      <div v-else class="navSummary">
        <b>{{teaching||routeMatch?.name||route?.name||(patrol?'多点巡检':'单点导航')}}</b>
      </div>
      <slot name="execution" :names="names"/>
    </div>
    <slot name="details"/>
    <details v-if="$slots.advanced" v-show="!manual" class="navAdvanced">
      <summary>高级设置</summary><slot name="advanced"/>
    </details>
    <div v-if="$slots.actions" v-show="!manual&&!review" class="navExecutionControls"><slot name="actions"/></div>
  </aside>
</template>

<style src="../../shared/styles/navigation-panel.css"></style>

<style scoped>
.navigationPanel .taskModes{background:var(--field);border:1px solid var(--edge);gap:3px}
.navigationPanel .taskModes button[aria-pressed=true]{color:var(--accent);background:var(--panel)}
.navigationPanel .navCycles>div{background:var(--field);border-radius:9px}
</style>

<style scoped>
.navigationPanel.browsing>:not(.navTabs,.pointLibrary,.routeLibrary,.navCatalog){display:none}
.startPicking{display:grid;place-items:center;color:var(--accent)}
.navTabs{margin-top:16px;background:var(--surface);display:grid;grid-template-columns:repeat(3,1fr);padding:4px;border-radius:10px;gap:4px}
.navTabs button{border:none;background:transparent;color:var(--muted);cursor:pointer;border-radius:7px;min-height:36px;font-size:15px}
.navTabs button:hover{color:var(--ink);background:var(--field)}
.navTabs button[aria-pressed=true]{background:var(--field);color:var(--ink);font-weight:600}
.navTabs button:disabled{cursor:default;opacity:.55}
.angleInput{background:var(--field);color:var(--ink);padding:8px 10px;border-radius:7px;border:1px solid var(--edge);font-size:16px}
.batchBar,.batchBar label,.batchActions{display:flex;align-items:center;gap:8px;font-size:14px}
.batchBar input{accent-color:var(--accent);width:16px;height:16px;margin:0 2px 0 13px}
.batchBar b{margin-right:auto;font-weight:500;color:var(--muted)}
.batchActions{flex-wrap:wrap;gap:5px}
.batchActions button{flex:auto;padding:0 7px}
.batchActions button:last-child{color:var(--danger);flex:none}
.navTabs+.navPanelTitle{padding-top:0}
</style>
