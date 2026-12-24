<script setup>
import {computed,nextTick,ref,shallowRef} from 'vue'
import {ChevronLeft,Ellipsis,Pencil,Plus,Route,Search,X} from '@lucide/vue'
import Button from '../../shared/ui/Button.vue'
import PatrolStops from './PatrolStops.vue'
import {actions,maxLoops} from './patrol.js'

const props=defineProps({routes:Array,points:Map,current:String,onboard:Boolean,disabled:Boolean})
const emit=defineEmits(['save','trash','use'])
const query=ref(''),searching=ref(false),searchBox=ref(),titleBox=ref()
const opened=ref(''),hovered=ref(''),selected=ref(-1),highlight=ref(-1)
const draft=ref(null),sorting=shallowRef(null)
const rows=ref()
let scrollTop=0
const menu=ref(),target=ref(),deleting=ref(false)
const detail=computed(()=>props.routes.find(r=>r.id===opened.value))
const route=computed(()=>draft.value??detail.value)
const label=stop=>props.points.get(stop.pointId)?.name??'点位不可用'
const summary=r=>r.stops.map(label).join(' → ')
const filtered=computed(()=>{
  const term=query.value.trim().toLowerCase()
  return props.routes.filter(r=>!term||[r.name,...r.stops.map(label)].some(name=>name.toLowerCase().includes(term)))
})
const preview=computed(()=>{
  const stops=sorting.value??route.value?.stops??filtered.value.find(r=>r.id===hovered.value)?.stops??[]
  const places=stops.map(s=>props.points.get(s.pointId))
  return {
    markers:places.every(Boolean)?places.map(p=>[p.x,p.y,p.yaw]):[],
    selected:highlight.value>=0?highlight.value:selected.value
  }
})
function open(id){
  if(rows.value)scrollTop=rows.value.scrollTop
  opened.value=id
  if(!id)nextTick(()=>{if(rows.value)rows.value.scrollTop=scrollTop})
  hovered.value=''
  draft.value=sorting.value=null
  selected.value=highlight.value=-1
}
defineExpose({preview,editing:computed(()=>!!draft.value),saved:open})
function edit(r,copy=false,focusName=true){
  if(rows.value)scrollTop=rows.value.scrollTop
  draft.value={
    id:copy?undefined:r?.id,name:copy?r.name.slice(0,77)+' 副本':r?.name??'',
    loops:r?.loops??1,stops:r?.stops.map(({pointId,action})=>({pointId,action}))??[]
  }
  hovered.value=''
  if(focusName)nextTick(()=>titleBox.value?.select())
}
function toggleSearch(){
  searching.value=!searching.value
  query.value=''
  if(searching.value)nextTick(()=>searchBox.value.focus())
}
function showMenu(event,r){
  target.value=r
  deleting.value=false
  const rect=event.currentTarget.getBoundingClientRect()
  menu.value.showPopover()
  const el=menu.value
  el.style.left=Math.max(4,rect.right-el.offsetWidth)+'px'
  el.style.top=Math.max(4,Math.min(rect.bottom+4,innerHeight-el.offsetHeight-6))+'px'
  el.querySelector('button')?.focus({preventScroll:true})
}
function add(event){
  const pointId=event.target.value
  if(!pointId)return
  draft.value.stops.push({pointId,action:props.onboard?'arrive':'dwell'})
  selected.value=draft.value.stops.length-1
  event.target.value=''
}
function remove(i){
  draft.value.stops.splice(i,1)
  selected.value=highlight.value=-1
}
const valid=computed(()=>draft.value?.name.trim()&&draft.value.stops.length>=2&&
  draft.value.stops.every(s=>props.points.has(s.pointId)))
</script>

<template>
  <section class="routeLibrary" aria-label="巡检路线库">
    <template v-if="!route">
      <div class="bar">
        <strong>路线 <small>{{routes.length}}</small></strong>
        <Button variant="ghost" size="icon-sm" aria-label="搜索路线" :aria-pressed="searching" @click="toggleSearch"><Search/></Button>
        <Button variant="ghost" size="icon-sm" aria-label="新建路线" :disabled="disabled" @click="edit()"><Plus/></Button>
      </div>
      <input v-if="searching" ref="searchBox" v-model="query" type="search" placeholder="搜索路线或站点" aria-label="搜索路线或站点" @keydown.esc="toggleSearch">
      <div ref="rows" class="rows">
        <div v-for="r in filtered" :key="r.id" class="entry" :class="{current:current===r.id}"
          @mouseenter="hovered=r.id" @mouseleave="hovered=''">
          <button class="browse" :aria-current="current===r.id" @click="open(r.id)" @focus="hovered=r.id" @blur="hovered=''">
            <Route/>
            <span>
              <b :title="r.name">{{r.name}}</b>
              <small :title="summary(r)">{{summary(r)}}</small>
              <small>{{r.stops.length}} 站 · {{r.loops}} 圈</small>
            </span>
          </button>
          <Button variant="ghost" size="icon-sm" :aria-label="r.name+'的更多操作'" :disabled="disabled" @click="showMenu($event,r)"><Ellipsis/></Button>
        </div>
        <p v-if="!filtered.length&&!disabled">{{routes.length?'没有匹配的路线':'暂无路线'}}</p>
      </div>
    </template>
    <template v-else>
      <div class="bar" v-if="draft">
        <strong>{{draft.id?'编辑路线':'新建路线'}}</strong>
        <Button variant="ghost" size="sm" :disabled="disabled" @click="open(opened)">取消</Button>
      </div>
      <div class="bar" v-else>
        <Button variant="ghost" size="sm" class="back" @click="open('')"><ChevronLeft/>所有路线</Button>
        <Button variant="ghost" size="icon-sm" aria-label="更多路线操作" :disabled="disabled" @click="showMenu($event,route)"><Ellipsis/></Button>
      </div>
      <template v-if="draft">
        <input type="text" ref="titleBox" v-model="draft.name" aria-label="路线名称" placeholder="路线名称" maxlength="80" :disabled="disabled">
        <label class="bar">巡检圈数
          <select v-model="draft.loops" :disabled="disabled"><option v-for="n in maxLoops" :key="n" :value="n">{{n}} 圈</option></select>
        </label>
      </template>
      <div v-else>
        <div class="bar">
          <strong>{{route.name}}</strong>
          <Button variant="ghost" size="icon-sm" aria-label="编辑路线" :disabled="disabled" @click="edit(route)"><Pencil/></Button>
        </div>
        <small>{{route.stops.length}} 站 · {{route.loops}} 圈</small>
      </div>
      <div class="bar">
        <b>站点顺序</b>
        <select v-if="draft" aria-label="添加站点" :disabled="disabled||!points.size" @change="add">
          <option value="">{{points.size?'＋ 添加站点':'请先在点位页新建点位'}}</option>
          <option v-for="[id,p] in points" :value="id" :key="id">{{p.name}}</option>
        </select>
      </div>
      <PatrolStops catalog v-model:selected="selected" :points="route.stops" :names="route.stops.map(label)"
        :locked="disabled" :readonly="!draft" @change="draft.stops=$event" @highlight="highlight=$event" @sort-preview="sorting=$event">
        <template #tools="{point,index}">
          <select v-if="draft&&onboard" v-model="point.action" :disabled="disabled" :aria-label="'第'+(index+1)+'站动作'">
            <option v-for="(name,key) in actions" :key="key" :value="key">{{name}}</option>
          </select>
          <small v-else-if="onboard">{{actions[point.action]}}</small>
          <Button v-if="draft" size="icon-sm" variant="ghost" :disabled="disabled" :aria-label="'移除第'+(index+1)+'站'" @click="remove(index)"><X/></Button>
        </template>
      </PatrolStops>
      <footer>
        <small v-if="draft&&draft.stops.length<2">至少需要 2 个站点</small>
        <Button v-if="draft" :disabled="disabled||!valid" @click="emit('save',{...draft,name:draft.name.trim()})">保存路线</Button>
        <Button v-else :disabled="disabled" @click="emit('use',route.id)">使用此路线</Button>
      </footer>
    </template>
    <div ref="menu" popover="auto" class="routeActions ws-menu">
      <template v-if="deleting">
        <div class="deleteName">{{target.name}}</div>
        <button class="remove" @click="menu.hidePopover();emit('trash',target.id)">确认移至回收站</button>
        <button @click="menu.hidePopover()">取消</button>
      </template>
      <template v-else>
        <button @click="menu.hidePopover();edit(target)">重命名</button>
        <button @click="menu.hidePopover();edit(target,false,false)">编辑站点</button>
        <button @click="menu.hidePopover();edit(target,true)">创建副本</button>
        <button class="remove" @click="deleting=true">删除路线</button>
      </template>
    </div>
  </section>
</template>

<style scoped>
.navigationPanel .routeLibrary{display:flex;flex:1 0 auto;flex-direction:column;gap:12px;font-size:14px;min-width:0}
.bar,.entry,.browse{display:flex;align-items:center;gap:6px;min-width:0}
.bar{justify-content:space-between}
.bar strong{font-size:16px;font-weight:600;margin-right:auto;overflow-wrap:anywhere}
.bar .back{padding-left:0;color:var(--accent)}
small,p{font-size:12px;font-weight:400;color:var(--muted);font-variant-numeric:tabular-nums;white-space:nowrap}
strong small{margin-left:4px;font-size:14px}
.rows,.patrolEditor{position:relative;flex:1 1 0;min-height:100px}
.rows{overflow:auto;scrollbar-width:thin}
.entry{padding-right:4px;border-radius:9px;color:var(--muted)}
.entry:hover,.entry:focus-within{background:var(--field)}
.entry.current{background:var(--tint)}
.browse{flex:1;align-items:flex-start;gap:10px;padding:9px 0 9px 9px;background:none;border:0;text-align:left;color:var(--ink);cursor:pointer}
.browse svg{width:17px;height:17px;margin-top:2px;flex:none;color:var(--accent)}
.browse span{display:grid;gap:2px;min-width:0}
.browse b,.browse small{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.browse b{font-size:14px;font-weight:550}
input,select{height:34px;min-width:0;border:1px solid var(--edge);border-radius:7px;background:var(--field);color:var(--ink);padding:0 8px;font:inherit}
select{max-width:65%;font-size:13px}
.patrolEditor select{max-width:40%;height:29px;font-size:12px}
footer{display:grid;gap:8px;border-top:1px solid var(--edge);padding-top:12px}
footer button{background:var(--brand);color:white}
.deleteName{padding:6px 10px;color:var(--muted);max-width:210px;overflow-wrap:anywhere}
.routeActions{position:fixed;inset:auto;margin:0;min-width:150px}
</style>
