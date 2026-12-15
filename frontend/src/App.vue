<script setup>
import {computed, defineAsyncComponent, inject, provide, reactive, ref, watch, watchEffect} from 'vue'
import {useRouter, useRoute} from 'vue-router'
import {useEventListener, useMediaQuery, useTitle} from '@vueuse/core'
import DeviceLink from './components/DeviceLink.vue'
import TaskStatus from './components/TaskStatus.vue'
import {sensorRequest, SvgIcon} from './workspace.js'
import Rail from './components/Rail.vue'
import base from './styles/sensors.css?url'
import nav from './styles/navigation.css?url'
import physics from './styles/physics.css?url'
import drive from './styles/drive.css?url'
import platform from './styles/platform.css?url'
import workspace from './styles/workspace.css?url'
import mapping from './styles/mapping.css?url'
import center from './styles/data-center.css?url'
import diagnostics from './styles/webrtc.css?url'
import sidebar from './styles/sidebar.css?url'
import as2 from './styles/as2.css?url'
import control from './styles/dashboard.css?url'

const Physics = defineAsyncComponent(() => import('./pages/Physics.vue'))
const router = useRouter()
const route = useRoute()
const standalone = inject('config').entry === 'sensors'
const page = computed(() => {
  if (route.name === 'data') {
    if (![route.query.replay].flat().some(Boolean)) return 'collect'
    return route.hash.startsWith('#map') ? 'map' : 'replay'
  }
  return route.name === 'navigation' && route.query.mode === 'mujoco' ? 'physics' : route.name
})
const titles = {diagnostics:'WebRTC 只读诊断', overview:'工作台', driving:'真机控制', navigation:'仿真实验', physics:'仿真实验',
  collect:'感知采集', map:'地图导航', replay:'数据中心', 'controls-page':'点云示例'}
const title = computed(() => titles[page.value])
useTitle(computed(() => title.value+' · Unitree AS2'))
const active = computed(() => route.name === 'data' ? page.value :
  ({diagnostics:'/real', overview:'/', driving:'/real'}[page.value] || '/simulation'))
const styles = computed(() => [
  ...(page.value === 'diagnostics' ? [sidebar,as2,diagnostics] : []),
  {diagnostics:control,navigation:nav, physics:base, driving:drive, 'controls-page':control}[page.value] || base,
  ...(page.value === 'physics' ? [physics] : []), platform, workspace,
  ...(route.name === 'data' ? [mapping, center] : []),
])

const compact = useMediaQuery('(max-width:820px)')
const preference = key => document.cookie.split('; ').includes('as2_'+key+'=1')
const layout = reactive({tasks:[], tasksVersion:0, detailTitle:'', storage:'', folded:false, immersive:false, hideRecent:preference('hideRecent')})
provide('layout', layout)
const choices = {fold:'默认折叠导航栏', hideRecent:'隐藏最近工作'}
function save(key, checked) {
  layout[key === 'fold' ? 'folded' : key] = checked
  document.cookie = 'as2_'+key+'='+Number(checked)+'; Max-Age=31536000; Path=/; SameSite=Strict'
}
const foldTitle = computed(() => layout.folded ? '展开导航' : '收起导航')
const focusTitle = computed(() => layout.immersive ? '退出沉浸模式' : '沉浸模式')
watch([compact, () => route.name], () => {
  layout.folded = compact.value || (page.value !== 'driving' && preference('fold'))
  layout.immersive = false
}, {immediate:true})
watchEffect(cleanup => {
  const classes = ['platform']
  if (route.name === 'data') {
    classes.push('sensors-page',page.value === 'collect' ? 'capture' : 'replay')
    if (page.value === 'map') classes.push('mapping')
  } else classes.push(page.value)
  if (layout.folded) classes.push('rail-folded')
  if (layout.immersive) classes.push('immersive')
  document.body.classList.add(...classes)
  cleanup(() => document.body.classList.remove(...classes))
})
const path = ref('')
const message = ref('')
async function storage(op) {
  try {
    await sensorRequest('/api/archive', {op,path:path.value})
    message.value = '已完成'
    layout.tasksVersion++
  } catch (e) { message.value = e.message }
}
const modal = ref()
const sample = ref(false)
const settings = computed(() => route.name === 'overview' && 'settings' in route.query)
watch([modal, settings], () => {
  if (settings.value) {
    path.value = layout.storage
    message.value = ''
    modal.value?.showModal()
  }
  else modal.value?.close()
}, {flush:'post'})
function close() {
  sample.value = false
  if (settings.value) router.replace('/')
}
useEventListener(document, 'keydown', event => {
  if (event.key !== 'Escape' || page.value === 'driving' || document.querySelector('dialog[open],#twin.expanded,.max-stage')) return
  if (compact.value && !layout.folded) layout.folded = true
  else layout.immersive = false
})
// Keep native downloads, modified clicks and links to independent tools intact.
useEventListener(document, 'click', event => {
  const link = event.target.closest('a[href]')
  if (!link || link.target || link.hasAttribute('download') || link.origin !== location.origin ||
      event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  if (compact.value && link.closest('.rail')) layout.folded = true
  if (link.classList.contains('sample-link')) {
    event.preventDefault()
    sample.value = true
    modal.value.showModal()
  } else if (!(link.hash && link.pathname === '/real') && router.getRoutes().some(r => r.path === link.pathname)) {
    event.preventDefault()
    router.push(link.pathname+link.search+link.hash)
  }
})
</script>

<template>
  <Teleport to="head">
    <link v-for="url in styles" :key="url" rel="stylesheet" :href="url">
  </Teleport>
  <Rail :active="active" :standalone="standalone"/>
  <div class="workspace">
    <header class="platform-head">
      <button v-if="page!=='driving'" id="ws-toggle" class="ws-tool" :title="foldTitle" :aria-label="foldTitle"
              :aria-expanded="!layout.folded" @click="layout.folded=!layout.folded"><SvgIcon name="fold" :size="18"/></button>
      <div v-if="layout.detailTitle" class="ws-trail">
        <button id="showLibrary" class="ws-tool" aria-label="返回数据中心" @click="router.push({query:route.query,hash:'#library'})"><SvgIcon name="back"/></button>
        <span class="ws-parent">{{ title }}</span><span class="ws-slash">/</span>
        <h1 :title="layout.detailTitle">{{ layout.detailTitle }}</h1>
      </div>
      <h1 v-else>{{ title }}</h1>
      <TaskStatus/>
      <DeviceLink v-if="page==='overview'"/>
      <div v-if="page==='navigation'" id="simActions"></div>
      <div v-if="route.name==='data'" id="pageActions"></div>
      <RouterLink v-if="page==='physics'||page==='controls-page'" class="primary-action" to="/simulation">返回仿真实验</RouterLink>
      <button v-if="page!=='driving'" id="ws-focus" class="ws-tool" :title="focusTitle" :aria-label="focusTitle"
              :aria-pressed="layout.immersive" @click="layout.immersive=!layout.immersive"><SvgIcon name="focus" :size="18"/></button>
    </header>
    <main class="main">
      <RouterView v-slot="{Component}">
        <Physics v-if="page==='physics'"/>
        <component v-else :is="Component" :key="route.name==='data' ? String(route.query.replay) : route.name"/>
      </RouterView>
    </main>
  </div>
  <dialog ref="modal" class="ws-modal" :class="settings?'preferences-modal':'sample-dialog'"
          :aria-label="settings?'系统设置':'点云示例'" @close="close">
    <div class="ws-heading">
      <h2>{{ settings?'系统设置':'点云示例' }}</h2>
      <button class="ws-tool" title="关闭" :aria-label="settings?'关闭':'关闭点云示例'" @click="modal.close()"><SvgIcon name="close" :size="18"/></button>
    </div>
    <template v-if="settings">
      <label v-for="(label,key) in choices" :key="key">{{ label }}
        <input type="checkbox" :checked="preference(key)" @change="save(key,$event.target.checked)">
      </label>
      <div>
        <h3>数据与存储</h3>
        <input v-model="path" :placeholder="layout.storage" aria-label="新资源存储目录">
        <button @click="storage('configure')">保存目录</button>
        <button @click="storage('clear')">清理缓存</button>
        <output>{{ message }}</output>
      </div>
    </template>
    <iframe v-else-if="sample" src="/pointcloud/viewer" title="静态示例点云"></iframe>
  </dialog>
</template>

<style>
#pageActions, #simActions { display:contents }
</style>
