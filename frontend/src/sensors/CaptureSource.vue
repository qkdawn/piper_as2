<script setup>
import {inject} from 'vue'
const bench=inject('bench')
defineProps({wired:Boolean,locked:Boolean})
</script>

<template>
  <div class="sourceField">
    <label for="captureSource">采集方式</label>
    <select id="captureSource" :value="wired?'onboard':'collect'" :disabled="locked"
            @change="bench.open(bench.links[$event.target.value])">
      <option value="collect">无线采集 · 机载 SLAM</option>
      <option value="onboard">机载录制 · 有线同步</option>
    </select>
  </div>
</template>

<style scoped>
.sourceField{display:flex;gap:12px;align-items:center;margin:12px 0}
.sourceField label{flex:none;font-size:13px;color:var(--muted)}
.sourceField #captureSource{min-width:0;flex:1;font-size:13px;height:32px}
</style>
