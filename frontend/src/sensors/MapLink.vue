<script setup>
import {computed} from 'vue'
import {SvgIcon} from '../workspace.js'

const {item}=defineProps({item:Object})
defineEmits(['show'])
const bag=computed(()=>item.type==='bag')
const reason=computed(()=>bag.value?item.mappingReason:item.planReason||
  (item.hasGrid===false||item.mode==='pcd'?'缺少导航栅格，三维点云不能直接规划路径':
    item.plannable===false?'当前地图不支持路径规划':''))
</script>

<template>
  <span class="mapLinkReason" v-if="reason">{{ reason }}</span>
  <button v-else class="mapLink" @click="$emit('show',(bag?'#map/offline/':'#map/plan/')+item.id)">
    <SvgIcon :name="bag?'map':'trail'"/>{{ bag?'离线建图':'离线路径规划' }}
  </button>
</template>
