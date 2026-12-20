<script setup>
import ResourcePreview from '../../data/library/ResourcePreview.vue'
defineProps({maps:Array,pending:Boolean,error:String,collect:String})
function metadata(map){
  const date=map.created?.slice(0,10)
  const scale=map.resolution && Number((map.resolution*100).toFixed(2))+' cm/格'
  return [date,scale].filter(Boolean).join(' · ')
}
defineEmits(['select','retry'])
</script>

<template>
  <div class="picker">
    <div class="catalog">
      <div class="heading">
        <h2>选择导航地图</h2>
        <a :href="collect">采集建图</a>
      </div>
      <p v-if="pending" role="status">正在读取地图…</p>
      <p v-else-if="error&& !maps.length" role="alert">{{error}} <button @click="$emit('retry')">重试</button></p>
      <p v-else-if="!maps.length">还没有可用于真机导航的地图</p>
      <p v-else-if="error" role="alert">{{error}}</p>
      <p v-else>点击预览，不会自动加载到 AS2。</p>
      <div class="cards">
        <button v-for="m in maps" :key="m.id" type="button" @click="$emit('select',m.id)">
          <ResourcePreview class="thumb" base="/sensors/" :dimension="2" :item="{...m,type:'map'}"/>
          <strong>{{m.name||m.id}}</strong>
          <small><span>{{metadata(m)}}</span>预览 →</small>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.picker{overflow:auto;background:#f4f7fb;color:#172d49;padding:clamp(18px,3vh,36px) 5%}
.catalog{max-width:860px;margin:0 auto}
.heading,small{display:flex;align-items:center;justify-content:space-between;gap:8px}
h2{font-size:21px;margin:0}
a,small{color:#245bcc;text-decoration:none}
p,small span{color:#5a6f89}
p{margin:8px 0 22px}
.cards{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr))}
.cards button{display:grid;text-align:left;border:1px solid #dae3ef;border-radius:12px;overflow:hidden;background:white;color:inherit;cursor:pointer;padding:0;min-width:0;box-shadow:0 3px 10px #21376608}
.cards button:is(:hover,:focus-visible){border-color:#387bf0;box-shadow:0 4px 16px #2855a51c}
.thumb{height:clamp(124px,23vh,210px);display:grid;place-items:center;background:#e6edf6;overflow:hidden;pointer-events:none}
.thumb :deep(canvas){display:block;width:100%;height:100%}
.thumb :deep(canvas[hidden]){display:none}
strong{padding:14px 16px 6px;font-size:15px;overflow-wrap:anywhere}
small{padding:0 16px 14px;font-size:12px}
</style>
