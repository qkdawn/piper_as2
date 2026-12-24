<script setup>
import Button from '../../shared/ui/Button.vue'
import Input from '../../shared/ui/Input.vue'
import {MapPin,Route,Ellipsis,Plus,Check} from '@lucide/vue'
import {computed,inject,ref,shallowRef,useId,watch} from 'vue'
import PointLibrary from './PointLibrary.vue'
import PatrolStops from './PatrolStops.vue'
import {maxLoops} from './patrol.js'
import {bindingKey, loadPatrols, savePatrol, patrolAction} from './patrolStore.js'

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
  if(id===routeId.value){
    if(!id&&props.onboard)startPick()
    return
  }
  if(id)chooseRoute(id)
  else{
    clearRoute()
    if(props.onboard)startPick()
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
const tab=ref('任务'),library=ref(null)
const picking=ref(false)
function startPick(){
  if(locked.value)return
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
defineExpose({library,finishPick,picking:computed(()=>library.value?library.value.placing:picking.value),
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
function writePoint(point){
  if(locked.value||!store.value)return
  syncCatalog(()=>savePatrol('point',{...point,binding:props.binding},store.value.revision),()=>{
    note('')
    library.value?.saved()
  })
}
function trashPoint(id){
  if(locked.value||!store.value)return
  syncCatalog(async()=>{
    await patrolAction('trash',[{type:'point',id}],store.value.revision)
    return loadPatrols()
  },()=>{note('');library.value?.saved()})
}
</script>

<template>
  <aside class="navigationPanel" :class="{activeTask:manual||executing,browsing:tab!=='任务'&&canBrowse}" aria-label="导航任务">
    <div v-if="canBrowse" class="navTabs" role="group" aria-label="导航工作区">
      <button v-for="item in ['任务','点位','路线']" :key="item" :aria-pressed="tab===item"
        :disabled="busy||library?.editing&&tab!==item" @click="openTab(item)">{{item}}</button>
    </div>
    <template v-if="tab!=='任务'&&canBrowse">
      <PointLibrary v-if="tab==='点位'" ref="library" :points="points" :routes="routes" :disabled="locked||!store"
        :patrol="patrol" :contains="contains" @clear="note('')" @pick="emit('pick')" @use="usePoint" @save="writePoint" @trash="trashPoint"/>
      <div v-else class="routeLibrary">
        <div class="routeHeading"><strong>已保存路线</strong>
          <Button size="sm" variant="ghost" @click="bench.open(bench.links.replay.replace('#library','#patrol/routes'))">管理</Button>
        </div>
        <button v-for="r in routes" :key="r.id" :disabled="locked" @click="useRoute(r.id)">
          <Route/><b>{{r.name}}</b><span>{{r.stops.length}} 站</span>
        </button>
        <p v-if="!routes.length&&!busy">暂无已保存路线</p>
      </div>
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
      <div v-if="patrol" class="routeTitle">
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
        <Button v-if="onboard&&props.points.length" type="button" size="icon-sm" variant="ghost"
                :disabled="locked" :title="picking?'完成加站':'追加站点'" :aria-label="picking?'完成加站':'追加站点'"
                @click="picking?finishPick():startPick()"><Check v-if="picking"/><Plus v-else/></Button>
        <Button size="sm" variant="ghost" v-if="key&&valid&&!routeMatch" class="navText" id="nameRoute" :disabled="locked" @click="edit('route')">保存</Button>
      </div>
      <slot name="editor"/>
      <div v-if="onboard&&!props.points.length" class="patrolEditor startPicking">
        <Button size="sm" variant="ghost" :disabled="locked" @click="picking?finishPick():startPick()">
          <MapPin v-if="picking"/><Plus v-else/>
          {{picking?'在地图上选点 · Esc 退出':patrol?'新建路线':'选择目标'}}
        </Button>
      </div>
      <PatrolStops v-else v-model:selected="selectedStation" :points="props.points" :single="!patrol" :required-single="!onboard" :coordinates="onboard"
                   :names="names" :locked="locked" :can-save="!!key" @save="savePoint" @orient="emit('orient',$event)"
                   @edit="(i,key,value)=>emit('edit',i,key,value)" @change="form='';emit('change',$event)"/>
      <div v-if="patrol" class="navCycles">
        <label for="patrolLoops">巡检圈数</label>
        <div>
          <Button size="icon-sm" variant="ghost" aria-label="减少圈数" :disabled="locked||loops<=1" @click="loops--">−</Button>
          <input v-if="onboard" id="patrolLoops" type="number" min="1" step="1" :disabled="locked" v-model.number="loops">
          <input v-else id="patrolLoops" type="number" min="1" :max="maxLoops" :value="loops" readonly>
          <Button size="icon-sm" variant="ghost" aria-label="增加圈数" :disabled="locked||!onboard&&loops>=maxLoops" @click="loops++">+</Button>
        </div>
      </div>
      <dialog ref="dialog" class="taskDialog" @cancel="form=''" @click.self="form=''">
        <form v-if="form&&key" class="patrolNaming" @submit.prevent="save(false)">
          <strong>{{form==='route'?'保存路线':'存入点位库'}}</strong>
          <Input autofocus id="patrolName" :aria-label="form==='point'?'巡检点名称':'路线名称'" v-model="name" maxlength="40"
                 :placeholder="form==='point'?'输入巡检点名称':'输入路线名称'" :disabled="locked" autocomplete="off"/>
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
.navigationPanel.browsing>:not(.navTabs,.pointLibrary,.routeLibrary,.navCatalog){display:none}
.navigationPanel .taskModes{background:var(--field);border:1px solid var(--edge);gap:3px}
.navigationPanel .taskModes button[aria-pressed=true]{color:var(--accent);background:var(--panel)}
.navigationPanel .navCycles>div{background:var(--field);border-radius:9px}
</style>

<style scoped>
.navigationPanel.browsing>:not(.navTabs,.pointLibrary,.routeLibrary,.navCatalog){display:none}
.startPicking{display:grid;place-items:center;color:var(--accent)}
.navTabs{margin-top:16px;background:var(--surface);display:grid;grid-template-columns:repeat(3,1fr);padding:4px;border-radius:10px;gap:4px}
.navTabs button,.routeLibrary button{border:none;background:transparent;color:var(--muted);cursor:pointer;border-radius:7px;min-height:36px;font-size:15px}
.navTabs button:hover,.routeLibrary button:hover{color:var(--ink);background:var(--field)}
.navTabs button[aria-pressed=true]{background:var(--field);color:var(--ink);font-weight:600}
.navTabs button:disabled{cursor:default;opacity:.55}
.navTabs+.navPanelTitle{padding-top:0}
.routeHeading{display:flex;align-items:center;justify-content:space-between;font-size:15px}
.routeLibrary>button{display:flex;gap:12px;align-items:center;width:100%;padding:12px;text-align:left}
.routeLibrary svg{width:18px;color:var(--accent)}
.routeLibrary b{flex:1;color:var(--ink);overflow-wrap:anywhere;font-weight:500}
.routeLibrary span{white-space:nowrap}
</style>
