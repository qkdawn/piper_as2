<script setup>
import {inject,ref} from 'vue'
import CameraSplit from '../../shared/components/CameraSplit.vue'
import CameraPane from '../../shared/components/CameraPane.vue'
import {useDevice} from '../../communication/device'
import {SvgIcon} from '../../app/workspace'

const device=useDevice()
const standalone=inject('config').entry==='sensors'
const focus=ref(standalone?'cloud':'split')
function enlarge(pane){
  focus.value=focus.value==='split'?pane:'split'
}
</script>

<template>
  <CameraSplit id="captureStage" :data-main="focus" :split="focus==='split'"
       @keydown.esc="!standalone&&(focus='split')">
    <template #camera>
      <CameraPane v-if="!standalone" v-show="focus!=='cloud'" :connected="device.connected">
        <button class="enlarge" :title="focus==='camera'?'恢复上下布局':'放大前置相机'" @click="enlarge('camera')">
          <SvgIcon :name="focus==='camera'?'focus':'expand'"/>
        </button>
      </CameraPane>
    </template>
    <div v-show="focus!=='camera'" class="reconstruction">
      <slot/>
      <div v-if="!standalone" class="viewTools cloudExpand">
        <button class="enlarge" :title="focus==='cloud'?'恢复上下布局':'放大建图'" @click="enlarge('cloud')">
          <SvgIcon :name="focus==='cloud'?'focus':'expand'"/>
        </button>
      </div>
    </div>
  </CameraSplit>
</template>

<style scoped>
#captureStage{position:relative;background:#151e29}
.reconstruction{position:relative;min-height:0;overflow:hidden;container-type:size}
.cloudExpand{position:absolute;right:14px;top:14px}
.reconstruction:has(.cloudExpand) :deep(.cloudBar){right:52px}
</style>
