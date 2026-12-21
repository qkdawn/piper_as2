<script setup>
import {computed, defineAsyncComponent, inject, provide, reactive, ref, shallowRef, watch, watchEffect} from 'vue'
import {useRouter, useRoute} from 'vue-router'
import {useLocalStorage, useElementSize, useEventListener, useMediaQuery, useTitle} from '@vueuse/core'
import {workspaceLinks, workspaceRoute} from './workspaceRoutes'
import {useDevice} from '../communication/device'
import {useOrin} from '../communication/orin'
import Environment from '../shared/components/Environment.vue'
import LiveStop from '../control/drive/LiveStop.vue'
import DeviceLink from '../communication/DeviceLink.vue'
import TaskStatus from '../data/capture/TaskStatus.vue'
import Preferences from '../shared/components/Preferences.vue'
import DialogHeading from '../shared/components/DialogHeading.vue'
import {mapMode, pageTitles, SvgIcon} from './workspace.js'
import Rail from '../shared/components/Rail.vue'
import base from '../shared/styles/sensors.css?url'
import nav from '../shared/styles/navigation.css?url'
import physics from '../shared/styles/physics.css?url'
import dark from '../shared/styles/dark.css?url'
import drive from '../shared/styles/drive.css?url'
import platform from '../shared/styles/platform.css?url'
import workspace from '../shared/styles/workspace.css?url'
import mapping from '../shared/styles/mapping.css?url'
import center from '../shared/styles/data-center.css?url'
import diagnostics from '../shared/styles/webrtc.css?url'
import sidebar from '../shared/styles/sidebar.css?url'
import as2 from '../shared/styles/as2.css?url'

const LiveNavigation = defineAsyncComponent(() => import('../navigation/mission/LiveNavigation.vue'))
const Physics = defineAsyncComponent(() => import('../simulation/session/Physics.vue'))
const router = useRouter()
const route = useRoute()
const standalone = inject('config').entry === 'sensors'
const current = computed(() => workspaceRoute(route))
const page = computed(() => current.value.page)
const active = computed(() => current.value.active)
const liveNavigation = computed(() => page.value==='patrol' && current.value.env==='real')
// Keep the simulation surface mounted across driving, capture and navigation tabs.
const surface = computed(() => route.name==='navigation' && page.value!=='physics' ? 'navigation' : page.value)
const simulator = computed(() => surface.value==='navigation')
const titles = {diagnostics:'WebRTC 只读诊断',overview:'设备概览',physics:'物理实验','controls-page':'点云示例',
  ...pageTitles}
const title = computed(() => ['diagnostics','overview','physics','controls-page'].includes(page.value)
  ? titles[page.value] : titles[active.value])
useTitle(computed(() => title.value+' · Unitree AS2'))
const device = useDevice()
const orin = useOrin()
// Either the paired device or the management view can own this tab's SSH session.
watch([()=>device.connected, ()=>page.value==='orin'], ([connected, managing], [wasConnected])=>{
  if(standalone)return
  if(connected!==wasConnected && wasConnected!==undefined)orin.reset()
  if(!connected && !managing)orin.close()
  else if(managing && !connected && wasConnected)return
  else if(managing || (!wasConnected && device.form.mode!=='STA-T'))orin.query()
}, {immediate:true})
const retryPage = ref('')
watch(()=>route.fullPath,()=>{retryPage.value=''})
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
const bench = reactive({
  navigationQuery:computed(()=>route.fullPath.split('#')[0].split('?')[1]||''),
  page,active,blocked,simulator,env:computed(()=>current.value.env),
  links:computed(()=>workspaceLinks(current.value.env,standalone)),
  open(url) {
    if (url.startsWith('http')) location.assign(url)
    else router.push(url)
  },
  switchTo(env) {
    if (env===bench.env || bench.blocked) return
    if (page.value==='replay' || (page.value==='map' && mapMode(route.hash)!=='onboard')) {
      // Preserve the open file, selected version, and the user's data filter.
      return router.push({query:{...route.query,env:env==='sim'?'sim':undefined},hash:route.hash})
    }
    // Pending scene requests and deep-link IDs are scoped to the previous environment.
    bench.requestedScene=bench.requestedMapId=''
    bench.open(workspaceLinks(env,standalone)[active.value])
  },
})
provide('bench',bench)
const modes = {collect:'实时采集',offline:'离线建图'}
const mode = computed(()=>page.value==='map'&&mapMode(route.hash)==='offline'?'offline':'collect')
const theme=useLocalStorage('as2_theme','dark')
const styles = computed(() => [
  ...({diagnostics:[sidebar,as2,diagnostics],navigation:[nav],physics:[base,physics],driving:[drive]}[surface.value]||[base]),
  platform, workspace,
  ...(route.name === 'data' ? [mapping, center] : []),
  ...(theme.value==='dark' ? [dark] : []),
])

const compact = useMediaQuery('(max-width:820px)')
const preference = key => document.cookie.split('; ').includes('as2_'+key+'=1')
const layout = reactive({theme, tasks:[], tasksVersion:0, detailTitle:'', storage:'', folded:false, immersive:false, hideRecent:preference('hideRecent')})
provide('layout', layout)
const defaultFold = ref(preference('fold'))
function save(key, checked) {
  if (key === 'fold') layout.folded = defaultFold.value = checked
  else layout.hideRecent = checked
  document.cookie = 'as2_'+key+'='+Number(checked)+'; Max-Age=31536000; Path=/; SameSite=Strict'
}
const foldTitle = computed(() => layout.folded ? '展开导航' : '收起导航')
const focusTitle = computed(() => layout.immersive ? '退出沉浸模式' : '沉浸模式')
// Carry the operator's rail choice across tools. Only a breakpoint change
// switches between the desktop rail and the narrow overlay.
watch(compact, narrow => {
  layout.folded = narrow || defaultFold.value
}, {immediate:true})
watch([compact, () => route.name, () => page.value==='patrol'], () => {
  layout.immersive = false
})
watchEffect(cleanup => {
  const classes = ['platform']
  if (route.name === 'data') {
    classes.push('sensors-page',page.value === 'collect' ? 'capture' : 'replay')
    if (page.value === 'map') classes.push('mapping')
  } else classes.push(surface.value)
  if (layout.folded) classes.push('rail-folded')
  if (layout.immersive) classes.push('immersive')
  document.body.classList.add(...classes)
  cleanup(() => document.body.classList.remove(...classes))
})
const modal = ref()
const sample = ref(false)
const localSettings = ref(false)
const saving = ref(false)
const settings = computed(() => localSettings.value || route.name==='overview' && 'settings' in route.query)
let settingsReturn=''
watch([modal, settings], () => {
  if(settings.value)modal.value?.showModal()
  else modal.value?.close()
}, {flush:'post'})
function close() {
  sample.value = saving.value = false
  if (localSettings.value) localSettings.value = false
  else if (settings.value) router.replace(settingsReturn || '/?overview')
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
  } else if ((link.pathname !== '/real' || !link.hash || link.hash === '#patrol') && router.getRoutes().some(r => r.path === link.pathname)) {
    event.preventDefault()
    if (link.classList.contains('preferences')) {
      // Keep the read-only viewer mounted. Motion pages still release control on departure.
      if (active.value==='replay'||page.value==='overview') {
        localSettings.value=true
        return
      }
      settingsReturn=route.fullPath
    }
    const destination=link.href
    const source=route.fullPath
    retryPage.value=''
    router.push(link.pathname+link.search+link.hash).catch(error=>{
      if(!/dynamically imported module|importing a module script|preload CSS|module script failed/i.test(error.message)){
        console.error(error)
        return
      }
      if(source!==route.fullPath)return
      // An old tab can reference a lazy chunk removed by the next build.
      // Direct navigation uses the new entry document without retrying the router.
      if(page.value==='driving'&&!device.connected&&!device.panel.pending&&!settings.value)location.assign(destination)
      else retryPage.value=destination
    })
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
        <button id="showLibrary" class="ws-tool" aria-label="返回数据管理" @click="router.push({query:route.query,hash:'#library'})"><SvgIcon name="back"/></button>
        <span class="ws-parent">{{ title }}</span><span class="ws-slash">/</span>
        <h1 :title="layout.detailTitle">{{ layout.detailTitle }}</h1>
      </div>
      <h1 v-else>{{ title }}</h1>
      <Environment v-if="active!=='replay'&&!['orin','diagnostics','physics','controls-page'].includes(page)"/>
      <div id="navigationSource"></div>
      <nav v-if="active==='collect'&&!simulator" class="captureTabs" aria-label="采集建图方式">
        <a v-for="(name,key) in modes" :key="key" :href="mode===key?route.fullPath:bench.links[key]"
           :data-mode="key" :aria-current="mode===key?'page':null">{{ name }}</a>
      </nav>
      <div class="headSpace"></div>
      <TaskStatus/>
      <DeviceLink v-if="page==='overview'||liveNavigation"/>
      <div v-if="simulator" id="simActions"></div>
      <div v-if="page==='physics'" id="physicsActions"></div>
      <div v-if="route.name==='data'||page==='orin'" id="pageActions"></div>
      <LiveStop v-if="controlHeader" :live="controlHeader.live"/>
      <RouterLink v-if="page==='controls-page'" class="ws-action" to="/simulation"><SvgIcon name="back"/>返回仿真操作</RouterLink>
      <button v-if="page!=='driving'" id="ws-focus" class="ws-tool" :title="focusTitle" :aria-label="focusTitle"
              :aria-pressed="layout.immersive" @click="layout.immersive=!layout.immersive"><SvgIcon name="focus" :size="18"/></button>
    </header>
    <main class="main">
      <RouterView v-slot="{Component}">
        <Physics v-if="page==='physics'"/>
        <LiveNavigation v-else-if="liveNavigation" :key="route.fullPath"/>
        <component v-else :is="Component" :key="route.name==='data' ? String(route.query.replay) : route.name"/>
      </RouterView>
    </main>
  </div>
  <div v-if="retryPage" role="alert" class="route-retry">
    页面资源加载失败，请先保存编辑内容。重新加载会断开当前连接。
    <a :href="retryPage" @click.stop>重新加载目标页</a>
    <button type="button" @click="retryPage=''">关闭</button>
  </div>
  <dialog ref="modal" class="ws-modal" :class="settings?'preferences-modal':'sample-dialog'"
          :aria-label="settings?'系统设置':'点云示例'" @cancel="saving&&$event.preventDefault()" @close="close">
    <DialogHeading :title="settings?'系统设置':'点云示例'" :busy="saving"
                   :close-label="settings?'关闭':'关闭点云示例'" @close="modal.close()"/>
    <Preferences v-if="settings" :fold="defaultFold" @save="save" @busy="saving=$event"/>
    <iframe v-else-if="sample" src="/pointcloud/viewer" title="静态示例点云"></iframe>
  </dialog>
</template>

<style>
#pageActions, #simActions, #navigationSource, #physicsActions { display:contents }
.platform .preferences-modal { width:520px; padding:0 24px 20px; border-radius:18px }
.route-retry { position:fixed;bottom:16px;left:50%;transform:translateX(-50%);z-index:1000;
  background:#10243e;color:white;padding:12px 16px;border-radius:8px;font-size:14px;width:max-content;max-width:90vw }
.route-retry a { color:#92d8ff;margin:0 12px }
</style>
