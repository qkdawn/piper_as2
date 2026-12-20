<script setup>
import {computed} from 'vue'
import {kind} from '../library/library.js'
import PatrolTrack from './PatrolTrack.vue'
import ResourceFacts from '../library/ResourceFacts.vue'
import ResourcePreview from '../library/ResourcePreview.vue'
import {SvgIcon} from '../../app/workspace.js'

const {item,items}=defineProps({item:Object,items:Array})
defineEmits(['select'])
const map=computed(()=>items.find(r=>r.type==='map'&&!r.deleted&&item.related?.includes(r.id)))
const raw=computed(()=>items.find(r=>!r.deleted&&r.id===item.source))
</script>

<template>
  <div id="localReview" class="activityReview">
    <div class="reviewTools">
      <b>{{ kind(item) }}</b><span class="historySource">运行摘要 · 只读</span>
      <button v-if="raw&&(map||item.track?.length)" class="mapLink" @click="$emit('select',raw.id)"><SvgIcon name="play"/>查看原始记录</button>
      <button v-if="map" class="mapLink" @click="$emit('select',map.id)"><SvgIcon name="map"/>查看地图</button>
    </div>
    <div id="activityStage">
      <PatrolTrack v-if="item.track?.length" :points="item.track" trace/>
      <ResourcePreview v-else-if="map" :item="map" interactive class="mapReview"/>
      <div v-else class="noActivityTrack">
        <SvgIcon name="clock" :size="36"/><h2>未记录定位轨迹</h2>
        <p v-if="item.message" role="status">{{ item.message }}</p>
        <button v-if="raw" @click="$emit('select',raw.id)">查看原始记录</button>
      </div>
    </div>
    <aside><h2>运行详情</h2><ResourceFacts :item="item" :items="items" @select="$emit('select',$event)"/></aside>
  </div>
</template>
