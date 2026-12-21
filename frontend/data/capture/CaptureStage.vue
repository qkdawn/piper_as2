<script setup>
import {inject} from 'vue'
import ViewDeck from '../../shared/components/ViewDeck.vue'
import CameraPane from '../../shared/components/CameraPane.vue'
import {useDevice} from '../../communication/device'

const device=useDevice()
const standalone=inject('config').entry==='sensors'
const views=[{id:'camera',label:'前置相机'},{id:'cloud',label:'建图点云'}]
</script>

<template>
  <div v-if="standalone" id="captureStage" class="reconstruction">
    <slot :visible="true"/>
  </div>
  <ViewDeck v-else id="captureStage" storage-key="capture" hide-close-button :views="views" default-layout="vertical" toolbar="#pageActions">
    <template #camera="{visible}">
      <CameraPane bare :connected="device.connected&&visible"/>
    </template>
    <template #cloud-tools><div id="capture-cloud-tools"></div></template>
    <template #cloud="{visible}">
      <div class="reconstruction"><slot :visible="visible" toolbar="#capture-cloud-tools"/></div>
    </template>
  </ViewDeck>
</template>

<style scoped>
.reconstruction{position:relative;width:100%;height:100%;min-height:0;overflow:hidden;container-type:size}
#capture-cloud-tools{display:contents}
</style>
