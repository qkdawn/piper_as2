<script setup>
import {onBeforeUnmount, onMounted, ref, shallowReactive, useTemplateRef} from 'vue'
import {useEventListener} from '@vueuse/core'
import {SvgIcon} from '../workspace'
import {posture} from '../renderers/gait.js'
import {body} from '../renderers/twin.js'

const props = defineProps({
  physical: Boolean,
  title: {type: String, default: '数字孪生'},
  mode: {type: String, default: '—'},
  angles: {type: String, default: '横滚 —　俯仰 —　偏航 —'},
  homeLabel: {type: String, default: '复位'},
})
const emit=defineEmits(['target'])
const host = useTemplateRef('host')
const expanded = ref(false)
const ui = shallowReactive({message:'加载 AS2 模型…', view:0, markers:false, hasJoints:false})
let model
useEventListener(document, 'keydown', event => {
  if (event.key === 'Escape') expanded.value = false
})
onMounted(() => {
  try {
    const previewJoints = posture({truth:[0,0,0],motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
    model = body(host.value, ui, {physical:props.physical,previewJoints,onTarget:p=>emit('target',p)})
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
      <button id="enlarge" class="ws-tool" :aria-pressed="expanded" :aria-label="expanded?'收起模型':'放大模型'"
              :title="expanded?'收起模型 (Esc)':'放大模型'" @click="expanded=!expanded">
        <SvgIcon :name="expanded?'close':'expand'" :size="18"/>
      </button>
    </div>
  </div>
  <div id="robot" ref="host" class="plot" aria-label="AS2 三维关节模型">
    <span id="robotMsg" role="status">{{ui.message}}</span>
    <div class="indicators"><span id="mode">{{mode}}</span><span id="jointCount">{{ui.count}}</span></div>
    <div id="jointDetail">{{ui.detail}}</div>
  </div>
  <div class="views">
    <select id="viewpoint" aria-label="模型视角" :value="ui.view" @change="model?.preset($event.target.selectedIndex)">
      <option v-for="(label,i) in ['斜前方','正面','侧面','俯视','自由视角']" :key="label" :value="i" :hidden="i===4">{{label}}</option>
    </select>
    <button id="markers" :aria-pressed="ui.markers" :disabled="!ui.hasJoints" @click="model?.toggleMarkers()">关节点</button>
    <button id="homeView" @click="model?.preset(0)"><SvgIcon name="reset" :size="15"/>{{homeLabel}}</button>
  </div>
  <div class="rpy" id="angles">{{angles}}</div>
</div>
</template>

<style>
.platform #twin button#enlarge{pointer-events:auto;color:var(--ink);background:#ffffffdf;border:1px solid var(--edge);padding:0}
.platform #twin button#enlarge:hover{background:var(--tint);color:var(--brand)}
.platform #twin .views :is(button,select){font-size:13px;min-height:var(--control-height);padding:4px 10px}
#twin #homeView{display:inline-flex;align-items:center;gap:6px}
.platform #twin .views{gap:8px}
.platform #twin .indicators :is(#mode,#jointCount):not(:empty){font-weight:500;color:var(--muted)}
#twin #robotMsg:empty{display:none}
</style>
