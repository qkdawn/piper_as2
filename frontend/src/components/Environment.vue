<script setup>
import {computed, inject} from 'vue'
import {SvgIcon} from '../workspace'

const bench = inject('bench')
const site = computed(()=>bench.page==='map' && bench.active==='map')
const scene = computed(()=>site.value ? '现场栅格' : '室内实验场')
</script>

<template>
  <div class="envSwitch" aria-label="运行环境" role="group">
    <button v-for="(label,key) in {real:'真机',sim:'仿真'}" :key="key" :data-env="key" type="button"
      :aria-pressed="bench.env===key" :disabled="bench.env!==key && !!bench.blocked"
      :title="bench.env===key?'当前环境':bench.blocked || '切换到'+label" @click="bench.switchTo(key)">
      <SvgIcon :name="key==='real'?'dog':'lab'" :size="16"/>{{ label }}
    </button>
  </div>
  <div v-if="bench.active==='map' && bench.env==='sim'" class="sceneChoice">
    <SvgIcon name="map" :size="16"/>
    <select aria-label="导航场景" :title="scene" :value="site?'site':'lab'" @change="bench.open($event.target.value==='lab'?bench.links.lab:bench.links.plan)">
      <option value="lab">室内实验场</option>
      <option v-if="site" value="site">{{ scene }}</option>
      <option v-else value="choose">选择现场地图…</option>
    </select>
  </div>
  <span v-else-if="bench.page==='navigation'" class="sceneLabel">室内实验场</span>
</template>
