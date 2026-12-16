<script setup>
import {computed, inject, provide} from 'vue'
import ControlKey from './ControlKey.vue'
import CommandSpeed from './CommandSpeed.vue'
import {motionCodes, keyCap} from '../services/motion.js'
import {deviceModes} from '../composables/useDeviceModes.js'

const props = defineProps({sim:Object})
const controls = props.sim ?? inject('controls')
provide('controls',controls)
const {control, device, keyButton, executeCommand} = controls
const codes = computed(()=>control.poseMode ? ['KeyQ','KeyJ','KeyE','KeyU','KeyL','KeyO','Space'] : motionCodes)
const modeNote = computed(()=>!device ? '运动步态与设备速度仅真机支持'
  : device.movementOnly ? '步态与设备速度请在操作页设置' : device.feedback.value)
</script>

<template>
  <div class="motionPad" v-if="!control.poseMode || control.grouped">
    <div v-if="!control.poseMode" class="motionModes">
      <div v-for="group in deviceModes" :key="group.field" class="motionMode" role="group" :aria-label="group.name">
        <span>{{ group.name }}</span>
        <div class="motionSegments">
          <button v-for="option in group.options" :key="option.code" type="button" :data-mode-command="option.command"
            :title="!device || device.movementOnly ? modeNote : group.sdk+' · '+keyCap(option.code)"
            :aria-keyshortcuts="device && !device.movementOnly ? keyCap(option.code) : null"
            :disabled="!device || keyButton(option.code).disabled"
            :aria-pressed="device?.selected.value[group.field]===option.value"
            @click="executeCommand(keyButton(option.code))">{{ option.label }}</button>
        </div>
      </div>
      <span class="motionReceipt" :class="{failed:device?.failed.value}" role="status">{{ modeNote }}</span>
    </div>
    <div class="motionKeys pad directions" v-if="control.grouped!==false" role="group"
      :aria-label="control.poseMode?'机身调节':'移动与控制'">
      <ControlKey v-for="code in codes" :key="code" :code="code" :id="code==='Space'?'brake':null"/>
    </div>
    <CommandSpeed v-if="!control.poseMode"/>
  </div>
</template>

<style src="../styles/motion.css"></style>
