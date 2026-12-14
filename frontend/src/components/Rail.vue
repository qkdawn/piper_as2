<script setup>
import {paths} from '../workspace.js'

const props = defineProps({active:String, standalone:Boolean})
const dashboard = props.standalone ? 'http://127.0.0.1:8765' : ''
const data = props.standalone ? '/' : '/sensors/'
const groups = [
  ['', [['/', '工作台', paths.cards]]],
  ['机器人', [
    ['/real', '真机控制', 'M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1'],
    ['collect', '感知采集', paths.scan, data],
    ['map', '地图导航', paths.map, data+'?replay=latest#map'],
  ]],
  ['研发', [
    ['/simulation', '仿真实验', paths.lab],
    ['replay', '数据中心', paths.data, data+'?replay=latest#library'],
  ]],
]
</script>
<template>
  <aside class="rail">
    <a class="platform-logo" :href="dashboard+'/'" title="Unitree AS2" aria-label="Unitree AS2">
      <svg viewBox="0 0 40 40"><path d="M5 27V12L20 3l15 9v16l-15 9-9-5V17l9-5 9 5v8l-9 5"/></svg>Unitree AS2
    </a>
    <nav aria-label="平台导航">
      <template v-for="[label,items] in groups" :key="label">
        <span v-if="label">{{ label }}</span>
        <a v-for="[key,title,icon,url] in items" :key="key" :href="url || dashboard+key"
           :data-page="key" :title="title" :aria-label="title" :aria-current="active===key?'page':null">
          <svg aria-hidden="true" viewBox="0 0 24 24"><path :d="icon"/></svg>{{ title }}
        </a>
      </template>
    </nav>
    <a class="preferences" :href="dashboard+'/?settings'" title="系统设置" aria-label="系统设置">
      <svg aria-hidden="true" viewBox="0 0 24 24"><path :d="paths.settings"/></svg>系统设置
    </a>
  </aside>
</template>
