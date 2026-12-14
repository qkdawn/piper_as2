export const paths={
  cards:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  list:'M3 5h2m4 0h12M3 12h2m4 0h12M3 19h2m4 0h12',
  play:'M6 4l13 8-13 8z',
  prevFrame:'M5 5v14M19 5v14L8 12z',
  nextFrame:'M19 5v14M5 5v14l11-7z',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  fold:'M3 4h18v16H3zM9 4v16m7-10-2 2 2 2',
  focus:'M2 8h20v12H2zM2 4h20M7 8v12',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  close:'M5 5l14 14M5 19 19 5',
  plus:'M4 12h16M12 4v16',
  minus:'M4 12h16',
  reset:'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  scan:'M21.8 10a10 10 0 1 1-7.7-7.8M17 11a5 5 0 1 1-4-4M12 12l9-9M12 12h.1',
  cam:'M2 6h13v12H2zm13 4 7-4v12l-7-4',
  dog:'M5 7h11l2-3h3l1 5h-5l-2 4H6zm0 0L2 5m5 8-3 3 2 5m5-8-2 6m6-6 3 3-2 5m-3-8-1 6',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  joints:'M5 5l6 5m2 4 6 5m0-14-6 5m-2 4-6 5M9 12a3 3 0 1 1 6 0 3 3 0 1 1-6 0M4 4h2v2H4zM18 4h2v2h-2zM4 18h2v2H4zM18 18h2v2h-2z',
  data:'M4 6a8 3.5 0 1 0 16 0 8 3.5 0 1 0-16 0v12a8 3.5 0 0 0 16 0V6M4 12a8 3.5 0 0 0 16 0',
  map:'M3 5l6-3 6 3 6-3v17l-6 3-6-3-6 3zM9 2v17m6-14v17',
  battery:'M2 7h18v10H2zM23 10v4M5 10v4m3-4v4m3-4v4m3-4v4',
  clock:'M2 12a10 10 0 1 1 20 0 10 10 0 1 1-20 0M12 6v6l4 2',
  next:'M9 6l6 6-6 6',
  settings:'M9.5 3 10 2h4l.6 2.4 2.1 1.2L19 5l2 3.5-1.8 1.9v3.2l1.8 1.9-2 3.5-2.3-.6-2.1 1.2L14 22h-4l-.6-2.4-2.1-1.2L5 19l-2-3.5 1.8-1.9v-3.2L3 8.5 5 5l2.3.6 2.1-1.2zM8.5 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0',
  grid:'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18M15 3v18',
  wifi:'M2 8a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0m-10 4a5 5 0 0 1 7 0M12 19h.01',
  lab:'M12 2 2.8 7v10l9.2 5 9.2-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5',
  layers:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  chip:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
}
export function icon(name,size=18){
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
}

export function SvgIcon({name,size=16}){
  return Vue.h('svg',{'aria-hidden':'true',width:size,height:size,viewBox:'0 0 24 24',fill:'none',
    stroke:'currentColor','stroke-width':1.75,'stroke-linecap':'round','stroke-linejoin':'round'},
    [Vue.h('path',{d:paths[name]})])
}

export const el=id=>document.getElementById(id)
export const text=(id,value)=>{el(id).textContent=value}
const page=document.body
const select=s=>document.querySelector(s)
export function tool(name,label,handler){
  const button=document.createElement('button')
  button.type='button'
  button.className='ws-tool'
  button.title=label
  button.setAttribute('aria-label',label)
  button.innerHTML=icon(name)
  button.onclick=handler
  return button
}

// Only workspace preferences are shared between the two loopback ports.
const preference=key=>document.cookie.split('; ').includes('as2_'+key+'=1')
const {ref, h, createApp, onMounted, watchEffect, effectScope, onScopeDispose} = Vue
const compact=matchMedia('(max-width:820px)')
const driving=page.classList.contains('driving')
const folded=ref(!driving&&(compact.matches||preference('fold')))
const immersive=ref(false)
export const hideRecent=ref(preference('hideRecent'))

function dialog(settings){
  const title=settings?'系统设置':'点云示例'
  const modal=document.createElement('dialog')
  modal.className='ws-modal '+(settings?'preferences-modal':'sample-dialog')
  modal.setAttribute('aria-label',title)
  const app=createApp({
    setup(){
      const choices=[['fold','默认折叠导航栏',folded],['hideRecent','隐藏最近工作',hideRecent]]
      onMounted(()=>modal.showModal())
      return ()=>[
        h('div',{class:'ws-heading'},[
          h('h2',title),h('button',{type:'button',class:'ws-tool',title:'关闭','aria-label':settings?'关闭':'关闭点云示例',
            innerHTML:icon('close'),onClick:()=>modal.close()})
        ]),
        settings?choices.map(([key,label,state])=>h('label',[label,h('input',{
          type:'checkbox',checked:preference(key),onChange:({target})=>{
            state.value=target.checked
            document.cookie='as2_'+key+'='+Number(target.checked)+'; Max-Age=31536000; Path=/; SameSite=Strict'
          }
        })])):h('iframe',{src:'/pointcloud/viewer',title:'静态示例点云'})
      ]
    }
  })
  modal.onclose=()=>{
    app.unmount()
    modal.remove()
    if(settings)history.replaceState(null,'','/')
  }
  page.append(modal)
  app.mount(modal)
}

function workspace(){
  const head=select('.platform-head')
  const toggle=driving?el('rail-toggle'):tool('fold','收起导航')
  const focus=driving?el('immersive'):tool('focus','沉浸模式')
  const events=new AbortController()
  const listen=(target,type,handler)=>target?.addEventListener(type,handler,{signal:events.signal})
  onScopeDispose(()=>events.abort())
  listen(toggle,'click',()=>{folded.value=!folded.value})
  listen(focus,'click',()=>{immersive.value=!immersive.value})
  watchEffect(()=>{
    page.classList.toggle('rail-folded',folded.value)
    page.classList.toggle('immersive',immersive.value)
    toggle.setAttribute('aria-expanded',String(!folded.value))
    toggle.title=folded.value?'展开导航':'收起导航'
    toggle.setAttribute('aria-label',toggle.title)
    focus.title=immersive.value?'退出沉浸模式':'沉浸模式'
    if(!driving)focus.setAttribute('aria-label',focus.title)
    focus.setAttribute('aria-pressed',String(immersive.value))
  })
  if(driving)return
  toggle.id='ws-toggle'
  focus.id='ws-focus'
  head.prepend(toggle)
  head.append(focus)
  listen(compact,'change',()=>{folded.value=compact.matches||preference('fold')})
  listen(document,'keydown',e=>{
    if(e.key!=='Escape'||select('dialog[open],#twin.expanded,.max-stage'))return
    if(compact.matches&&!folded.value)folded.value=true
    else immersive.value=false
  })
  listen(document,'click',e=>{
    if(!e.target.closest('.sample-link')||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
    e.preventDefault()
    dialog(false)
  })
  if(page.classList.contains('overview')&&new URLSearchParams(location.search).has('settings'))dialog(true)
}

const scope=effectScope()
scope.run(workspace)
window.addEventListener('pagehide',event=>{if(!event.persisted)scope.stop()})

export async function sensorRequest(url, payload, timeout=15000, decode=res=>res.json()){
  const options={cache:'no-store',signal:AbortSignal.timeout(timeout)}
  if(payload!==undefined){
    options.method='POST'
    options.headers={'Content-Type':'application/json'}
    options.body=JSON.stringify(payload)
  }
  const response=await fetch(url,options)
  if(!response.ok)throw Error((await response.json()).error||'请求失败')
  return decode(response)
}
