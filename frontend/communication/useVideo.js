import {computed, ref, useTemplateRef, watchEffect} from 'vue'
import {useEventListener, useSessionStorage, useDocumentVisibility} from '@vueuse/core'
import {useRtc} from './rtc'

export function useVideo(connected) {
  const rtc = useRtc()
  const video = useTemplateRef('video')
  const visible = ref(false)
  const state = ref('')
  const paused = useSessionStorage('as2.cameraPaused', 0)
  const leaving = ref(false)
  const visibility = useDocumentVisibility()
  const label = computed(() => connected.value ? (paused.value ? '开启视频' : '关闭视频') :
    (paused.value ? '自动预览已关闭' : '自动预览已开启'))
  const status = computed(() => !connected.value ? '未连接' : paused.value ? '已关闭' :
    ({online:'实时', offline:'等待画面', stale:'画面停滞'})[state.value] || '连接中')
  useEventListener(window, 'pagehide', () => { leaving.value = true })
  useEventListener(window, 'pageshow', () => { leaving.value = false })
  watchEffect(cleanup => {
    const frame = video.value
    if (!frame) return
    const active = connected.value && !paused.value && !leaving.value && visibility.value !== 'hidden'
    if (!active || !rtc.stream) {
      visible.value = false
      state.value = ''
      return
    }
    let timer, callback
    const stream = frame.srcObject = rtc.stream
    rtc.video(true)
    function received() {
      if (frame.srcObject !== stream) return
      visible.value = true
      state.value = 'online'
      clearTimeout(timer)
      timer = setTimeout(() => { state.value = 'stale' }, 550)
    }
    function next() {
      if (frame.srcObject !== stream) return
      received()
      callback = frame.requestVideoFrameCallback(next)
    }
    if (frame.requestVideoFrameCallback) callback = frame.requestVideoFrameCallback(next)
    else frame.ontimeupdate = () => { if (!frame.paused && frame.readyState >= 2) received() }
    frame.onloadeddata = received
    cleanup(() => {
      clearTimeout(timer)
      if (callback != null) frame.cancelVideoFrameCallback(callback)
      frame.onloadeddata = frame.ontimeupdate = frame.srcObject = null
      if (rtc.stream === stream) rtc.video(false)
    })
  })
  return {visible, state, label, status, paused, toggle() { paused.value = Number(!paused.value) }}
}
