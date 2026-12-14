<script setup>
import {computed, inject} from 'vue'
import ControlKey from './ControlKey.vue'
const {control, modeLocked, resetOnExit, changeMode, speedLocked, pick} = inject('controls')
const {poses, speeds} = inject('config')
const speed = computed(() => speeds[control.speed])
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
  <div class="speed-picker" role="group" aria-labelledby="speed-label">
    <span id="speed-label">
      <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3.5 18a10 10 0 1 1 17 0H3.5ZM12 14l5-6"/><circle cx="12" cy="14" r="1.4"/></svg>
      遥控速度
    </span>
    <div class="speed-options">
      <button v-for="(name, id) in {fine:'精细', normal:'标准', brisk:'快速'}" :key="id"
        type="button" :id="'drive-' + id" :disabled="speedLocked" :aria-pressed="control.speed === id"
        @click="pick('speed', id)">{{ name }}</button>
    </div>
  </div>
  <div class="speed-values" aria-live="polite" aria-label="指令速度">
    <span>前后 <b id="drive-vx" v-text="speed[0].toFixed(2)"></b> m/s</span>
    <span>横移 <b id="drive-vy" v-text="speed[1].toFixed(2)"></b> m/s</span>
    <span>转向 <b id="drive-yaw" v-text="(speed[2] * 180 / Math.PI).toFixed(1)"></b> °/s</span>
  </div>
</div>
<div id="action-groups" data-layout="grouped" :hidden="!control.grouped">
  <div class="action-group movement-group" role="group" aria-labelledby="move-title">
    <h3 id="move-title">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/></svg>
      <span id="direction-title">{{ control.poseMode ? '机身调节' : '移动与控制' }}</span>
    </h3>
    <div class="action-grid directions">
      <ControlKey v-for="code in (control.poseMode ? 'KeyQ KeyJ KeyE KeyU KeyL KeyO Space' : 'KeyZ KeyW KeyC KeyA KeyS KeyD Space').split(' ').filter(Boolean)" :key="code" :code="code"/>
    </div>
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
