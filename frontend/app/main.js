import '../shared/styles/foundation.css'
import {createApp} from 'vue'
import {createPinia} from 'pinia'
import {createRouter, createWebHistory} from 'vue-router'

async function start() {
  const response = await fetch('/api/ui', {signal: AbortSignal.timeout(5000)})
  if (!response.ok) throw Error('无法读取工作台配置')
  const config = await response.json()
  const tools = {
    diagnostics: () => import('../communication/ConnectionDiagnostics.vue'),
    onboard: () => import('./Onboard.vue'),
  }
  const tool = tools[config.entry]
  const root = await (tool || (() => import('./App.vue')))()
  const app = createApp(root.default).use(createPinia()).provide('config', config)
  if (tool) {
    await import('../shared/styles/sidebar.css')
    await import('../shared/styles/as2.css')
    if (config.entry === 'diagnostics') await import('../shared/styles/webrtc.css')
  } else {
    const data = () => import('../data/library/Data.vue')
    const routes = config.entry === 'sensors' ? [{path:'/', name:'data', component:data}] : [
      {path:'/', name:'overview', component:() => import('./Overview.vue')},
      {path:'/orin', name:'orin', component:() => import('../communication/OrinStatus.vue')},
      {path:'/diagnostics', name:'diagnostics', component:() => import('../communication/ConnectionDiagnostics.vue')},
      {path:'/real', name:'driving', component:() => import('../control/drive/Drive.vue')},
      {path:'/storage', redirect:'/sensors/?replay=latest#onboard'},
      // A bare alias of /simulation makes an exit from /lab to the operator
      // page a duplicate navigation. Canonicalize before installing the controls.
      {path:'/lab',redirect:to=>({name:'navigation',query:to.query,hash:to.hash||'#nav'})},
      {path:'/simulation', alias:'/before/arm-test/python', name:'navigation',
        component:() => import('../simulation/session/Navigation.vue')},
      {path:'/pointcloud', name:'controls-page', component:() => import('../perception/cloud/PointCloud.vue')},
      {path:'/sensors/', name:'data', component:data},
    ]
    const router = createRouter({history:createWebHistory(), routes})
    router.beforeEach(to => {
      if (to.name === 'overview' && !('overview' in to.query || 'settings' in to.query)) {
        return {name:'driving',query:to.query,replace:true}
      }
      if (to.name === 'data' && to.query.env === 'sim' &&
          (![to.query.replay].flat().some(Boolean) || /^#map\/(live|onboard)(\/|$)/.test(to.hash))) {
        return config.entry === 'sensors'
          ? {name:'data',query:{replay:'latest',env:'sim'},hash:'#map/offline',replace:true}
          : {name:'navigation',hash:'#capture',replace:true}
      }
      if (to.name === 'data' && /^#map\/(live|onboard)(\/|$)/.test(to.hash)) {
        return {path:to.path,replace:true}
      }
      if (to.name === 'navigation' && to.hash === '#map') {
        return {name:'data', query:{replay:'latest',env:'sim'}, hash:'#map', replace:true}
      }
    })
    // Resolve the patrol view before replacing the previous workspace content.
    router.beforeResolve(async to => {
      if (to.name === 'driving' && to.hash === '#patrol') {
        await import('../navigation/mission/LiveNavigation.vue')
      }
    })
    app.use(router)
    await router.isReady()
  }
  app.mount(document.body)
}

start().catch(error => {
  console.error(error)
  document.body.textContent = '工作台加载失败，请检查本机服务并刷新页面。'
})
