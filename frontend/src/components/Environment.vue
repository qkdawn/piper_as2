<script setup>
import {computed, inject} from 'vue'
import {SvgIcon} from '../workspace'
import SceneChoice from '../simulation/SceneChoice.vue'

const bench = inject('bench')
const site = computed(()=>bench.page==='map' && bench.active==='map')
async function openScene(id,name){
  if(bench.blocked||bench.checkGridSwitch&&!await bench.checkGridSwitch('场景',name))return
  bench.requestedScene=id
  bench.requestedMapId=''
  bench.open(bench.links.lab)
}
</script>

<template>
  <div class="ws-switch envSwitch" aria-label="运行环境" role="group">
    <button v-for="(label,key) in {real:'真机',sim:'仿真'}" :key="key" :data-env="key" type="button"
      :aria-pressed="bench.env===key" :disabled="bench.env!==key && !!bench.blocked"
      :title="bench.env===key?'当前环境':bench.blocked || '切换到'+label" @click="bench.switchTo(key)">
      <SvgIcon :name="key==='real'?'dog':'lab'" :size="16"/>{{ label }}
    </button>
  </div>
  <SceneChoice v-if="site && bench.env==='sim'" site @pick="openScene"/>
  <div v-else-if="bench.page==='navigation'" id="simSceneChoice"></div>
</template>
