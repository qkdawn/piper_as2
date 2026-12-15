<script setup>
import {computed,defineAsyncComponent,nextTick,ref,watch} from 'vue'
import {useEventListener,onClickOutside} from '@vueuse/core'
import {SvgIcon} from '../workspace.js'
import {fields,bytes,types,glyph,columns} from './library.js'
import {origins,originOf,sourceLabel,isRun,pairFor} from './archive.js'
import ResourcePreview from './ResourcePreview.vue'
import MapLink from './MapLink.vue'

const RunCompare=defineAsyncComponent(()=>import('./RunCompare.vue'))

const props=defineProps({items:Array,visible:Boolean,storage:Object,trash:Boolean,error:String})
const emit=defineEmits(['show','action','refresh','notify'])
const scroll=ref(),list=ref(),menu=ref(),popup=ref(),detailWidth=ref(340)
const filter=ref('all'),query=ref(''),sort=ref('recent'),mode=ref('list')
const origin=ref('all'),pair=ref(null)
const selected=ref(new Set())
let anchor='',focus='',saved,top=0
const runs=computed(()=>props.items.filter(isRun).sort((a,b)=>b.created-a.created))
const subset=computed(()=>props.items.filter(x=>!!x.deleted===props.trash&&
  (props.trash||origin.value==='all'||originOf(x)===origin.value)))
const count=kind=>subset.value.filter(x=>kind==='all'||x.type===kind).length
const shown=computed(()=>{
  const q=query.value.trim().replaceAll('/','-').toLowerCase()
  const time=x=>(props.trash?x.deleted:x.created)||0
  return subset.value.filter(x=>(props.trash||filter.value==='all'||filter.value===x.type)&&
    (!q||[x.name,x.id,types[x.type],fields(x)['创建时间']].join(' ').toLowerCase().includes(q)))
    .sort((a,b)=>sort.value==='name'?a.name.localeCompare(b.name,'zh-CN'):
      sort.value==='size'?b.size-a.size:sort.value==='duration'?(b.seconds||0)-(a.seconds||0):
      (time(b)-time(a))*(sort.value==='oldest'?-1:1))
})
const cols=computed(()=>columns[props.trash?'trash':filter.value])
const template=computed(()=>'18px minmax(164px,2fr) '+cols.value.map(k=>k.endsWith('时间')?'150px':'minmax(83px,1fr)').join(' ')+' 36px')
const chosen=computed(()=>shown.value.filter(x=>selected.value.has(x.id)))
const single=computed(()=>chosen.value.length===1?chosen.value[0]:null)
const readonly=computed(()=>chosen.value.some(x=>x.readonly))
const details=computed(()=>{
  if(!single.value)return {}
  const labels=fields(single.value)
  const keys=props.trash?columns.trash:[...columns[single.value.type],'文件大小','格式','消息数量','来源录包','帧数']
  return {来源:sourceLabel(single.value),来源依据:single.value.originNote||'—',
    ...Object.fromEntries(keys.filter(k=>labels[k]!=null).map(k=>[k,labels[k]]))}
})
function compare(){
  pair.value=pairFor(runs.value,chosen.value)
}
function clear(){
  selected.value.clear()
  anchor=focus=''
}
function action(op){
  popup.value=null
  emit('action',op,chosen.value)
}
function open(row){
  popup.value=null
  if(props.trash)emit('action','restore',[row])
  else emit('show','#view/'+row.id)
}
function pick(id,event={},toggle=false){
  const ids=selected.value,idx=v=>shown.value.findIndex(x=>x.id===v)
  if(!event.ctrlKey&&!event.metaKey&&!toggle)ids.clear()
  if(event.shiftKey&&anchor&&idx(anchor)>=0){
    const a=idx(anchor),b=idx(id)
    for(const row of shown.value.slice(Math.min(a,b),Math.max(a,b)+1))ids.add(row.id)
  }else{
    if(ids.has(id))ids.delete(id)
    else ids.add(id)
    anchor=id
  }
  focus=id
}
function all(){selected.value=new Set(shown.value.map(x=>x.id))}
function context(e,row){
  if(!selected.value.has(row.id))pick(row.id)
  popup.value={left:Math.max(4,Math.min(e.clientX,innerWidth-190))+'px',top:Math.max(4,Math.min(e.clientY,innerHeight-214))+'px'}
}
onClickOutside(menu,()=>{popup.value=null})
async function copy(){
  popup.value=null
  try{await navigator.clipboard.writeText(single.value.name);emit('notify','名称已复制')}
  catch{emit('notify','复制失败')}
}
function resize(e){
  if(e.currentTarget.hasPointerCapture(e.pointerId))detailWidth.value=Math.max(285,Math.min(540,innerWidth-e.clientX))
}
watch([query,sort,filter,origin],()=>{scroll.value.scrollTop=0})
watch(shown,items=>{
  const ids=new Set(items.map(x=>x.id))
  for(const id of selected.value)if(!ids.has(id))selected.value.delete(id)
  popup.value=null
})
watch(()=>props.visible,on=>{
  if(on)nextTick(()=>{scroll.value.scrollTop=top})
  else{top=scroll.value.scrollTop;popup.value=null;pair.value=null}
})
watch(()=>props.trash,bin=>{
  if(bin)saved={query:query.value,selected:new Set(selected.value),top:scroll.value.scrollTop}
  selected.value=bin?new Set():saved?.selected||new Set()
  query.value=bin?'':saved?.query||''
  nextTick(()=>{scroll.value.scrollTop=bin?0:saved?.top||0})
},{flush:'sync'})
useEventListener(document,'keydown',e=>{
  if(!props.visible||e.defaultPrevented||document.querySelector('dialog[open]')||
    e.target.closest('input:not([type=checkbox]),textarea,select,[contenteditable]'))return
  if(e.key==='Escape'){
    if(popup.value)popup.value=null
    else if(chosen.value.length)clear()
    else if(props.trash)emit('show','#library')
    else return
  }else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a')all()
  else if(['ArrowUp','ArrowDown'].includes(e.key)&&shown.value.length){
    const i=shown.value.findIndex(x=>x.id===focus)
    const index=Math.min(shown.value.length-1,Math.max(0,i+(e.key==='ArrowUp'?-1:1)))
    pick(shown.value[index].id,e)
    list.value.children[index].scrollIntoView({block:'nearest'})
  }else if(e.key==='Enter'&&single.value&&!e.target.closest('button'))open(single.value)
  else if(e.key==='F2'&&single.value&&!readonly.value&&!props.trash)action('rename')
  else if(e.key==='Delete'&&chosen.value.length&&!readonly.value)action(props.trash?'purge':'trash')
  else return
  e.preventDefault()
})
</script>

<template>
<div id="libraryPanel" :hidden="!visible">
  <div class="libraryFilters" :hidden="trash">
    <div id="resourceTypes" role="group" aria-label="资源类型">
      <button v-for="(title,id) in types" :key="id" :data-type="id" :aria-pressed="filter===id"
        @click="filter=id;clear()">{{ title }}<small>{{ count(id) }}</small></button>
    </div>
    <div class="originFilter">来源
      <div id="resourceOrigins" role="group" aria-label="资源来源" class="ws-switch">
        <button v-for="(title,id) in origins" :key="id" :data-origin="id" :aria-pressed="origin===id"
          @click="origin=id;clear()">{{ title }}</button>
      </div>
    </div>
  </div>
  <div class="libraryTools" :hidden="chosen.length>=2">
    <label class="librarySearch"><SvgIcon name="find" :size="17"/><input type="search" id="resourceSearch" v-model="query" aria-label="搜索资源" placeholder="搜索名称或日期"></label>
    <button v-if="!trash" id="patrolAssets" class="compareRuns" @click="$emit('show','#patrol/routes')"><SvgIcon name="trail"/>巡检管理</button>
    <button v-if="!trash" class="compareRuns" @click="compare"><SvgIcon name="layers"/>运行对比</button>
    <button class="ws-tool" title="刷新资源" aria-label="刷新资源" @click="$emit('refresh')"><SvgIcon name="reset"/></button>
    <select id="resourceSort" v-model="sort" aria-label="资源排序">
      <option value="recent">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option>
      <option value="size">文件大小</option><option value="duration">录制时长</option>
    </select>
    <div id="resourceLayout" class="ws-switch" role="group" aria-label="显示方式">
      <button v-for="[id,label] in [['list','列表视图'],['cards','缩略图视图']]" :key="id" class="ws-tool"
        :title="label" :aria-label="label" :aria-pressed="mode===id" :data-layout="id" @click="mode=id"><SvgIcon :name="id"/></button>
    </div>
  </div>
  <div id="bulk" :hidden="chosen.length<2">
    <b>已选 {{ chosen.length }} 项　{{ bytes(chosen.reduce((n,x)=>n+x.size,0)) }}</b>
    <button v-if="chosen.length===2&&chosen.every(isRun)" @click="compare">运行对比</button>
    <button @click="action(trash?'restore':'export')">{{ trash?'恢复':'批量导出' }}</button>
    <button v-if="!readonly" class="warn" @click="action(trash?'purge':'trash')">{{ trash?'永久删除':'移入回收站' }}</button>
    <button aria-label="取消选择" class="ws-tool" @click="clear"><SvgIcon name="close"/></button>
  </div>
  <div id="resourceDesk">
    <div id="libraryScroll" ref="scroll" tabindex="0" aria-label="资源" :data-layout="mode" :style="{'--cols':template}"
      @scroll="popup=null" @click="!$event.target.closest('article,#columns')&&clear()">
      <div id="columns" :hidden="mode!=='list'">
        <input type="checkbox" aria-label="全选" :checked="!!chosen.length&&chosen.length===shown.length"
          :indeterminate="!!chosen.length&&chosen.length!==shown.length" @change="$event.target.checked?all():clear()">
        <span>名称</span><span v-for="col in cols" :key="col">{{ col }}</span><span>操作</span>
      </div>
      <div id="resourceList" ref="list">
        <article v-for="row in shown" :key="row.id" :class="['resource',row.type,{chosen:selected.has(row.id)}]"
          :data-id="row.id" :data-grid="row.hasGrid" :data-mode="row.mode" @click="pick(row.id,$event)" @contextmenu.prevent="context($event,row)"
          @dblclick="!$event.target.closest('input,button')&&open(row)">
          <ResourcePreview v-if="visible&&mode==='cards'&&!trash" class="thumbnail" :item="row"/>
          <input type="checkbox" :aria-label="'选择 '+row.name" :checked="selected.has(row.id)" @click.stop="pick(row.id,$event,true)">
          <div class="resourceMain" :title="row.name">
            <SvgIcon :name="glyph[row.type]" :size="19"/><b>{{ row.name }}</b>
            <small class="resourceOrigin" :data-origin="originOf(row)" :title="row.originNote">{{ sourceLabel(row) }}</small>
          </div>
          <span v-for="k in mode==='cards'?['文件大小',trash?'删除时间':'创建时间']:cols" :key="k" class="dcCell">{{ fields(row)[k]??'—' }}</span>
          <button class="ws-tool" title="更多操作" aria-label="更多操作" @click.stop="context($event,row)"><SvgIcon name="more"/></button>
        </article>
      </div>
      <div id="libraryStatus" role="status">{{ error||(shown.length?'':query?'未找到匹配的资源':trash?'回收站为空':
        origin!=='all'?'此类型下暂无'+origins[origin]+'来源的资源':'暂无资源') }}</div>
    </div>
    <aside id="resourceDetail" v-if="single" :style="{width:detailWidth+'px'}">
      <div id="divider" @pointerdown="$event.currentTarget.setPointerCapture($event.pointerId)" @pointermove="resize"></div>
      <div class="ws-heading"><h2>资源详情</h2><button class="ws-tool" aria-label="关闭资源详情" @click="clear"><SvgIcon name="close"/></button></div>
      <ResourcePreview id="quickView" v-if="visible&&!trash" :key="single.id" :item="single" interactive/>
      <div class="ws-heading"><h2 id="detailName">{{ single.name }}{{ readonly?'（只读）':'' }}</h2>
        <button class="ws-tool" aria-label="重命名" v-if="!trash&&!readonly" @click="action('rename')"><SvgIcon name="edit"/></button>
      </div>
      <div id="detailActions">
        <button class="dcPrimary" @click="open(single)">{{ trash?'恢复':single.type==='map'?'查看地图':'开始回放' }}</button>
        <button v-if="!trash" class="ws-tool" aria-label="导出" @click="action('export')"><SvgIcon name="download"/></button>
        <button class="ws-tool" aria-label="更多操作" @click="context($event,single)"><SvgIcon name="more"/></button>
      </div>
      <MapLink v-if="!trash&&single.type!=='sim'" :item="single" @show="$emit('show',$event)"/>
      <dl id="detailFields"><template v-for="(v,k) in details" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></template></dl>
    </aside>
  </div>
  <div id="libraryFoot"><span id="resourceCount">共 {{ shown.length }} 项{{ chosen.length?'　已选 '+chosen.length+' 项':'' }}</span>
    <button id="storage" @click="$emit('action','configure')">存储空间　{{ bytes(storage.used) }}　/　可用 {{ bytes(storage.free) }}</button>
    <button id="trash" :hidden="trash" @click="$emit('show','#trash')"><SvgIcon name="trash"/>回收站 {{ items.filter(x=>x.deleted).length }}</button>
  </div>
  <div v-if="popup" ref="menu" class="dcMenu" role="menu" :style="popup">
    <template v-if="single&&!trash">
      <button @click="open(single)">{{ single.type==='map'?'查看地图':'回放' }}</button>
      <button v-if="!readonly" @click="action('rename')">重命名</button>
      <button @click="copy">复制资源名称</button>
    </template>
    <button @click="action(trash?'restore':'export')">{{ trash?'恢复':'导出' }}</button>
    <button v-if="!readonly" class="warn" @click="action(trash?'purge':'trash')">{{ trash?'永久删除':'移入回收站' }}</button>
  </div>
  <RunCompare v-if="pair&&visible&&!trash" :runs="runs" :initial="pair" @close="pair=null"/>
</div>
</template>
