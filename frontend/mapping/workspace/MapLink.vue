<script setup>
import {computed,inject} from 'vue'
import {patrolMap,patrolGrid} from '../../app/workspaceRoutes.js'
import {SvgIcon} from '../../app/workspace.js'

const {item}=defineProps({item:Object})
defineEmits(['show'])
const bench=inject('bench')
const bag=computed(()=>item.type==='bag'||item.type==='sim')
const reason=computed(()=>bag.value?item.mappingReason:item.planReason||
  (item.hasGrid===false||item.mode==='pcd'?'缺少导航栅格，三维点云不能直接规划路径':
    item.plannable===false?'当前地图不支持路径规划':''))
function openScene(){
  bench.requestedScene=item.sceneId
  bench.requestedMapId=item.version
  bench.open(bench.links.lab)
}
</script>

<template>
  <span class="mapLinkReason" v-if="reason">{{ reason }}</span>
  <button v-else-if="item.mode==='slam'" class="mapLink" @click="openScene"><SvgIcon name="trail"/>在仿真导航中打开</button>
  <RouterLink v-else-if="item.type==='sim'" class="mapLink"
    :to="{query:{replay:'latest',env:'sim'},hash:'#map/offline/'+item.id}"><SvgIcon name="map"/>离线建图</RouterLink>
  <button v-else-if="bag" class="mapLink" @click="$emit('show','#map/offline/'+item.id)">
    <SvgIcon name="map"/>离线建图
  </button>
  <a v-else-if="patrolGrid(item)"
     class="mapLink" :href="patrolMap(bench.links,item.id)"><SvgIcon name="trail"/>在机载巡检中打开</a>
</template>
