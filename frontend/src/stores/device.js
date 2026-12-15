import {computed, inject, reactive, shallowReactive} from 'vue'
import {defineStore} from 'pinia'
import {sensorRequest} from '../workspace'
import {useRtc} from './rtc'

export const collecting = phase => ['starting','recording','closing','processing','syncing'].includes(phase)

// Device settings and transport belong to this tab. Motion permission stays page-local.
export const useDevice = defineStore('device', () => {
  const config = inject('config')
  const rtc = useRtc()
  const panel = shallowReactive({pending:'', feedback:'', devices:null, identity:'', collecting:false})
  const form = reactive({mode:'STA-L', target:config.ip || '', ap:'192.168.12.1', source:config.source || '',
    key:'', region:'cn', email:'', password:'', serial:''})
  let chooseDevice
  function selectDevice() {
    if (!chooseDevice || !form.serial) return
    chooseDevice(form.serial)
    chooseDevice = null
    panel.devices = null
    panel.pending = 'connect'
  }
  function cancelRemote() {
    if (panel.pending && form.mode === 'STA-T' && !rtc.connected) rtc.close()
  }

  async function operate(action) {
    if (panel.pending || (action === 'disconnect') !== rtc.connected) return
    panel.pending = action
    panel.feedback = ''
    try {
      if (action === 'disconnect' && panel.collecting) {
        const {phase} = await sensorRequest('/sensors/slam', {action:'status'}, 5000)
        panel.collecting = collecting(phase)
        if (panel.collecting) throw Error('机载任务仍在运行，请先在感知采集页结束任务。')
      }
      const target = (form.mode === 'AP' ? form.ap : form.target).trim()
      const body = {target, source:form.source.trim()}
      let data
      if (action === 'connect' && form.mode === 'STA-T') {
        panel.pending = 'login'
        const login = {mode:form.mode, email:form.email.trim(), password:form.password, region:form.region}
        form.password = ''
        data = await rtc.connect(login, (devices, select) => {
          form.serial = devices.length === 1 ? devices[0].sn : ''
          panel.devices = devices
          panel.pending = 'select'
          chooseDevice = select
        })
      } else if (action === 'connect') {
        if (!target && form.mode === 'STA-L') delete body.target
        body.key = form.key
        if (form.mode === 'AP') body.mode = 'AP'
        form.key = ''
        data = await rtc.connect(body)
      } else data = await sensorRequest('/' + action, action === 'disconnect' ? {} : body, 35000)
      if (action === 'disconnect') rtc.close()
      if (data.ip && form.mode === 'STA-L') form.target = data.ip
      if (action === 'check') panel.feedback = data.ip + ' 已响应'
      else if (action === 'disconnect') panel.identity = ''
      else {
        if (data.link_mode) form.mode = data.link_mode
        panel.identity = data.serial || data.ip || (form.mode === 'STA-T' ? form.serial : target)
      }
      return true
    } catch (error) {
      panel.feedback = error.name === 'TimeoutError' ? '操作超时，请重试' : error.message
      return false
    } finally {
      chooseDevice = null
      panel.devices = null
      panel.pending = ''
    }
  }
  return {form, panel, operate, selectDevice, cancelRemote, connected:computed(() => rtc.connected)}
})
