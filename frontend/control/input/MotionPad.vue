<script setup>
import {computed, inject, provide} from 'vue'
import ControlKey from './ControlKey.vue'
import CommandSpeed from '../drive/CommandSpeed.vue'
import {motionCodes, keyCap} from './motion.js'
import {deviceModes} from '../drive/useDeviceModes.js'

const props = defineProps({sim:Object})
const controls = props.sim ?? inject('controls')
provide('controls',controls)
const {control, device, keyButton, executeCommand} = controls
const codes = computed(()=>control.poseMode ? ['KeyZ','KeyJ','KeyC','KeyU','KeyL','KeyO','Space'] : motionCodes)
const modeNote = computed(()=>!device ? '设备未连接'
  : device.movementOnly ? '步态与速度在「运动控制」页设置' : device.feedback.value)
</script>

<template>
  <div class="motionPad" v-if="!control.poseMode || control.grouped">
    <div v-if="!control.poseMode&&(!sim||device)" class="motionModes">
      <div v-for="group in deviceModes" :key="group.field" class="motionMode" role="group" :aria-label="group.name">
        <span :title="sim&&group.field==='fsm_id'?'平面仿真中的步态为腿部动画，不验证攀爬能力':null">{{ group.name }}</span>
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

<style src="../../shared/styles/motion.css"></style>
