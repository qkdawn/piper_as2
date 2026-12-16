<script setup>
import {computed, inject, ref, watch} from 'vue'

const {speeds, defaults, limits, setSpeeds, speedLocked} = inject('controls')
const axes = [
  {id:'vx', label:'前后', unit:'m/s', digits:2},
  {id:'vy', label:'横移', unit:'m/s', digits:2},
  {id:'yaw', label:'转向', unit:'°/s', digits:1},
]
const display = values => values.map((v,i)=>(i===2?v*180/Math.PI:v).toFixed(axes[i].digits))
const shown = computed(()=>display(speeds.value))
const maximum = display(limits).map(Number)
const draft = ref(null)
const invalid = computed(()=>draft.value?.findIndex((v,i)=>
  !Number.isFinite(v) || v<=0 || v>maximum[i] || Number(v.toFixed(axes[i].digits))!==v) ?? -1)

function edit(values) {
  draft.value = values && display(values).map(Number)
}
function apply() {
  if (!draft.value || invalid.value>=0 || speedLocked.value) return
  const [x,y,degrees] = draft.value
  // Editing a different axis must not round-trip 0.25 rad/s through 14.3°/s.
  const original = [defaults,speeds.value,limits].find(v=>Number(display(v)[2])===degrees)
  if (setSpeeds([x,y,original ? original[2] : degrees*Math.PI/180])) edit(null)
}
watch([speeds,speedLocked],()=>edit(null))
</script>

<template>
  <div class="motionRates" role="group" aria-label="指令速度" @keydown.esc="edit(null)">
    <span class="rateHeading" title="方向键 Move 指令设定值，不代表设备实测速度">指令速度</span>
    <button type="button" id="edit-speeds" :aria-expanded="!!draft" :disabled="speedLocked"
      title="设置指令速度" aria-label="设置指令速度" @click="edit(draft ? null : speeds)">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 6h4m4 0h10M3 12h11m4 0h3M3 18h6m4 0h8"/>
        <circle cx="9" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="11" cy="18" r="2"/>
      </svg>
    </button>
    <div class="speed-values" aria-live="polite">
      <div v-for="(axis,i) in axes" :key="axis.id">
        <span>{{ axis.label }}</span>
        <b :id="'drive-'+axis.id">{{ shown[i] }}</b> {{ axis.unit }}
      </div>
    </div>
    <template v-if="draft">
      <div class="speedInputs" @keydown.enter.prevent="apply">
        <input v-for="(axis,i) in axes" :key="axis.id" type="number" v-model.number="draft[i]"
          :aria-label="axis.label+'指令速度 '+axis.unit" :id="'set-'+axis.id" :aria-invalid="invalid===i"
          :min="10**-axis.digits" :step="10**-axis.digits" :max="maximum[i]" required>
      </div>
      <span v-if="invalid>=0" role="alert">{{ axes[invalid].label }}范围 {{ 10**-axes[invalid].digits }}–{{maximum[invalid]}} {{ axes[invalid].unit }}，最多 {{axes[invalid].digits}} 位小数</span>
      <div class="speedActions">
        <button type="button" @click="edit(defaults)">恢复默认</button>
        <button type="button" @click="edit(null)">取消</button>
        <button type="button" id="apply-speeds" :disabled="invalid>=0 || speedLocked" @click="apply">应用</button>
      </div>
    </template>
  </div>
</template>
