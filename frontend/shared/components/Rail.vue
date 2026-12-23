<script setup>
import {inject,computed} from 'vue'
import {useRoute} from 'vue-router'
import {pageTitles, paths} from '../../app/workspace.js'

const props = defineProps({active:String, standalone:Boolean})
const dashboard = props.standalone ? 'http://127.0.0.1:8765' : ''
const bench = inject('bench')
const route=useRoute()
const overview=computed(()=>route.name==='overview')
const items = [
  ['operate', 'M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1'],
  ['collect', paths.scan],
  ['map', 'M6 7a2.5 2.5 0 1 0 0-5 2.5 2.5 0 1 0 0 5Zm0 0v8a4 4 0 1 0 8 0v-5a3 3 0 0 1 6 0v7m-3-3 3 3 3-3'],
  ['replay', paths.data],
  ['faces', 'M3 8V5a2 2 0 0 1 2-2h3m8 0h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3m8 0h3a2 2 0 0 0 2-2v-3M9 9v2m6-2v2m-6 4q3 3 6 0'],
  ['orin', paths.chip],
]
</script>
<template>
  <aside class="rail">
    <a class="platform-logo" :aria-current="overview?'page':null" :href="dashboard+'/?overview'" title="设备概览" aria-label="Unitree AS2">
      <svg viewBox="0 0 40 40"><path d="M5 27V12L20 3l15 9v16l-15 9-9-5V17l9-5 9 5v8l-9 5"/></svg>Unitree AS2
    </a>
    <nav aria-label="平台导航">
      <a v-for="[key,icon] in items" :key="key" :href="['orin','faces'].includes(key)&&bench.blocked?null:bench.links[key]"
           :aria-disabled="['orin','faces'].includes(key)&&!!bench.blocked||undefined"
           :target="standalone&&['orin','faces'].includes(key)?'_blank':undefined"
           :data-page="key" :title="pageTitles[key]" :aria-label="pageTitles[key]" :aria-current="!overview&&active===key?'page':null">
          <svg aria-hidden="true" viewBox="0 0 24 24"><path :d="icon"/></svg>{{ pageTitles[key] }}
        </a>
    </nav>
    <a class="preferences" :href="dashboard+'/?settings'" title="系统设置" aria-label="系统设置">
      <svg aria-hidden="true" viewBox="0 0 24 24"><path :d="paths.settings"/></svg>系统设置
    </a>
  </aside>
</template>
