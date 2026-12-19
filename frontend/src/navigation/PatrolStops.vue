<script setup>
import {useTemplateRef,watch} from 'vue'

const props=defineProps({
  points:{type:Array,required:true}, locked:Boolean, single:Boolean,
  active:{type:Number,default:-1}, visited:{type:Number,default:0}
})
const emit=defineEmits(['change'])
const list=useTemplateRef('list')

// Reorder the draft, never the executor's resolved coordinates or headings.
function move(index,offset){
  const next=props.points.slice()
  const [point]=next.splice(index,1)
  next.splice(index+offset,0,point)
  emit('change',next)
}
function remove(index){
  emit('change',props.points.filter((_,i)=>i!==index))
}
watch([()=>props.points.length,()=>props.active],([count,index],[prev])=>{
  if(!list.value)return
  if(index>=0)list.value.children[index]?.scrollIntoView({block:'nearest'})
  else if(count>prev)list.value.scrollTop=list.value.scrollHeight
},{flush:'post'})
</script>

<template>
  <div class="patrolEditor">
    <div v-if="!single" class="patrolTools">
      <span aria-live="polite">站点 · {{points.length}}</span>
      <slot name="tools"/>
      <button id="patrolClear" :disabled="locked||!points.length" @click="emit('change',[])">清空</button>
    </div>
    <slot v-if="points.length" name="columns"/>
    <ol id="patrolList" ref="list" aria-label="巡检顺序，坐标单位米">
      <li v-for="(point,i) in points" :key="i" :data-waypoint="i"
          :aria-current="i===active&&i>=visited?'step':null" :class="{visited:i<visited}">
        <span class="stopNumber">{{i+1}}</span>
        <slot :point="point" :index="i"/>
        <button v-if="!single" class="move-up" :disabled="locked||!i" title="上移" :aria-label="'上移第'+(i+1)+'站'" @click="move(i,-1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg></button>
        <button v-if="!single" class="move-down" :disabled="locked||i===points.length-1" title="下移" :aria-label="'下移第'+(i+1)+'站'" @click="move(i,1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>
        <button class="remove-stop" :disabled="locked" title="删除" :aria-label="'删除第'+(i+1)+'站'" @click="remove(i)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
      </li>
    </ol>
    <slot v-if="!points.length" name="empty"/>
  </div>
</template>
