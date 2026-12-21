<script setup>
import {computed, inject, provide, watch} from 'vue'
import {onBeforeRouteLeave, onBeforeRouteUpdate} from 'vue-router'
import {useLive} from '../../control/drive/useLive'
import {useControls} from '../../control/drive/useControls'
import {useControlHeader} from '../../control/drive/useControlHeader.js'
import DeviceLink from '../../communication/DeviceLink.vue'
import MotionPad from '../../control/input/MotionPad.vue'

const props=defineProps({locked:Boolean,takeover:Boolean})
defineEmits(['changed'])
const config=inject('config')
const live=useLive()
const {panel,ready,warning,toggleControl}=live
// The live protocol reports active actions and pending stops, not certified
// base velocity. A takeover also requires a fresh visual confirmation.
const eligible=computed(()=>ready.value&&!panel.current.check_sit&&
  (!props.takeover||panel.current.state?.process_state===0))
watch(eligible,ok=>{if(props.takeover&&!ok)panel.consent=false})
const controls=useControls(live,config,{movementOnly:true})
provide('controls',controls)
useControlHeader(live,controls)
// The lease belongs to this surface. Background capture survives route changes.
// Vue Router treats a returned response object as a redirect.
async function releaseControl() {
  await live.lock()
}
onBeforeRouteLeave(releaseControl)
onBeforeRouteUpdate(releaseControl)
const {area,focusout,control}=controls
const inUse=defineModel('inUse')
watch(()=>!!panel.lease||!!panel.pending||!!panel.current.stop_pending,value=>inUse.value=value,{immediate:true})
</script>

<template>
<Teleport to="#pageActions" defer>
  <DeviceLink :locked="locked||inUse" @changed="live.poll();$emit('changed')"/>
</Teleport>
<section class="captureMotion" aria-label="移动控制">
  <div class="ws-heading">
    <h2>运动遥控</h2>
    <button class="motionAccess" :disabled="!!panel.pending||(!panel.lease&&(!eligible||!panel.consent))"
      @click="toggleControl()">{{ panel.pending?'授权中…':panel.lease?'锁定控制':'启用控制' }}</button>
  </div>
  <label v-if="!panel.lease">
    <input type="checkbox" v-model="panel.consent" :disabled="!eligible||!!panel.pending">
    {{ takeover?'已确认设备静止、周围安全且无其他控制端':'已确认周围安全且无其他控制端' }}
  </label>
  <div ref="area" role="group" aria-label="遥控按键" tabindex="-1" @focusout="focusout">
    <MotionPad/>
  </div>
  <p class="motionNote" role="status">{{ warning || control.notice || (panel.current.check_sit?'请在「运动控制」页退出坐姿。':'') }}</p>
</section>
</template>

<style scoped>
.captureMotion .ws-heading .motionAccess{width:auto;margin:0;min-height:32px;padding:0 12px;font-size:13px}
.captureMotion .motionAccess:enabled{background:var(--brand);border-color:var(--brand);color:white}
.captureMotion .motionAccess:enabled:hover{filter:brightness(.93)}
.captureMotion label{display:flex;align-items:center;gap:7px;margin:8px 0 12px;line-height:20px}
.captureMotion input{margin:0;width:15px;height:15px;accent-color:var(--brand)}
.captureMotion [tabindex="-1"]:focus{outline:none}
.captureMotion [tabindex="-1"]:focus-visible{outline:2px solid var(--brand);outline-offset:3px;border-radius:7px}
</style>
