<script setup>
import {inject, provide, watch} from 'vue'
import {useLive} from '../composables/useLive'
import {useControls} from '../composables/useControls'
import ControlKey from '../components/ControlKey.vue'

const config=inject('config')
const live=useLive(config)
const {panel,ready,connection,warning,operate}=live
const controls=useControls(live,config,{movementOnly:true})
provide('controls',controls)
const {area,focusout,control}=controls
const inUse=defineModel('inUse')
watch(()=>!!panel.lease||!!panel.pending,value=>inUse.value=value,{immediate:true})
</script>

<template>
<section class="captureMotion" aria-label="移动控制">
  <div class="ws-heading"><h2>移动控制</h2><span role="status">{{ connection }}</span></div>
  <label v-if="!panel.lease">
    <input type="checkbox" v-model="panel.consent" :disabled="!ready||!!panel.pending||panel.current.check_sit">
    已确认周围安全且无其他控制端
  </label>
  <button class="motionAccess" :disabled="!!panel.pending||(!panel.lease&&(!ready||!panel.consent||panel.current.check_sit))"
    @click="operate('enable')">{{ panel.lease?'锁定控制':'启用移动控制' }}</button>
  <div class="motionKeys" ref="area" tabindex="-1" @focusout="focusout">
    <ControlKey v-for="code in ['KeyZ','KeyW','KeyC','KeyA','KeyS','KeyD','Space']" :key="code" :code="code"/>
  </div>
  <p role="status">{{ warning || control.notice || (panel.current.check_sit?'请先在真机控制页退出坐姿。':'') }}</p>
</section>
</template>
