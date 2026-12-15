<script setup>
import {inject, provide, watch} from 'vue'
import {onBeforeRouteLeave, onBeforeRouteUpdate} from 'vue-router'
import {useLive} from '../composables/useLive'
import {useControls} from '../composables/useControls'
import {useControlHeader} from '../composables/useControlHeader.js'
import MotionPad from '../components/MotionPad.vue'

const config=inject('config')
const live=useLive()
const {panel,ready,connection,warning,toggleControl}=live
const controls=useControls(live,config,{movementOnly:true})
provide('controls',controls)
useControlHeader(live,controls)
// The capture lives on Orin. Only the movement lease belongs to this page.
onBeforeRouteLeave(()=>live.lock())
onBeforeRouteUpdate(to=>{if(to.query.replay||to.hash.startsWith('#map'))live.lock()})
const {area,focusout,control}=controls
const inUse=defineModel('inUse')
watch(()=>!!panel.lease||!!panel.pending||!!panel.current.stop_pending,value=>inUse.value=value,{immediate:true})
</script>

<template>
<section class="captureMotion" aria-label="移动控制">
  <div class="ws-heading"><h2>移动控制</h2><span role="status">{{ connection }}</span></div>
  <label v-if="!panel.lease">
    <input type="checkbox" v-model="panel.consent" :disabled="!ready||!!panel.pending||panel.current.check_sit">
    已确认周围安全且无其他控制端
  </label>
  <button class="motionAccess" :disabled="!!panel.pending||(!panel.lease&&(!ready||!panel.consent||panel.current.check_sit))"
    @click="toggleControl()">{{ panel.lease?'锁定控制':'启用移动控制' }}</button>
  <div ref="area" tabindex="-1" @focusout="focusout">
    <MotionPad/>
  </div>
  <p role="status">{{ warning || control.notice || (panel.current.check_sit?'请先在真机控制页退出坐姿。':'') }}</p>
</section>
</template>
