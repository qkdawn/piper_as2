<script setup>
defineProps({locked:Boolean,limit:Number,liveMapping:Boolean,cleanupOptions:Boolean})
const cleanPreview=defineModel('cleanPreview',{type:Boolean,default:true})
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
    <template v-if="liveMapping">
      <label for="buildMap">实时建图</label>
      <input id="buildMap" v-model="build" type="checkbox" role="switch" :disabled="locked">
      <template v-if="build&&cleanupOptions">
        <label for="cleanPreview" title="仅影响扫描中的预览，最终地图始终执行清理">实时清理动态点</label>
        <input id="cleanPreview" v-model="cleanPreview" type="checkbox" role="switch" :disabled="locked">
      </template>
    </template>
  </div>
</template>

<style scoped>
.captureOptions{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:12px;
  margin:12px 0;font-size:13px;color:var(--muted)}
.captureOptions label{margin:0;white-space:nowrap}
.captureOptions select{min-width:0;width:100%;height:32px;font-size:13px}
.captureOptions input{justify-self:end;margin:0;appearance:none;width:34px;height:20px;border:0;border-radius:12px;
  padding:3px;background:var(--muted);cursor:pointer}
.captureOptions input:checked{background:var(--brand)}
.captureOptions input::before{content:'';display:block;width:14px;height:14px;background:white;border-radius:50%}
.captureOptions input:checked::before{transform:translateX(14px)}
.captureOptions input:disabled{cursor:default;opacity:.6}
</style>
