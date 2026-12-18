import {computed, shallowRef, watch} from 'vue'

// Only device telemetry establishes the selected gait. Move speeds are edited separately.
export const deviceModes = [
  {name:'运动步态', field:'fsm_id', sdk:'SwitchGait', options:[
    {code:'Digit6', command:'gait-walk', label:'普通行走', value:3},
    {code:'Digit7', command:'gait-run', label:'跑步', value:4},
    {code:'Digit8', command:'gait-climb', label:'攀爬', value:5},
  ]},
]

export const modeCommands = new Map(deviceModes.flatMap(group=>group.options.map(option=>
  [option.command,{...option, field:group.field, sdk:group.sdk}]
)))

export function useDeviceModes(live, control, movementOnly) {
  const receipt = shallowRef(null)
  const selected = computed(()=>{
    const state = live.connected && control.result.state
    if (!state || live.panel.current.retrying) return {}
    return {fsm_id:state.process_state===0 ? state.fsm_id : undefined}
  })
  watch(()=>live.panel.lease, ()=>{ receipt.value=null }, {flush:'sync'})

  function begin(command) {
    const option = modeCommands.get(command)
    if (!option) return
    const pending = {option, status:'sent'}
    receipt.value = pending
    return (ok,result={})=>{
      if (receipt.value!==pending) return
      const status = !ok && !result.acknowledged ? 'failed'
        : ok && result.confirmed && result.state?.[option.field]===option.value ? 'confirmed'
        : result.acknowledged ? 'accepted' : 'sent'
      receipt.value = {option,status,error:result.error}
    }
  }
  // A later telemetry change supersedes a completed request.
  watch(selected, state=>{
    const last = receipt.value
    if (!last || last.status==='failed') return
    const {option,status} = last
    if (state[option.field]===option.value) {
      if (status==='accepted') receipt.value = {option,status:'confirmed'}
    } else if (status==='confirmed') receipt.value = null
  })
  const failed = computed(()=>receipt.value?.status==='failed')
  const feedback = computed(()=>{
    const last = receipt.value
    if (!last) return ''
    const {status,option} = last
    const label = option.label
    if (status==='failed') return label+'切换失败'+(last.error?' · '+last.error:'')
    if (status==='sent') return label+'指令已发送，等待回执'
    if (status==='confirmed') return label+'已确认'
    return label+'指令已接受，步态未确认'
  })
  return {begin,selected,feedback,failed,movementOnly}
}
