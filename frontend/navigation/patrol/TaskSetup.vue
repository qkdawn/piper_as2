<script setup>
import {MapPin,Route,Pencil,ChevronRight} from '@lucide/vue'
import Button from '../../shared/ui/Button.vue'
import PatrolStops from './PatrolStops.vue'
import {maxLoops} from './patrol.js'
defineProps({patrol:Boolean,locked:Boolean,points:Array,names:Array,onboard:Boolean,routeName:String,canBrowse:Boolean})
const emit=defineEmits(['mode','browse','editRoute','orient','edit','change'])
const selected=defineModel('selected')
const loops=defineModel('loops')
</script>

<template>
  <div class="navSetup">
    <div class="taskModes" role="group" aria-label="导航任务类型">
      <Button size="sm" variant="ghost" id="singleMode" :disabled="locked" :aria-pressed="!patrol" @click="emit('mode',false)"><MapPin/>单点导航</Button>
      <Button size="sm" variant="ghost" id="patrolMode" :disabled="locked" :aria-pressed="patrol" @click="emit('mode',true)"><Route/>多点巡检</Button>
    </div>
    <div v-if="patrol" class="routeTitle">
      <button id="savedRoute" type="button" :disabled="locked||!canBrowse" @click="emit('browse','路线')"
              :aria-label="'巡检路线，'+(routeName||'临时路线')+'，'+points.length+' 站'">
        <b>{{routeName||(points.length?'临时路线':'选择路线')}}</b><span v-if="points.length">{{points.length}} 站</span><ChevronRight/>
      </button>
      <Button size="icon-sm" v-if="points.length" variant="ghost" aria-label="编辑当前路线" title="编辑当前路线" :disabled="locked" @click="emit('editRoute')"><Pencil/></Button>
    </div>
    <slot/>
    <div v-if="!points.length" class="patrolEditor emptyTask">
      <Button v-if="patrol" variant="ghost" :disabled="locked" @click="emit('editRoute')"><Route/>临时巡检</Button>
      <Button v-else-if="canBrowse" variant="ghost" :disabled="locked" @click="emit('browse','点位')"><MapPin/>选择点位</Button>
    </div>
    <PatrolStops v-else v-model:selected="selected" :points="points" :single="!patrol" :readonly="patrol"
      :names="names" :coordinates="onboard" :required-single="!onboard" :locked="locked"
      @change="emit('change',$event)" @edit="(i,k,v)=>emit('edit',i,k,v)" @orient="emit('orient')"/>
      <div v-if="patrol" class="navCycles">
        <label for="patrolLoops">巡检圈数</label>
        <div>
          <Button size="icon-sm" variant="ghost" aria-label="减少圈数" :disabled="locked||loops<=1" @click="loops--">−</Button>
          <input v-if="onboard" id="patrolLoops" type="number" min="1" step="1" :disabled="locked" v-model.number="loops">
          <input v-else id="patrolLoops" type="number" min="1" :max="maxLoops" :value="loops" readonly>
          <Button size="icon-sm" variant="ghost" aria-label="增加圈数" :disabled="locked||!onboard&&loops>=maxLoops" @click="loops++">+</Button>
        </div>
      </div>
  </div>
</template>
<style scoped>
.emptyTask{display:grid;place-items:center}
.navigationPanel .taskModes{background:var(--field);border:1px solid var(--edge);gap:3px}
.navigationPanel .taskModes button[aria-pressed=true]{color:var(--accent);background:var(--panel)}
.navigationPanel .navCycles>div{background:var(--field);border-radius:9px}
</style>
