import {defineStore} from 'pinia'
import {ref, shallowRef} from 'vue'
import {sensorRequest} from '../app/workspace'

export const links = {wired:'有线 SSH', wireless:'无线 SSH'}
export const date = value => value ? new Date(value).toLocaleString() : '未知'

// Local to this tab. A page transition must neither refresh SSH nor lose a pending read.
export const useOrin = defineStore('orin', () => {
  const report = shallowRef(), error = ref(''), busy = ref(false), transport = ref('')
  const history = shallowRef(), view = ref(''), selected = ref('')
  async function query(link, mode='status', id='', offset=0){
    if(busy.value)return
    busy.value = true
    transport.value = link
    selected.value = id
    view.value = mode
    error.value = ''
    if(mode==='status')report.value = null
    if(mode!=='task')history.value = null
    const payload = {transport:link,view:mode}
    if(mode==='history')payload.offset = offset
    else if(mode==='task')payload.task = id
    else if(id)payload.module = id
    try {
      const data = await sensorRequest('/api/orin',payload,60000)
      report.value = data
      if(mode==='history')history.value = {items:data.history||[],offset,more:data.more,at:data.at}
    } catch(e){
      report.value = history.value = null
      error.value = e.name==='TimeoutError'?'查询超时，Orin 状态未确认':e.message
    } finally {busy.value = false}
  }
  return {report,error,busy,transport,history,view,selected,query}
})
