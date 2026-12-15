<script setup>
import {computed, inject, provide, watch} from 'vue'
import {onBeforeRouteLeave, onBeforeRouteUpdate} from 'vue-router'
import {useLive} from '../composables/useLive'
import {useControls} from '../composables/useControls'
import {useControlHeader} from '../composables/useControlHeader.js'
import DeviceLink from '../components/DeviceLink.vue'
import MotionPad from '../components/MotionPad.vue'

const props=defineProps({locked:Boolean,takeover:Boolean})
defineEmits(['changed'])
const config=inject('config')
const live=useLive()
const {panel,ready,connection,warning,toggleControl}=live
// The live protocol reports active actions and pending stops, not certified
// base velocity. A takeover also requires a fresh visual confirmation.
const eligible=computed(()=>ready.value&&!panel.current.check_sit&&
  (!props.takeover||panel.current.state?.process_state===0))
watch(eligible,ok=>{if(props.takeover&&!ok)panel.consent=false})
const controls=useControls(live,config,{movementOnly:true})
provide('controls',controls)
useControlHeader(live,controls)
// The lease belongs to this surface. Background capture survives route changes.
onBeforeRouteLeave(()=>live.lock())
onBeforeRouteUpdate(()=>live.lock())
const {area,focusout,control}=controls
const inUse=defineModel('inUse')
watch(()=>!!panel.lease||!!panel.pending||!!panel.current.stop_pending,value=>inUse.value=value,{immediate:true})
</script>

<template>
<Teleport to="#pageActions" defer>
  <DeviceLink :locked="locked||inUse" @changed="live.poll();$emit('changed')"/>
</Teleport>
<section class="captureMotion" aria-label="移动控制">
  <div class="ws-heading"><h2>运动遥控</h2><span role="status">{{ connection }}</span></div>
  <label v-if="!panel.lease">
    <input type="checkbox" v-model="panel.consent" :disabled="!eligible||!!panel.pending">
    {{ takeover?'已确认设备静止、周围安全且无其他控制端':'已确认周围安全且无其他控制端' }}
  </label>
  <button class="motionAccess" :disabled="!!panel.pending||(!panel.lease&&(!eligible||!panel.consent))"
    @click="toggleControl()">{{ panel.lease?'锁定控制':'启用移动控制' }}</button>
  <div ref="area" tabindex="-1" @focusout="focusout">
    <MotionPad/>
  </div>
  <p class="motionNote" role="status">{{ warning || control.notice || (panel.current.check_sit?'请先在真机控制页退出坐姿。':'') }}</p>
</section>
</template>
