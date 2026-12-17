<script setup>
import {computed,inject,ref,shallowRef,watch} from 'vue'
import {sensorRequest,SvgIcon} from '../workspace.js'

const props=defineProps({maps:Array,choice:String,scene:Object,mapName:String,version:String,state:String,registration:Object,resolution:Number})
const emit=defineEmits(['choose','back','pick'])
const bench=inject('bench')
const versions=shallowRef([]),error=ref(''),loading=ref(false)
const selected=computed(()=>props.scene?'@scene':props.choice||'')
const current=computed(()=>versions.value.find(m=>m.mapId===props.version))
const points=value=>(100*value).toFixed(1)
const matchDetails=computed(()=>{
  const search=props.registration?.search
  const info=['点云与地图的匹配分，满分 100，不代表定位成功概率。']
  if(search){
    info.push(search.recovered==null?'最近全局搜索最佳 '+points(search.best)+' 分':
      '与连续里程计一致的恢复位置 '+points(search.recovered)+' 分')
    info.push(search.alternative==null?'未找到其他位置候选':'其他位置最高 '+points(search.alternative)+' 分')
  }
  return info.join('\n')
})
const title=computed(()=>props.scene?props.mapName||current.value?.name:props.maps?.find(m=>m.id===props.choice)?.name)

function label(name,id){
  const prefix=props.scene.name+' · '
  const short=name?.startsWith(prefix)?name.slice(prefix.length):name
  return short||'SLAM '+id.slice(0,7)
}
const date=new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
function details(item){
  const res=item.resolution??(item.mapId===props.version?props.resolution:null)
  const code=item.mapId.slice(0,7)
  return [item.created&&date.format(item.created),item.algorithm||'FAST-LIO2',res>0&&+(res*100).toFixed(2)+' cm / 格',
    !item.name?.endsWith(code)&&code,item.saved===false&&'未保存'].filter(Boolean).join(' · ')
}
let revision=0
async function loadScene(){
  if(!props.scene)return
  const ticket=++revision
  loading.value=true
  try{
    const data=await sensorRequest('/api/scene-maps',undefined,5000)
    if(ticket!==revision)return
    if(data.scene!==props.scene.id)throw Error()
    versions.value=data.items.filter(m=>m.saved!==false)
    error.value=''
  }catch{
    if(ticket===revision){
      versions.value=[]
      error.value='读取失败，请重新展开地图列表'
    }
  }finally{if(ticket===revision)loading.value=false}
}
watch(()=>[props.scene?.id,props.version,props.mapName],()=>{
  versions.value=[]
  error.value=''
  loadScene()
},{immediate:true})
async function choose(event){
  const select=event.target,id=select.value,name=select.selectedOptions[0]?.textContent
  select.value=selected.value
  if(!id||id===selected.value)return
  if(props.scene){
    if(id.startsWith('@map/'))emit('pick',{mapId:id.slice(5),name})
    return
  }
  error.value=bench.blocked
  if(error.value)return
  if(bench.checkGridSwitch&&!await bench.checkGridSwitch('地图',name))return
  emit('choose',id)
}
</script>

<script>
export const navigable=m=>m.mode!=='pcd'&&m.hasGrid!==false&&m.plannable!==false&&!m.planIssue
</script>

<template>
  <Teleport defer to="#navigationSource">
    <div class="navMapSelect">
      <label for="planMapChoice">地图</label>
      <select id="planMapChoice" :value="selected" :class="{sceneMaps:scene}" :title="[title,current&&details(current)].filter(Boolean).join(' · ')"
              @change="choose" @focus="loadScene">
        <template v-if="scene">
          <button type="button" class="mapSummary">{{version?label(title,version):'未选择地图'}}</button>
          <option v-if="version" value="@scene" :data-detail="current&&details(current)">{{label(title,version)}}</option>
          <option v-else value="@scene" disabled>未选择地图</option>
          <option v-for="item in versions.filter(m=>m.mapId!==version)" :key="item.mapId" :value="'@map/'+item.mapId"
                  :data-detail="details(item)" :title="details(item)">{{label(item.name,item.mapId)}}</option>
          <option v-if="error" disabled>{{error}}</option>
          <option v-else-if="!version&&!versions.length" disabled>{{loading?'正在读取…':'当前场景暂无兼容地图'}}</option>
        </template>
        <template v-else>
          <option v-if="!choice" value="" disabled>未选择地图</option>
          <option v-for="item in maps" :key="item.id" :value="item.id">{{item.name}}{{item.revision?' · v'+item.revision:''}}</option>
        </template>
      </select>
      <button v-if="!scene&&choice" id="backMap" title="在数据中查看当前地图" aria-label="返回地图" @click="emit('back')"><SvgIcon name="expand" :size="15"/></button>
    </div>
    <span v-if="!scene&&error" role="alert">{{error}}</span>
    <span v-if="state" class="navLocator" :class="{located:state==='已定位'}" role="status">{{state}}<span
      v-if="state==='已定位'&&registration" :title="matchDetails"> · {{registration.score==null?'匹配重试中':'匹配 '+points(registration.score)+' 分'}}</span></span>
  </Teleport>
</template>

<style scoped>
.navMapSelect,.navLocator{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);white-space:nowrap}
.navMapSelect{padding-left:12px;border-left:1px solid var(--edge)}
.navMapSelect select{width:clamp(150px,12vw,218px);height:32px;min-width:0;border:1px solid var(--edge);background:white;color:var(--ink);font:inherit;border-radius:7px;text-overflow:ellipsis;padding:0 8px;cursor:pointer}
.navMapSelect select:hover{background:#f5f8fc;border-color:#bdcde2}
.navMapSelect #backMap{background:none;border:0;padding:2px;color:var(--muted);display:flex;height:auto}
.navLocator:before{content:'';width:6px;height:6px;border-radius:50%;background:#ce8e30}
.navLocator.located:before{background:#16a576}
@supports (appearance:base-select){
  .sceneMaps,.sceneMaps::picker(select){appearance:base-select}
  .sceneMaps{align-items:center;gap:6px}
  .sceneMaps .mapSummary{display:block;min-width:0;padding:0;border:none;background:none;font:inherit;text-align:left;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
  .sceneMaps::picker-icon{color:var(--muted);font-size:11px}
  .sceneMaps::picker(select){margin-block:5px;min-width:300px;max-width:min(420px,95vw);max-height:55vh;padding:4px;border:1px solid var(--edge);border-radius:10px;background:white;box-shadow:0 8px 28px #0f294524}
  .sceneMaps option{display:grid;grid-template-columns:16px 1fr;column-gap:6px;row-gap:2px;padding:9px;border-radius:6px;white-space:normal;overflow-wrap:anywhere;font-size:13px;color:var(--ink);cursor:pointer}
  .sceneMaps option::checkmark{grid-column:1;color:var(--brand)}
  .sceneMaps option[data-detail]::after{content:attr(data-detail);grid-column:2;color:var(--muted);font-size:12px}
  .sceneMaps option:checked{color:var(--brand);background:#eff5ff}
  .sceneMaps option:disabled{display:block;color:var(--muted);cursor:default}
  .sceneMaps option:disabled:checked{display:none}
  .sceneMaps option:enabled:is(:hover,:focus){background:#e6effc}
}
@media(max-width:1450px){.navMapSelect{padding-left:8px}.navMapSelect select.sceneMaps{width:142px}}
</style>
