<script setup>
import {computed, defineAsyncComponent, inject, provide, reactive, ref, shallowRef, watch, watchEffect} from 'vue'
import {useRouter, useRoute} from 'vue-router'
import {useElementSize, useEventListener, useMediaQuery, useTitle} from '@vueuse/core'
import {workspaceLinks, workspaceRoute} from './services/workspaceRoutes'
import {useDevice} from './stores/device'
import Environment from './components/Environment.vue'
import LiveStop from './components/LiveStop.vue'
import DeviceLink from './components/DeviceLink.vue'
import TaskStatus from './components/TaskStatus.vue'
import {mapMode, sensorRequest, SvgIcon} from './workspace.js'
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
const current = computed(() => workspaceRoute(route))
const page = computed(() => current.value.page)
const active = computed(() => current.value.active)
const titles = {diagnostics:'WebRTC 只读诊断',overview:'设备概览',physics:'物理实验','controls-page':'点云示例',
  operate:'操作',collect:'采集建图',map:'导航巡检',replay:'数据'}
const title = computed(() => ['diagnostics','overview','physics','controls-page'].includes(page.value)
  ? titles[page.value] : titles[active.value])
useTitle(computed(() => title.value+' · Unitree AS2'))
const device = useDevice()
const controlHeader = shallowRef(null)
provide('controlHeader',controlHeader)
const top = ref()
const {height:barHeight} = useElementSize(top,undefined,{box:'border-box'})
const blocked = computed(() => {
  const live = controlHeader.value?.live
  if (live?.panel.pending || device.panel.pending || live?.stopping) return '请等待设备响应'
  if (live?.panel.lease) return '请先停止并锁定控制'
  return ''
})
const site = ref(false)
watch(current, ({active, page, env}) => {
  if (active==='map' && env==='sim') site.value=page==='map'
}, {immediate:true})
const bench = reactive({
  navigationQuery:computed(()=>route.fullPath.split('#')[0].split('?')[1]||''),
  page,active,blocked,simulationActive:false,env:computed(()=>current.value.env),mapId:'',mapName:'',drafts:new Map(),
  links:computed(()=>workspaceLinks(current.value.env,standalone,bench.mapId,site.value&&!bench.simulationActive)),
  open(url) {
    if (url.startsWith('http')) location.assign(url)
    else router.push(url)
  },
  switchTo(env) {
    if (env===bench.env || bench.blocked) return
    if (page.value==='replay' || (page.value==='map' && mapMode(route.hash)!=='onboard'
        && (active.value!=='map' || bench.mapId))) {
      // Preserve the open file, selected version, and the user's data filter.
      return router.push({query:{...route.query,env:env==='sim'?'sim':undefined},hash:route.hash})
    }
    bench.open(workspaceLinks(env,standalone,bench.mapId,false)[active.value])
  },
})
provide('bench',bench)
const modes = {collect:'实时采集',offline:'离线建图'}
const mode = computed(()=>page.value==='map'&&mapMode(route.hash)==='offline'?'offline':'collect')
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
let settingsReturn=''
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
  if (settings.value) router.replace(settingsReturn || '/?overview')
  settingsReturn=''
}
useEventListener(document, 'keydown', event => {
  if (event.key !== 'Escape' || page.value === 'driving' || document.querySelector('dialog[open],#twin.expanded')) return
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
    if (link.classList.contains('preferences')) settingsReturn=route.fullPath
    router.push(link.pathname+link.search+link.hash)
  }
})
</script>

<template>
  <Teleport to="head">
    <link v-for="url in styles" :key="url" rel="stylesheet" :href="url">
  </Teleport>
  <Rail :active="active" :standalone="standalone"/>
  <div class="workspace" :data-env="bench.env" :style="{'--bench-top':(barHeight||58)+'px'}">
    <header v-if="page!=='driving'" ref="top" class="platform-head">
      <button v-if="page!=='driving'" id="ws-toggle" class="ws-tool" :title="foldTitle" :aria-label="foldTitle"
              :aria-expanded="!layout.folded" @click="layout.folded=!layout.folded"><SvgIcon name="fold" :size="18"/></button>
      <div v-if="layout.detailTitle" class="ws-trail">
        <button id="showLibrary" class="ws-tool" aria-label="返回数据中心" @click="router.push({query:route.query,hash:'#library'})"><SvgIcon name="back"/></button>
        <span class="ws-parent">{{ title }}</span><span class="ws-slash">/</span>
        <h1 :title="layout.detailTitle">{{ layout.detailTitle }}</h1>
      </div>
      <h1 v-else>{{ title }}</h1>
      <Environment v-if="active!=='replay'&&!['diagnostics','physics','controls-page'].includes(page)"/>
      <div id="navigationSource"></div>
      <nav v-if="active==='collect'" class="captureTabs" aria-label="采集建图方式">
        <a v-for="(name,key) in modes" :key="key" :href="mode===key?route.fullPath:bench.links[key]"
           :data-mode="key" :aria-current="mode===key?'page':null">{{ name }}</a>
      </nav>
      <div class="headSpace"></div>
      <TaskStatus/>
      <DeviceLink v-if="page==='overview'"/>
      <div v-if="page==='navigation'" id="simActions"></div>
      <div v-if="route.name==='data'" id="pageActions"></div>
      <LiveStop v-if="controlHeader" :live="controlHeader.live"/>
      <RouterLink v-if="page==='controls-page'" class="primary-action" to="/simulation">返回仿真操作</RouterLink>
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
#pageActions, #simActions, #navigationSource { display:contents }
</style>
