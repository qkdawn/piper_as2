<script setup>
import {inject, provide} from 'vue'
import DeviceLayout from '../components/DeviceLayout.vue'
import ControlPanel from '../components/ControlPanel.vue'
import Camera from '../components/Camera.vue'
import {useControls} from '../composables/useControls'

const {dashboard} = inject('config')
const path = location.pathname
if (path !== '/camera' && path !== '/pointcloud') provide('controls', useControls(null))
</script>

<template>
<DeviceLayout :dashboard="dashboard">
  <Camera v-if="path === '/camera'"/>
  <iframe v-else-if="path === '/pointcloud'" class="pointcloud-viewer" src="/pointcloud/viewer" title="机械狗实时点云"/>
  <ControlPanel v-else/>
</DeviceLayout>
</template>
