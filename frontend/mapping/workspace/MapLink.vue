<script setup>
import {computed,inject} from 'vue'
import {patrolMap,patrolGrid} from '../../app/workspaceRoutes.js'
import {SvgIcon} from '../../app/workspace.js'

const {item}=defineProps({item:Object})
const bench=inject('bench')
const reason=computed(()=>item.planReason||
  (item.hasGrid===false||item.mode==='pcd'?'缺少导航栅格，无法规划':
    item.plannable===false?'地图不支持规划':''))
function openScene(){
  bench.requestedScene=item.sceneId
  bench.requestedMapId=item.version
  bench.open(bench.links.lab)
}
</script>

<template>
  <span class="mapLinkReason" v-if="reason">{{ reason }}</span>
  <button v-else-if="item.mode==='slam'" class="mapLink" @click="openScene"><SvgIcon name="trail"/>在仿真导航中打开</button>
  <a v-else-if="patrolGrid(item)"
     class="mapLink" :href="patrolMap(bench.links,item.id)"><SvgIcon name="trail"/>在机载巡检中打开</a>
</template>
