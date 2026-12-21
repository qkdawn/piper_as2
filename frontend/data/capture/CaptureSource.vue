<script setup>
defineProps({locked:Boolean,limit:Number})
const build=defineModel('build',{type:Boolean,default:true})
const duration=defineModel('duration',{type:Number,default:0})
</script>

<template>
  <div class="captureOptions">
    <label for="captureDuration">采集时长</label>
    <select id="captureDuration" v-model.number="duration" :disabled="locked">
      <option :value="0">手动结束{{ limit?'（最长 '+limit+' 秒）':'' }}</option>
      <option v-for="n in [15,30,60,120].filter(n=>!limit||n<=limit)" :key="n" :value="n">
        {{ n<60?n+' 秒':n/60+' 分钟' }}
      </option>
    </select>
    <label for="buildAfter">采集后建图</label>
    <input id="buildAfter" v-model="build" type="checkbox" role="switch" :disabled="locked">
  </div>
</template>

<style scoped>
.captureOptions{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:12px;
  margin:12px 0;font-size:13px;color:var(--muted)}
.captureOptions label{margin:0;white-space:nowrap}
.captureOptions select{min-width:0;width:100%;height:32px;font-size:13px}
#buildAfter{justify-self:end;margin:0;appearance:none;width:34px;height:20px;border:0;border-radius:12px;
  padding:3px;background:var(--muted);cursor:pointer}
#buildAfter:checked{background:var(--brand)}
#buildAfter::before{content:'';display:block;width:14px;height:14px;background:white;border-radius:50%}
#buildAfter:checked::before{transform:translateX(14px)}
#buildAfter:disabled{cursor:default;opacity:.6}
</style>
