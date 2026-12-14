<script setup>
import {computed,shallowReactive,onScopeDispose,toRefs,watch} from 'vue'
import {SvgIcon,sensorRequest as read} from '../workspace.js'
import {bagItem,mapItem} from './library.js'
import ResourceCard from './ResourceCard.vue'

const props=defineProps({visible:Boolean})
const ui=shallowReactive({items:[],filter:'all',query:'',sort:'recent',mode:'cards',loading:false,error:''})
const search=computed(()=>ui.query.toLowerCase().trim().replaceAll('/','-'))
const matches=computed(()=>ui.items.filter(x=>(ui.filter==='all'||ui.filter===x.type)&&
    [x.title,x.name,x.label,x.meta].join(' ').toLowerCase().includes(search.value)).sort((a,b)=>{
  if(ui.sort==='name')return a.title.localeCompare(b.title,'zh-CN')
  if(!a.date||!b.date)return Number(!!b.date)-Number(!!a.date)
  return (b.date-a.date)*(ui.sort==='oldest'?-1:1)
}))
let sequence=0
const notice=computed(()=>ui.loading?'正在读取资源…':ui.error||(matches.value.length?'':search.value?
  '没有匹配的资源':ui.filter==='map'?'暂无地图':ui.filter==='bag'?'暂无录制数据':'暂无本地资源'))
const layouts=[['cards','缩略图视图'],['list','列表视图']]
const count=kind=>ui.items.filter(x=>kind==='all'||x.type===kind).length
function pause(){
  sequence++
  ui.items=[]
}
onScopeDispose(pause)
async function show(){
  const token=++sequence
  ui.items=[]
  ui.loading=true
  const [bags,maps]=await Promise.allSettled([read('./library'),read('./maps/list')])
  if(token!==sequence)return
  ui.loading=false
  ui.items=[...(bags.value||[]).map(bagItem),...(maps.value||[]).map(mapItem)].map(shallowReactive)
  const failed=[bags.reason&&'录包',maps.reason&&'地图'].filter(Boolean).join('、')
  ui.error=failed&&failed+'读取失败，请刷新'
}

const {filter,query,sort,mode,loading}=toRefs(ui)
watch(()=>props.visible,visible=>visible?show():pause(),{immediate:true})
</script>

<template>
<div id="libraryPanel" :hidden="!visible">
  <div class="libraryTools">
    <div id="resourceTypes" role="group" aria-label="资源类型">
      <button data-type="all" :aria-pressed="filter==='all'" @click="filter='all'">全部<span v-text="count('all')"></span></button>
      <button data-type="bag" :aria-pressed="filter==='bag'" @click="filter='bag'">录制数据<span v-text="count('bag')"></span></button>
      <button data-type="map" :aria-pressed="filter==='map'" @click="filter='map'">地图<span v-text="count('map')"></span></button>
    </div>
    <div class="libraryFilters">
      <label class="librarySearch"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg><input type="search" id="resourceSearch" v-model="query" aria-label="搜索资源" placeholder="搜索名称或日期"></label>
      <select id="resourceSort" v-model="sort" aria-label="资源排序"><option value="recent">最新优先</option><option value="oldest">最早优先</option><option value="name">按名称</option></select>
      <div class="ws-switch" id="resourceLayout" role="group" aria-label="显示方式">
        <button v-for="[id,title] in layouts" :key="id" type="button" class="ws-tool" :data-layout="id" :aria-pressed="mode===id" :title="title" :aria-label="title" @click="mode=id"><svg-icon :name="id" :size="18"></svg-icon></button>
      </div>
      <button type="button" class="ws-tool" title="刷新资源" aria-label="刷新资源" :disabled="loading" @click="show"><svg-icon name="reset" :size="18"></svg-icon></button>
    </div>
  </div>
  <div id="libraryStatus" role="status" v-text="notice"></div>
  <div id="resourceList" :data-layout="mode">
    <resource-card v-for="item in matches" :key="item.type+':'+item.name" :item="item"></resource-card>
  </div>
</div>
</template>
