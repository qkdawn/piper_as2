import {defineStore} from 'pinia'
import {useSessionStorage} from '@vueuse/core'
import {ref, shallowRef} from 'vue'
import {sensorRequest} from '../app/workspace'

export const links = {wired:'有线 SSH', wireless:'无线 SSH'}
export const date = value => value ? new Date(value).toLocaleString() : '未知'

// Share pending reads across page transitions within this tab.
export const useOrin = defineStore('orin', () => {
  // Keep only the version table for a reload, never command output or logs.
  const snapshot = useSessionStorage('as2.orin.versions', {}, {shallow:true})
  const report = shallowRef(snapshot.value?.at ? snapshot.value : null)
  const error = ref(''), busy = ref(false)
  const history = shallowRef(), view = ref(''), selected = ref('')
  async function query(mode='status', id='', offset=0){
    if(busy.value)return
    busy.value = true
    selected.value = id
    view.value = mode
    error.value = ''
    if(mode!=='task')history.value = null
    const payload = {transport:'wireless',view:mode}
    if(mode==='history')payload.offset = offset
    else if(mode==='task')payload.task = id
    else if(id)payload.module = id
    try {
      const data = await sensorRequest('/api/orin',payload,80000)
      report.value = data
      snapshot.value = data.reachable ? {
        host:data.host, at:data.at, transport:data.transport,
        modules:data.modules.map(({logs, changes, ...row})=>row),
      } : {}
      if(mode==='history')history.value = {items:data.history||[],offset,more:data.more,at:data.at}
    } catch(e){
      snapshot.value = {}
      report.value = history.value = null
      error.value = e.name==='TimeoutError'?'查询超时，Orin 状态未确认':e.message
    } finally {busy.value = false}
  }
  return {report,error,busy,history,view,selected,query}
})
