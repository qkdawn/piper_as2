<script setup>
import {computed,inject,onMounted,ref,shallowRef} from 'vue'
import {sensorRequest,SvgIcon} from '../workspace.js'

const props=defineProps({maps:Array,choice:String,scene:Boolean,version:String,state:String,locked:Boolean})
const emit=defineEmits(['choose','back'])
const bench=inject('bench')
const standalone=inject('config').entry==='sensors'
const local=shallowRef([]),error=ref('')
const items=computed(()=>props.maps||local.value)
const sceneMap=computed(()=>bench.env==='sim'&&!standalone)
const selected=computed(()=>props.scene?'@scene':props.choice||'')
const description=computed(()=>props.scene?'场景 SLAM 地图':items.value.find(m=>m.id===props.choice)?.name)
async function load(){
  if(props.maps)return
  try{
    local.value=(await sensorRequest('/sensors/maps/list')).filter(navigable)
    error.value=''
  }catch{error.value='读取本地地图失败'}
}
function choose(event){
  const id=event.target.value
  event.target.value=selected.value
  if(props.locked||bench.blocked)return
  if(id==='@scene')bench.open(bench.links.lab)
  else if(id==='@local')bench.open(bench.links.plan)
  else if(props.scene)bench.open(bench.links.plan+'/'+encodeURIComponent(id))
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
      <select id="planMapChoice" :value="selected" :disabled="locked||!!bench.blocked"
              @change="choose" @focus="load">
        <option v-if="!scene&&!choice" value="" disabled>请选择地图</option>
        <optgroup v-if="sceneMap" label="当前仿真场景">
          <option value="@scene">{{scene&&!version?'场景地图':'SLAM 地图'}}{{scene&&version?' · '+version.slice(0,7):''}}</option>
        </optgroup>
        <optgroup v-if="items.length" :label="sceneMap?'本地栅格预演':'本地导航栅格'">
          <option v-for="item in items" :key="item.id" :value="item.id">{{item.name}}{{item.revision?' · v'+item.revision:''}}</option>
        </optgroup>
        <option v-if="scene" value="@local">浏览本地栅格…</option>
        <option v-if="error" disabled>{{error}}</option>
      </select>
      <button v-if="!scene&&choice" id="backMap" title="在数据中查看当前地图" aria-label="返回地图" @click="emit('back')"><SvgIcon name="expand" :size="15"/></button>
    </div>
    <span class="navLocator" :class="{located:state==='已定位'}" role="status">{{state}}</span>
  </Teleport>
</template>

<style scoped>
.navMapSelect,.navLocator{display:flex;align-items:center;gap:6px;font-size:13px;color:#476382;white-space:nowrap}
.navMapSelect{margin-left:9px;padding-left:12px;border-left:1px solid #dde6ef}
.navMapSelect select{width:clamp(122px,11vw,202px);height:32px;min-width:0;border:1px solid #dbe4f0;background:white;color:#153c6d;font:inherit;border-radius:7px;text-overflow:ellipsis;padding:0 6px}
.navMapSelect #backMap{background:none;border:0;padding:2px;color:#456689;display:flex;height:auto}
.navLocator{font-size:12px;margin-left:10px}
.navLocator:before{content:'';width:6px;height:6px;border-radius:50%;background:#ce8e30}
.navLocator.located:before{background:#16a576}
@media(max-width:1370px){.navMapSelect select{width:122px}.navMapSelect label{position:absolute;clip-path:inset(50%)}}
</style>
