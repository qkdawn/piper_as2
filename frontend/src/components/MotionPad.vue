<script setup>
import {computed, inject, provide} from 'vue'
import ControlKey from './ControlKey.vue'
import {motionCodes, speedProfiles} from '../services/motion.js'

const props = defineProps({sim:Object})
const controls = props.sim ?? inject('controls')
provide('controls',controls)
const {control,speedLocked,pick,profiles=speedProfiles} = controls
const speed = computed(()=>profiles[control.speed] || profiles.normal)
const codes = computed(()=>control.poseMode ? ['KeyQ','KeyJ','KeyE','KeyU','KeyL','KeyO','Space'] : motionCodes)
</script>

<template>
  <div class="motionPad" v-if="!control.poseMode || control.grouped">
    <div class="motionKeys pad directions" v-if="control.grouped!==false" role="group"
      :aria-label="control.poseMode?'机身调节':'移动与控制'">
      <ControlKey v-for="code in codes" :key="code" :code="code" :id="code==='Space'?'brake':null"/>
    </div>
    <div v-if="!control.poseMode" class="motionRates">
      <div class="speed-options" role="group" aria-label="遥控速度">
        <button v-for="(name,id) in {fine:'精细',normal:'标准',brisk:'快速'}" :key="id"
          type="button" :id="'drive-'+id" :disabled="speedLocked"
          :aria-pressed="control.speed===id" @click="pick('speed',id)">{{ name }}</button>
      </div>
      <div class="speed-values" aria-live="polite" aria-label="指令速度">
        <span>前后 <b id="drive-vx">{{ speed[0].toFixed(2) }}</b> m/s</span>
        <span>横移 <b id="drive-vy">{{ speed[1].toFixed(2) }}</b> m/s</span>
        <span>转向 <b id="drive-yaw">{{ (speed[2]*180/Math.PI).toFixed(1) }}</b> °/s</span>
      </div>
    </div>
  </div>
</template>

<style src="../styles/motion.css"></style>
