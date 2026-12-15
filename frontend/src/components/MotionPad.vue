<script setup>
import {computed, inject} from 'vue'
import ControlKey from './ControlKey.vue'
import {motionKeys, directions, speedProfiles} from '../services/motion'

const props = defineProps({sim:Object, speed:String, disabled:Boolean, full:Boolean, speedsOnly:Boolean})
const emit = defineEmits(['update:speed','stop'])
const live = inject('controls', null)
const profiles = inject('config', null)?.speeds || speedProfiles
const selected = computed(() => props.sim ? props.speed : live.control.speed)
const speed = computed(() => profiles[selected.value] || profiles.normal)
const codes = computed(() => live?.control.poseMode
  ? ['KeyQ','KeyJ','KeyE','KeyU','KeyL','KeyO','Space'] : [...motionKeys.map(k=>'Key'+k),'Space'])
function pick(id) {
  if (props.sim) emit('update:speed',id)
  else live.pick('speed',id)
}
</script>

<template>
  <div v-if="!full" :class="speedsOnly?'inlineRates':'motionRates'">
    <div class="speed-picker" role="group" aria-labelledby="speed-label">
      <span id="speed-label">
        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3.5 18a10 10 0 1 1 17 0H3.5ZM12 14l5-6"/><circle cx="12" cy="14" r="1.4"/></svg>
        遥控速度
      </span>
      <div class="speed-options">
        <button v-for="(name,id) in {fine:'精细',normal:'标准',brisk:'快速'}" :key="id"
          type="button" :id="'drive-'+id" :disabled="sim ? !!(sim.active?.value || sim.keys.size) : live.speedLocked.value"
          :aria-pressed="selected===id" @click="pick(id)">{{ name }}</button>
      </div>
    </div>
    <div class="speed-values" aria-live="polite" aria-label="指令速度">
      <span>前后 <b id="drive-vx">{{ speed[0].toFixed(2) }}</b> m/s</span>
      <span>横移 <b id="drive-vy">{{ speed[1].toFixed(2) }}</b> m/s</span>
      <span>转向 <b id="drive-yaw">{{ (speed[2]*180/Math.PI).toFixed(1) }}</b> °/s</span>
    </div>
  </div>
  <div v-if="sim" class="motionKeys pad" role="group" aria-label="移动与控制">
    <button v-for="k in motionKeys" :key="k" type="button" :data-key="k" :disabled="disabled"
      :aria-label="k+'：'+directions[k].label" :aria-pressed="sim.keys.has(k)" :class="{pressed:sim.keys.has(k)}"
      @pointerdown="sim.pointer" @lostpointercapture="sim.release(k)" @pointercancel="sim.release(k)"
      @contextmenu.prevent @keydown.enter.prevent="!$event.repeat && sim.press(k)"
      @keyup.enter="sim.release(k)" @blur="sim.release(k)">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="directions[k].path"/></svg>
      <kbd>{{ k }}</kbd><small>{{ directions[k].label }}</small>
    </button>
    <button id="brake" type="button" data-command="stop" @click="emit('stop')"><kbd>空格</kbd> 停止移动</button>
  </div>
  <div v-else-if="!speedsOnly" :class="full?'action-grid directions':'motionKeys'">
    <ControlKey v-for="code in codes" :key="code" :code="code"/>
  </div>
</template>

<style src="../styles/motion.css"></style>
