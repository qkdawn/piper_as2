<script setup>
import {inject} from 'vue'
import MotionPad from './MotionPad.vue'
import ControlKey from './ControlKey.vue'
const {control, modeLocked, resetOnExit, changeMode, speedLocked, pick} = inject('controls')
const {poses} = inject('config')
</script>

<template>
<div class="drive-speed" id="drive-speed">
  <div class="mode-picker" role="group" aria-label="WASD 控制模式">
    <strong>WASD</strong>
    <div class="speed-options">
      <button type="button" id="mode-walk" :disabled="modeLocked" :aria-pressed="!control.poseMode" @click="changeMode(false)">{{ resetOnExit ? '复位后切回行走' : '行走' }}</button>
      <button type="button" id="mode-pose" :disabled="modeLocked" :aria-pressed="control.poseMode" @click="changeMode(true)">姿态</button>
    </div>
    <button type="button" id="mode-toggle" :disabled="modeLocked" @click="changeMode(!control.poseMode)" title="切换行走与姿态（V）" aria-keyshortcuts="V" aria-label="切换 WASD 模式"><kbd>V</kbd> 切换</button>
  </div>
  <div id="pose-picker" role="group" aria-label="姿态灵敏度" :hidden="!control.poseMode">
    <strong>灵敏度</strong>
    <div class="speed-options">
      <button v-for="(name, id) in {fine:'精细', normal:'标准', brisk:'灵敏'}" :key="id"
        type="button" :id="'pose-' + id" :disabled="speedLocked" :aria-pressed="control.pose === id"
        @click="pick('pose', id)">{{ name }}</button>
    </div>
    <span id="pose-limit" v-text="'每轴 ±' + (poses[control.pose].limit * 1.8 / Math.PI).toFixed(1) + '°'" aria-live="polite"></span>
  </div>
  <div id="pose-mapping" :hidden="!control.poseMode">
    <span><kbd>W</kbd> 抬头</span><span><kbd>S</kbd> 低头</span>
    <span><kbd>A</kbd> 左摆</span><span><kbd>D</kbd> 右摆</span>
  </div>
  <MotionPad speeds-only/>
</div>
<div id="action-groups" data-layout="grouped" :hidden="!control.grouped">
  <div class="action-group movement-group" role="group" aria-labelledby="move-title">
    <h3 id="move-title">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/></svg>
      <span id="direction-title">{{ control.poseMode ? '机身调节' : '移动与控制' }}</span>
    </h3>
    <MotionPad full/>
  </div>
  <div class="action-group stance-group" role="group" aria-labelledby="stance-title">
    <h3 id="stance-title">快捷动作</h3>
    <div class="action-grid paired">
      <ControlKey v-for="code in ('Digit1 Digit2 KeyN KeyM Digit3 Digit4').split(' ').filter(Boolean)" :key="code" :code="code"/>
    </div>
  </div>
  <details class="extra action-group">
    <summary>步态与机身调节</summary>
    <div class="action-grid paired">
      <ControlKey v-for="code in ('Digit6 Digit7 Digit8 Digit9 Digit0').split(' ').filter(Boolean)" :key="code" :code="code"/>
    </div>
    <div class="action-grid paired">
      <ControlKey v-for="code in ('KeyR Digit5').split(' ').filter(Boolean)" :key="code" :code="code"/>
    </div>
    <div class="action-group body-group" role="group" aria-labelledby="body-title">
      <h3 id="body-title">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h4m4 0h8M4 12h10m4 0h2M4 18h3m4 0h9"/><circle cx="10" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="9" cy="18" r="2"/></svg>
        机身调节
      </h3>
      <div class="action-grid paired">
      <ControlKey v-for="code in (control.poseMode ? '' : 'KeyQ KeyE KeyJ KeyL KeyU KeyO').split(' ').filter(Boolean)" :key="code" :code="code"/>
    </div>
    </div>
  </details>
</div>
</template>
