<script setup>
import {computed,ref} from 'vue'
import {ArrowLeft,Check,MapPin,Plus,Search,Trash2,LocateFixed,Route} from '@lucide/vue'
import Button from '../../shared/ui/Button.vue'

const props=defineProps({points:Array,routes:Array,disabled:Boolean,patrol:Boolean,contains:Function})
const emit=defineEmits(['save','trash','use','pick','clear'])
const query=ref(''),draft=ref(null),deleting=ref(false)
const filtered=computed(()=>props.points.filter(p=>p.name.toLowerCase().includes(query.value.trim().toLowerCase())))
const used=computed(()=>draft.value?.id?props.routes.filter(r=>r.stops.some(s=>s.pointId===draft.value.id)):[])
const original=computed(()=>props.points.find(p=>p.id===draft.value?.id))
const validPosition=p=>Number.isFinite(p.x)&&Number.isFinite(p.y)
const outside=computed(()=>draft.value&&validPosition(draft.value)&&props.contains&&!props.contains([draft.value.x,draft.value.y]))
const valid=computed(()=>{
 const p=draft.value
 return p&&p.name.trim()&&validPosition(p)&&!outside.value&&
   (p.yaw===null||Number.isFinite(p.yaw)&&Math.abs(p.yaw)<=180)
})
const displayed=computed(()=>draft.value?(validPosition(draft.value)?[draft.value]:[]):filtered.value)
const markers=computed(()=>displayed.value.map(p=>[p.x,p.y,Number.isFinite(p.yaw)?p.yaw:null]))
function close(){
 draft.value=null
 deleting.value=false
 emit('clear')
}
function edit(point){
 if(props.disabled||draft.value)return
 emit('clear')
 draft.value=point?{id:point.id,name:point.name,x:point.x,y:point.y,yaw:point.yaw??null}:{name:'',x:'',y:'',yaw:null}
 emit('pick')
}
function pick(x,y,yaw,dismiss){
 if(props.disabled||deleting.value)return
 if(draft.value?.id&&yaw==null){dismiss();return}
 if(!draft.value)edit()
 Object.assign(draft.value,{x,y})
 if(yaw!=null)draft.value.yaw=yaw
}
function select(i){
 if(!draft.value&&filtered.value[i])edit(filtered.value[i])
}
function move(i,patch){
 if(props.disabled||deleting.value)return
 select(i)
 if(draft.value)Object.assign(draft.value,patch)
}
function saved(){query.value='';close()}
defineExpose({markers,select,pick,move,saved,placing:computed(()=>!!draft.value&&!draft.value.id&&!validPosition(draft.value)),editing:computed(()=>!!draft.value)})
</script>
<template>
 <div class="pointLibrary">
  <template v-if="!draft">
   <div class="tools">
    <label><Search/><input v-model="query" type="search" placeholder="搜索点位" aria-label="搜索点位"/></label>
    <Button size="icon" aria-label="新建点位" title="新建点位" :disabled="disabled" @click="edit()"><Plus/></Button>
   </div>
   <p v-if="!filtered.length">{{query?'未找到点位':'暂无点位'}}</p>
   <div v-for="(p,i) in filtered" :key="p.id" class="entry">
    <button class="point" :disabled="disabled" :title="p.name" @click="edit(p)">
     <span>{{i+1}}</span><b>{{p.name}}</b>
    </button>
    <Button size="icon-sm" variant="ghost" :disabled="disabled" :title="patrol?'添加到巡检':'设为目标'"
      :aria-label="(patrol?'添加到巡检：':'设为目标：')+p.name" @click="emit('use',p.id)">
     <Plus v-if="patrol"/><LocateFixed v-else/>
    </Button>
   </div>
  </template>
  <form v-else @submit.prevent="valid&&!disabled&&!deleting&&emit('save',{...draft,name:draft.name.trim()})">
   <div class="tools">
    <Button variant="ghost" size="icon-sm" type="button" aria-label="返回点位库" :disabled="disabled" @click="close"><ArrowLeft/></Button>
    <strong>{{draft.id?'编辑点位':'新建点位'}}</strong>
   </div>
   <fieldset :disabled="disabled||deleting">
    <label>名称<input v-model="draft.name" maxlength="40" placeholder="点位名称" required/></label>
    <div class="coords">
     <label v-for="axis in ['x','y']" :key="axis">{{axis.toUpperCase()}} (m)
      <input v-model.number="draft[axis]" type="number" step="any" required placeholder="—"/>
     </label>
    </div>
    <p v-if="!validPosition(draft)"><MapPin/>在地图上选点</p>
    <p v-else-if="outside" role="alert">点位超出地图范围</p>
    <div class="angles">
     <button type="button" :aria-pressed="draft.yaw===null" @click="draft.yaw=null">自由朝向</button>
     <button type="button" :aria-pressed="draft.yaw!==null" @click="draft.yaw??=0">指定朝向</button>
    </div>
    <label v-if="draft.yaw!==null">角度 (°)<input type="number" min="-180" max="180" step="any" v-model.number="draft.yaw" required/></label>
   </fieldset>
   <p v-if="used.length" class="references"><Route/>更新将影响{{used.map(r=>'「'+r.name+'」').join('、')}}</p>
   <template v-if="deleting">
    <p>将「{{original?.name}}」移入回收站？</p>
    <div class="actions">
     <Button type="button" variant="ghost" :disabled="disabled" @click="deleting=false">取消</Button>
     <Button type="button" variant="destructive" :disabled="disabled" @click="emit('trash',draft.id)">移入回收站</Button>
    </div>
   </template>
   <div v-else class="actions">
    <Button v-if="draft.id" type="button" variant="ghost" size="icon-sm" class="trash" aria-label="删除点位"
      :disabled="disabled||!!used.length" :title="used.length?'请先从引用路线中移除此点':'删除点位'" @click="deleting=true"><Trash2/></Button>
    <Button type="button" variant="ghost" :disabled="disabled" @click="close">取消</Button>
    <Button type="submit" :disabled="disabled||!valid"><Check/>保存</Button>
   </div>
  </form>
 </div>
</template>
<style scoped>
.pointLibrary{font-size:15px;min-width:0}
.tools,.entry,.actions,.coords,.tools label,.point,p{display:flex;align-items:center;gap:10px}
.tools{margin-bottom:14px}
.tools strong{font-size:17px}
.tools label:focus-within{outline:2px solid var(--accent)}
.tools label{flex:1;min-width:0;background:var(--field);border-radius:8px;padding:0 10px}
.pointLibrary .tools input[type=search]{border:0;background:transparent;padding:0;box-shadow:none}
.pointLibrary svg{width:17px;height:17px;flex:none}
.entry{padding:5px 6px;border-radius:9px}
.entry:hover{background:var(--field)}
.entry button,.pointLibrary button[aria-pressed]{color:var(--ink);background:transparent;border:0;cursor:pointer}
.point{min-width:0;flex:1;min-height:38px;text-align:left;padding:0 4px}
.point span{width:26px;line-height:26px;flex:none;text-align:center;border-radius:50%;background:var(--tint);color:var(--accent);font-size:14px}
.point b{font-weight:500;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.entry button:last-child{color:var(--accent)}
fieldset{border:0;min-width:0;padding:0;margin:0;display:grid;gap:18px}
fieldset label{display:grid;gap:7px;min-width:0;flex:1;color:var(--muted)}
.pointLibrary input{width:100%;min-width:0;height:38px;font-size:15px;font-variant-numeric:tabular-nums}
.angles{display:grid;grid-template-columns:1fr 1fr;padding:4px;background:var(--surface);border-radius:9px}
.angles button{height:34px;border-radius:6px;font-size:14px}
.pointLibrary .angles button[aria-pressed=true]{background:var(--field);color:var(--accent)}
p{color:var(--muted);font-size:14px;overflow-wrap:anywhere}
p[role=alert],.references{color:var(--warning)}
.actions{justify-content:flex-end;margin-top:22px}
.trash{color:var(--danger);margin-right:auto}
</style>
