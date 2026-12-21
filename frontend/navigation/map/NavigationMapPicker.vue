<script setup>
import {ref} from 'vue'
import MapAlignment from '../../mapping/workspace/MapAlignment.vue'
import ResourcePreview from '../../data/library/ResourcePreview.vue'
const aligning=ref(null)
defineProps({maps:Array,pending:Boolean,error:String,collect:String})
function metadata(map){
  const date=map.created?.slice(0,10)
  const scale=map.resolution && Number((map.resolution*100).toFixed(2))+' cm/格'
  return [date,scale].filter(Boolean).join(' · ')
}
defineEmits(['select','retry','saved'])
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
      <div class="cards">
        <div v-for="m in maps" :key="m.id" class="card">
        <button type="button" @click="$emit('select',m.id)">
          <ResourcePreview aria-hidden="true" class="thumb" base="/sensors/" :dimension="2" :item="{...m,type:'map'}"/>
          <strong>{{m.name||m.id}}</strong>
          <small>{{metadata(m)}}</small>
        </button>
        <button v-if="m.mode!=='survey'&&m.hasGrid!==false&&/^[a-f0-9]{32}$/.test(m.id)" class="align" type="button" :aria-label="'转正 '+m.name" @click="aligning=m">地图转正</button>
        </div>
      </div>
      <MapAlignment v-if="aligning" :id="aligning.id" :copy-name="aligning.name||aligning.id" @close="aligning=null" @saved="aligning=null;$emit('saved',$event)"/>
    </div>
  </div>
</template>

<style scoped>
.card{position:relative;min-width:0}
.card>button:first-child{width:100%}
.card .align{position:absolute;top:8px;right:8px;font-size:13px;padding:5px 10px;color:#245bcc;border-radius:7px}
.picker{overflow:auto;background:#f4f7fb;color:#172d49;padding:clamp(18px,3vh,36px) 5%}
.catalog{max-width:860px;margin:0 auto}
.heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:18px}
h2{font-size:21px;margin:0}
a{color:#245bcc;text-decoration:none}
p,small{color:#5a6f89}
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
