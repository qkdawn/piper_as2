<script setup>
import {ref,useTemplateRef,watch} from 'vue'

const props=defineProps({
  points:{type:Array,required:true}, locked:Boolean, single:Boolean,
  names:Array, requiredSingle:Boolean
})
const emit=defineEmits(['change','edit'])
const selected=defineModel('selected',{default:-1})
const precision=ref(false)
function add(){
  precision.value=true
  selected.value=props.points.length
  emit('change',[...props.points,{x:0,y:0,yaw:null}])
}
const fields=[['x','X'],['y','Y'],['yaw','朝向']]
function update(index,key,input){
  const value=input.value===''&&key==='yaw'?null:input.valueAsNumber
  if(input.validity.badInput||value!==null&&!Number.isFinite(value)){
    input.value=props.points[index][key]??''
    return
  }
  emit('edit',index,key,value)
}
const list=useTemplateRef('list')

watch(selected,index=>{
  list.value?.children[index]?.scrollIntoView({block:'nearest'})
},{flush:'post'})

// Reorder the draft, never the executor's resolved coordinates or headings.
function move(index,offset){
  const next=props.points.slice()
  const [point]=next.splice(index,1)
  next.splice(index+offset,0,point)
  selected.value=index+offset
  emit('change',next)
}
function remove(index){
  selected.value=Math.min(index,props.points.length-2)
  emit('change',props.points.filter((_,i)=>i!==index))
}
watch(()=>props.points.length,(count,prev)=>{
  if(list.value&&count>prev)list.value.scrollTop=list.value.scrollHeight
},{flush:'post'})
</script>

<template>
  <div class="patrolEditor">
    <div class="patrolTools">
      <span aria-live="polite">站点 · {{points.length}}</span>
      <slot name="tools"/>
      <button v-if="points.length" :aria-pressed="precision" @click="precision=!precision">{{precision?'收起坐标':'精确坐标'}}</button>
      <button v-if="!single" id="patrolClear" :disabled="locked||!points.length" @click="selected=-1;emit('change',[])">清空</button>
    </div>
    <div v-if="points.length&&precision" class="columns" :class="{single,requiredSingle}">
      <span>X (m)</span><span>Y (m)</span><span>朝向 (°)</span>
    </div>
    <ol id="patrolList" ref="list" aria-label="巡检顺序，坐标单位米">
      <li v-for="(point,i) in points" :key="i" :data-waypoint="i" :title="names?.[i]" :class="{chosen:selected===i}">
        <span class="stopNumber">{{i+1}}</span>
        <button v-if="!precision" class="station" :disabled="locked" :aria-pressed="selected===i" @click="selected=i">
          <b>{{names?.[i]||(single?'目标点':i===0?'首站':i===points.length-1?'末站':'巡检点 '+(i+1))}}</b>
          <span>{{point.yaw==null?'自由朝向':point.yaw+'°'}}</span>
        </button>
        <input v-show="precision" @focus="selected=i" v-for="[key,label] in fields" :key="key" type="number" :step="key==='yaw'?1:0.01"
               :aria-label="'第'+(i+1)+'站'+(key==='yaw'?'':' ')+label" :placeholder="key==='yaw'?'自由':''"
               :value="point[key]" :disabled="locked" @change="update(i,key,$event.target)">
        <button v-if="!single" class="move-up" :disabled="locked||!i" title="上移" :aria-label="'上移第'+(i+1)+'站'" @click="move(i,-1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg></button>
        <button v-if="!single" class="move-down" :disabled="locked||i===points.length-1" title="下移" :aria-label="'下移第'+(i+1)+'站'" @click="move(i,1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>
        <button v-if="!single||!requiredSingle" class="remove-stop" :disabled="locked" title="删除" :aria-label="'删除第'+(i+1)+'站'" @click="remove(i)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
      </li>
    </ol>
    <div v-if="!points.length" class="hint"><slot name="empty">点击加点，拖动定向</slot></div>
    <button class="add" aria-label="添加巡检点" v-if="!single||!points.length" :disabled="locked"
            @click="add">手动输入坐标</button>
  </div>
</template>

<style scoped>
#patrolList .station{display:flex;align-items:center;gap:6px;flex:1;min-width:0;justify-content:space-between;color:var(--ink);font:inherit}
.station b{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-weight:500}
.station span{white-space:nowrap;font-size:12px;color:var(--muted)}
#patrolList li.chosen{background:var(--tint)}
#patrolList li.chosen .stopNumber{background:var(--accent,var(--brand));color:var(--panel,#fff)}
.patrolTools button[aria-pressed]{color:var(--accent,var(--brand))}
.patrolTools button[aria-pressed]:hover,#patrolList :is(.move-up,.move-down):enabled:hover{background:var(--tint);color:var(--accent,var(--brand))}
#patrolList .station:focus-visible{outline-offset:-2px}
</style>
