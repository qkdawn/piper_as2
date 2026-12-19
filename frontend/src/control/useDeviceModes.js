import {computed, shallowRef, watch} from 'vue'

// Only the device can establish a selected segment. In particular WebRTC
// currently acknowledges SpeedLevel without publishing speed_level.
export const deviceModes = [
  {name:'运动步态', field:'fsm_id', sdk:'SwitchGait', options:[
    {code:'Digit6', command:'gait-walk', label:'普通行走', value:3},
    {code:'Digit7', command:'gait-run', label:'跑步', value:4},
    {code:'Digit8', command:'gait-climb', label:'攀爬', value:5},
  ]},
  {name:'设备速度', field:'speed_level', sdk:'SpeedLevel', options:[
    {code:'Digit9', command:'speed-low', label:'低速', value:0},
    {code:'Digit0', command:'speed-high', label:'高速', value:1},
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
    return {fsm_id:state.process_state===0 ? state.fsm_id : undefined, speed_level:state.speed_level}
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
    if (!last) return live.connected && selected.value.speed_level==null ? '设备速度暂无回读' : ''
    const {status,option} = last
    const label = option.label
    if (status==='failed') return label+'切换失败'+(last.error?' · '+last.error:'')
    if (status==='sent') return label+'指令已发送，等待回执'
    if (status==='confirmed') return label+'已确认'
    return label+(option.field==='speed_level'?'指令已接受，档位未回读':'指令已接受，步态未确认')
  })
  return {begin,selected,feedback,failed,movementOnly}
}
