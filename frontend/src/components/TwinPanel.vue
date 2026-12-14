<script setup>
import {onBeforeUnmount, onMounted, ref, shallowReactive, useTemplateRef} from 'vue'
import {useEventListener} from '@vueuse/core'
import {body} from '../../../web/sensors/ui/twin.js'

const props = defineProps({
  physical: Boolean,
  previewJoints: Array,
  title: {type: String, default: '数字孪生'},
  mode: {type: String, default: '—'},
  angles: {type: String, default: '横滚 —　俯仰 —　偏航 —'},
  homeLabel: {type: String, default: '复位'},
})
const host = useTemplateRef('host')
const expanded = ref(false)
const ui = shallowReactive({message:'加载 AS2 模型…', view:0, markers:false, hasJoints:false})
let model
useEventListener(document, 'keydown', event => {
  if (event.key === 'Escape') expanded.value = false
})
onMounted(() => {
  try {
    model = body(host.value, ui, props)
  } catch {
    ui.message = props.physical ? 'WebGL 不可用，可查看右侧状态' : 'WebGL 暂不可用'
  }
})
onBeforeUnmount(() => model?.dispose())
defineExpose({update: (...args) => model?.update(...args)})
</script>

<template>
<div id="twin" :class="{expanded}">
  <div class="bar">
    <h2 id="poseTitle">{{title}}</h2>
    <div class="right">
      <button id="enlarge" :aria-pressed="expanded" @click="expanded=!expanded">{{ expanded ? '收起' : '放大' }}</button>
    </div>
  </div>
  <div id="robot" ref="host" class="plot" aria-label="AS2 三维关节模型">
    <span id="robotMsg">{{ui.message}}</span>
    <div class="indicators"><span id="mode">{{mode}}</span><span id="jointCount">{{ui.count}}</span></div>
    <div id="jointDetail">{{ui.detail}}</div>
  </div>
  <div class="views">
    <select id="viewpoint" aria-label="模型视角" :value="ui.view" @change="model?.preset($event.target.selectedIndex)">
      <option v-for="(label,i) in ['斜前方','正面','侧面','俯视','自由视角']" :key="label" :value="i" :hidden="i===4">{{label}}</option>
    </select>
    <button id="markers" :aria-pressed="ui.markers" :disabled="!ui.hasJoints" @click="model?.toggleMarkers()">关节点</button>
    <button id="homeView" @click="model?.preset(0)">{{homeLabel}}</button>
  </div>
  <div class="rpy" id="angles">{{angles}}</div>
</div>
</template>
