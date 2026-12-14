<script setup>
import {computed,defineAsyncComponent,ref,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {SvgIcon} from '/workspace.js'
import Library from '../../../web/sensors/ui/Library.vue'

const Capture=defineAsyncComponent(()=>import('../../../web/sensors/ui/Capture.vue'))
const Playback=defineAsyncComponent(()=>import('../../../web/sensors/ui/Playback.vue'))
const Mapping=defineAsyncComponent(()=>import('../../../web/sensors/ui/Mapping.vue'))
const route=useRoute(),router=useRouter()
const requested=computed(()=>[route.query.replay].flat().find(Boolean))
const map=computed(()=>route.hash==='#map'||route.hash.startsWith('#map/'))
const library=computed(()=>route.hash==='#library')
const recording=computed(()=>!!requested.value&&!map.value&&!library.value)
const opened=ref(false)
watch(recording,on=>{if(on)opened.value=true},{immediate:true})
const show=hash=>router.push({query:route.query,hash})
</script>

<template>
<Capture v-if="!requested"/>
<template v-else>
  <Teleport to="#pageActions" defer>
<div class="replayViews ws-switch" role="group" aria-label="数据中心视图">
  <button id="showLibrary" aria-controls="libraryPanel" :aria-pressed="library" @click="show('#library')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h6l2 2h10v12H3zM3 6V4h6l2 2h9v2"/></svg>资源列表</button>
  <button id="showRecording" aria-controls="recordingPanel" :aria-pressed="recording" @click="show('')"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4z"/></svg>录包回放</button>
  <button id="showMap" aria-controls="walkPanel" :aria-pressed="map" @click="show('#map')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m2 5 7-3 6 3 7-3v17l-7 3-6-3-7 3zM9 2v17m6-14v17"/></svg>真实地图</button>
</div>
<a id="collectData" href="./"><SvgIcon name="scan"/>进入采集</a>
  </Teleport>
  <Library :visible="library"/>
  <div id="recordingPanel" :hidden="!recording">
    <Playback v-if="opened" :requested="requested" :visible="recording"/>
  </div>
  <div id="walkPanel" :hidden="!map"><Mapping v-if="map" :hash="route.hash"/></div>
</template>
</template>
