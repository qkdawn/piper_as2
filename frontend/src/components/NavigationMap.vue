<script setup>
import {computed,inject,onMounted,ref,shallowRef,watch} from 'vue'
import {sensorRequest,SvgIcon} from '../workspace.js'

const props=defineProps({maps:Array,choice:String,scene:Boolean,sceneId:String,mapName:String,version:String,state:String})
const emit=defineEmits(['choose','back','pick'])
const bench=inject('bench')
const standalone=inject('config').entry==='sensors'
const local=shallowRef([]),error=ref('')
const versions=shallowRef([]),sceneError=ref('')
const items=computed(()=>props.maps||local.value)
const sceneMap=computed(()=>bench.env==='sim'&&!standalone)
const selected=computed(()=>props.scene?'@scene':props.choice||'')
const description=computed(()=>props.scene?props.mapName||'场景 SLAM 地图':items.value.find(m=>m.id===props.choice)?.name)
let revision=0
async function loadScene(){
  if(!props.scene)return
  const ticket=++revision
  try{
    const response=await fetch('/api/scene-maps',{cache:'no-store',signal:AbortSignal.timeout(5000)})
    if(!response.ok)throw Error()
    const data=await response.json()
    if(ticket!==revision||data.scene!==props.sceneId)return
    versions.value=data.items
    sceneError.value=''
  }catch{
    if(ticket===revision)sceneError.value='读取场景地图失败'
  }
}
watch(()=>[props.sceneId,props.version,props.mapName],()=>{
  versions.value=[]
  loadScene()
},{immediate:true})
async function load(){
  if(props.maps){error.value='';return}
  try{
    local.value=(await sensorRequest('/sensors/maps/list')).filter(navigable)
    error.value=''
  }catch{error.value='读取本地地图失败'}
}
function label(name,id){
  const code=id.slice(0,7)
  return name?.endsWith(code)?name:(name||'SLAM')+' · '+code
}
async function choose(event){
  const select=event.target,id=select.value,name=select.selectedOptions[0]?.textContent
  select.value=selected.value
  if(!id||id===selected.value)return
  if(props.scene){
    if(id.startsWith('@map/'))emit('pick',{mapId:id.slice(5),name})
    else emit('pick',{url:bench.links.plan+(id==='@local'?'':'/'+encodeURIComponent(id)),name})
    return
  }
  if(bench.blocked){
    error.value=bench.blocked
    return
  }
  error.value=''
  if(bench.checkGridSwitch&&!await bench.checkGridSwitch('地图',name))return
  if(id==='@scene')bench.open(bench.links.lab)
  else emit('choose',id)
}
onMounted(load)
</script>

<script>
export const navigable=m=>m.mode!=='pcd'&&m.hasGrid!==false&&m.plannable!==false&&!m.planIssue
</script>

<template>
  <Teleport defer to="#navigationSource">
    <div class="navMapSelect" :title="[description,version,error].filter(Boolean).join(' · ')">
      <label for="planMapChoice">地图</label>
      <select id="planMapChoice" :value="selected"
              @change="choose" @focus="load();loadScene()">
        <option v-if="!scene&&!choice" value="" disabled>选择地图</option>
        <optgroup v-if="sceneMap" label="当前仿真场景">
          <option value="@scene" :disabled="scene&&!version">{{scene?version?label(mapName,version):'选择地图':'场景地图'}}</option>
          <option v-for="item in versions.filter(m=>m.mapId!==version)" :key="item.mapId" :value="'@map/'+item.mapId">{{label(item.name,item.mapId)}}</option>
          <option v-if="sceneError" disabled>{{sceneError}}</option>
        </optgroup>
        <optgroup v-if="items.length" :label="sceneMap?'本地栅格预演':'本地导航栅格'">
          <option v-for="item in items" :key="item.id" :value="item.id">{{item.name}}{{item.revision?' · v'+item.revision:''}}</option>
        </optgroup>
        <option v-if="scene" value="@local">浏览本地栅格…</option>
        <option v-if="error" disabled>{{error}}</option>
      </select>
      <button v-if="!scene&&choice" id="backMap" title="在数据中查看当前地图" aria-label="返回地图" @click="emit('back')"><SvgIcon name="expand" :size="15"/></button>
    </div>
    <span v-if="!scene&&error" role="alert">{{error}}</span>
    <span class="navLocator" :class="{located:state==='已定位'}" role="status">{{state}}</span>
  </Teleport>
</template>

<style scoped>
.navMapSelect,.navLocator{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);white-space:nowrap}
.navMapSelect{margin-left:9px;padding-left:12px;border-left:1px solid var(--edge)}
.navMapSelect select{width:clamp(152px,12vw,230px);height:32px;min-width:0;border:1px solid var(--edge);background:white;color:var(--ink);font:inherit;border-radius:7px;text-overflow:ellipsis;padding:0 6px}
.navMapSelect #backMap{background:none;border:0;padding:2px;color:var(--muted);display:flex;height:auto}
.navMapSelect select:disabled{opacity:1;color:var(--muted);background:var(--surface,#f3f5f8)}
.navLocator{font-size:13px;margin-left:8px}
.navLocator:before{content:'';width:6px;height:6px;border-radius:50%;background:#ce8e30}
.navLocator.located:before{background:#16a576}
@media(max-width:1450px){.navMapSelect{margin-left:0;padding-left:8px}.navLocator{margin-left:0}.navMapSelect select{width:150px}.navMapSelect label{position:absolute;clip-path:inset(50%)}}
</style>
