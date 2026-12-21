<script setup>
import {inject} from 'vue'
import ControlTools from './ControlTools.vue'
import ControlStatus from './ControlStatus.vue'
import DriveGroups from './DriveGroups.vue'
import Keyboard from '../input/Keyboard.vue'
defineProps({page:String})
const {control, area, focusout, keyButton, click} = inject('controls')
const stop = keyButton('Space')
</script>

<template>
<section v-show="!page||page==='body'" class="control-card actions-panel" :aria-label="control.live?'动作控制':undefined" :aria-labelledby="control.live?undefined:'control-heading'">
  <div v-if="!control.live" class="section-head">
    <h2 id="control-heading">Python 动作控制</h2>
    <ControlTools/>
  </div>
  <ControlStatus v-if="!control.live"/>
  <div class="device-controls" id="device-controls" ref="area" @focusout="focusout" :data-mode="control.poseMode ? 'pose' : 'walk'" tabindex="0" role="group" aria-label="AS2 键盘控制">
    <DriveGroups v-if="control.live" :body="page==='body'"/>
    <div v-if="!control.live" class="keyboard-toolbar" :hidden="control.grouped">
      <div class="keyboard-legend" aria-label="按键分类">
        <span class="translation">移动与转向</span>
        <span class="rotation">机身调节</span>
        <span class="workflow">姿态与步态</span>
        <span class="gripper">停止与阻尼</span>
      </div>
      <button class="stop-button" type="button" data-command="stop" :disabled="stop.disabled" @click="click(stop, $event)">停止移动</button>
    </div>
    <Keyboard v-if="!control.live"/>
  </div>
</section>
<p class="notice" id="notice" aria-live="polite">{{ control.notice }}</p>
</template>
