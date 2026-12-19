import {createApp, reactive} from 'vue'
import {createPinia} from 'pinia'
import {useRtc} from '../src/communication/rtc'
import Drive from '../src/control/Drive.vue'
import Onboard from '../src/pages/Onboard.vue'
import Camera from '../src/components/Camera.vue'

export function mount(mode, config) {
  const app = createApp({drive:Drive, onboard:Onboard, camera:Camera}[mode])
  const pinia = createPinia()
  app.use(pinia).provide('config', config).provide('layout', reactive({}))
  const rtc = useRtc(pinia)
  app.mount(document.body)
  return {rtc, unmount:() => app.unmount()}
}
