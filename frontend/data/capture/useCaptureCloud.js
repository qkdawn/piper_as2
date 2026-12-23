import {computed,ref,shallowRef,watch} from 'vue'
import {useDocumentVisibility} from '@vueuse/core'
import {mapCloud,previewFrame} from '../../perception/cloud/pcd'

// Live scans are in the factory odometry frame. Keep them separate from the registered
// recording preview and the final PCD, even when reconnecting to the same job.
export function useCaptureCloud(device,task,enabled,staticMap){
  const visibility=useDocumentVisibility()
  const live=shallowRef(null),saved=shallowRef(null)
  const message=ref(''),resultMessage=ref(''),retry=ref(0)
  const resultId=computed(()=>task.value.phase==='synced'&&task.value.id||'')
  const preview=computed(()=>enabled.value&&device.connected&&
    ['idle','recorded','failed','offline'].includes(task.value.phase))

  watch([preview,()=>device.panel.identity,visibility,retry],([on,,visible],_,cleanup)=>{
    live.value=null
    message.value=''
    if(!on||visible!=='visible')return
    message.value='正在连接雷达…'
    const ws=new WebSocket(new URL('/api/capture/cloud',location.href).href.replace(/^http/,'ws'))
    let timer
    function next(){
      if(ws.readyState!==WebSocket.OPEN)return
      ws.send('next')
      timer=setTimeout(()=>{
        live.value=null
        message.value='等待雷达更新'
      },2500)
    }
    ws.onopen=next
    ws.onmessage=event=>{
      clearTimeout(timer)
      live.value=previewFrame(event.data)
      message.value=live.value?'实时预览':'等待雷达点云'
      next()
    }
    ws.onclose=event=>{
      clearTimeout(timer)
      live.value=null
      message.value=event.reason||'实时预览已断开'
      if(event.code!==1008)timer=setTimeout(()=>retry.value++,4000)
    }
    cleanup(()=>{
      clearTimeout(timer)
      ws.onopen=ws.onmessage=ws.onclose=null
      ws.close()
    })
  },{immediate:true,flush:'sync'})

  watch([resultId,()=>staticMap.value?.id],async([id,mapId],[previousId],cleanup)=>{
    if(id!==previousId)saved.value=null
    resultMessage.value=''
    if(!id)return
    const request=new AbortController()
    cleanup(()=>request.abort())
    resultMessage.value='读取建图结果…'
    try{
      const xyz=await mapCloud(mapId||id,staticMap.value?.staticPoints,request.signal)
      if(!request.signal.aborted)saved.value={xyz,cameraInit:!mapId}
    }catch(e){
      if(!request.signal.aborted)resultMessage.value=e.message
    }
  },{immediate:true})
  return {preview,live,saved,message,resultMessage}
}
