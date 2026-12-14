'use strict'
const diagnostics=Vue.createApp({
  render:AS2Views.diagnostics,
  setup(){
    const {ref, computed, reactive, onMounted, onUnmounted, useTemplateRef}=Vue
    const root=document.getElementById('diagnostics')
    const form=reactive({target:root.dataset.sn,source:root.dataset.source,key:''})
    const state=ref({}), action=ref(''), time=ref('—'), stamp=ref('')
    const checked=ref(''), message=ref(''), badge=ref('正在检查连接')
    const connected=computed(()=>Boolean(state.value.connected))
    const busy=computed(()=>Boolean(action.value))
    const locked=computed(()=>busy.value||connected.value)
    const photo=useTemplateRef('photo')
    const clear=()=>{checked.value=message.value=''}
    const lifetime=new AbortController()
    function update(data){
      state.value=data
      badge.value=connected.value?'已连接':'未连接'
      time.value=connected.value?new Date().toLocaleTimeString():'—'
      message.value=data.warning||''
      if(!connected.value)clearPhoto()
    }
    function clearPhoto(){
      stamp.value=''
      if(photo.value)photo.value.width=0
    }
    async function snapshot(response){
      const image=await createImageBitmap(await response.blob())
      try{
        const canvas=photo.value
        if(!canvas)return
        canvas.width=image.width
        canvas.height=image.height
        canvas.getContext('2d').drawImage(image,0,0)
        stamp.value='相机快照 · '+new Date().toLocaleTimeString()
      }finally{image.close()}
    }
    async function request(op){
      if(busy.value)return
      action.value=op
      clear()
      if(op==='snapshot')clearPhoto()
      if(op==='check')checked.value='正在检测 WebRTC 地址…'
      try{
        const {target,source,key}=form
        if(op==='connect'){
          form.key=''
          badge.value='正在连接…'
          update(await window.as2RTC.connect({target,source,key}))
          op='status'
        }
        const response=await fetch(op==='check'?'/check':'/diagnostics/'+op,{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify(op==='check'?{target,source}:{}),
          signal:AbortSignal.any([lifetime.signal,AbortSignal.timeout(35000)])
        })
        if(!response.ok)throw Error((await response.json()).error||'请求失败，请刷新状态。')
        if(op==='snapshot')return await snapshot(response)
        if(op==='disconnect')window.as2RTC.close()
        const data=await response.json()
        if(op==='check'){
          checked.value=data.ip+' 已返回 WebRTC 握手响应，尚未认证。'
          form.target=data.ip
        }else update(data)
      }catch(error){
        checked.value=''
        if(op!=='snapshot'&&op!=='check'){
          update({})
          badge.value='状态待确认'
        }
        message.value=error.name==='TimeoutError'?'请求超时，请稍后刷新状态。':error.message
      }finally{action.value=''}
    }
    function prefill(){
      if(locked.value||form.key)return
      const ip=new URLSearchParams(location.hash.slice(1)).get('ip')
      if(!ip||!/^(?:10\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.168\.)/.test(ip))return
      const parts=ip.split('.')
      if(parts.length!==4||parts.some(n=>!/^(?:0|[1-9]\d{0,2})$/.test(n)||Number(n)>255))return
      form.target=ip
      clear()
    }
    onMounted(()=>{
      window.addEventListener('hashchange',prefill,{signal:lifetime.signal})
      prefill()
      request('status')
    })
    onUnmounted(()=>lifetime.abort())
    return {form,connected,busy,locked,state,time,stamp,checked,message,badge,clear,request,connect:()=>request('connect')}
  }
})
diagnostics.mount('#diagnostics')
window.addEventListener('pagehide',event=>{if(!event.persisted)diagnostics.unmount()})
