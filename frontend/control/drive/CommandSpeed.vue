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
const custom = computed(()=>speeds.value.some((v,i)=>v!==defaults[i]))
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
  <div class="motionRates" role="group" aria-label="高级速度设置" @keydown.esc="edit(null)">
    <button type="button" id="edit-speeds" :aria-expanded="!!draft" :disabled="speedLocked"
      title="设置下一次手动移动的指令速度" @click="edit(draft ? null : speeds)">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5"/></svg>
      高级设置<span v-if="custom && !draft">已自定义</span>
    </button>
    <template v-if="draft">
      <div class="speed-values">
        <div v-for="(axis,i) in axes" :key="axis.id">
          <span>{{ axis.label }}</span>
          <b :id="'drive-'+axis.id">{{ shown[i] }}</b> {{ axis.unit }}
        </div>
      </div>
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
