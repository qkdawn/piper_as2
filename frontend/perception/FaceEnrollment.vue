<script setup>
import {computed, onBeforeUnmount, onMounted, ref, shallowRef, watch} from 'vue'
import {useEventListener} from '@vueuse/core'
import {SvgIcon, sensorRequest} from '../app/workspace'
import {useVideo} from '../communication/useVideo'
import {useRtc} from '../communication/rtc'
import {speakEnrollment} from '../communication/enrollmentVoice'

const rtc = useRtc()
const frame = shallowRef(null), socket = shallowRef(null)
const opened = ref(false)
const localStream = shallowRef(null)
const requesting = ref(false)
let requestId = 0
const {video:camera, visible, state:videoState, status:videoStatus} = useVideo(opened, localStream)
const canvas = document.createElement('canvas')
const context = canvas.getContext('2d')
const name = ref(''), pending = ref(''), error = ref(''), saved = ref('')
const voice = ref(true), voiceError = ref('')
const people = ref([]), listError = ref(''), removing = ref(null), deleting = ref(false)
const phase = computed(() => frame.value?.phase || 'preview')
const poses = {front:'看镜头', left:'向左转', right:'向右转'}
const guide = computed(() => frame.value?.guide)
const count = computed(() => frame.value?.faces.length)
const box = computed(() => count.value === 1 ? frame.value.faces[0].box : null)
const status = computed(() => {
  if (!opened.value) return '相机已关闭'
  if (videoState.value !== 'online') return videoStatus.value
  if (!frame.value) return error.value ? '视频已连接' : '正在分析画面…'
  if (!count.value) return '没有检测到人脸，请看向镜头'
  if (count.value > 1) return '请单独面对镜头'
  if (guide.value) return poses[guide.value]
  if (phase.value === 'capture') return '看镜头，保持自然'
  if (phase.value === 'verify') return '采集完成，换个角度验证'
  return '请确认框中是录入本人'
})
const score = n => Number.isFinite(n) ? n.toFixed(3) : '—'
const date = new Intl.DateTimeFormat('zh-CN', {dateStyle:'medium', timeStyle:'short'})
const steps = {preview:'准备', capture:'采集', verify:'验证'}
const audition = ref('')
async function speak(message) {
  if (!voice.value) return
  if (localStream.value) {
    const text = {start:'看镜头', left:'向左转', right:'向右转', verify:'采集完成', saved:'已保存', test:'语音测试'}
    if (window.speechSynthesis && text[message]) {
      const speech = new SpeechSynthesisUtterance(text[message])
      speech.lang = 'zh-CN'
      window.speechSynthesis.cancel()
      window.speechSynthesis.speak(speech)
    }
    return
  }
  if (!rtc.connected) return
  voiceError.value = ''
  audition.value = ''
  try {
    await speakEnrollment(message)
    if (message === 'test') audition.value = '机身已确认语音入队'
  }
  catch (err) { voiceError.value = err.message }
}

// A transient detection change must not queue speech behind the next instruction.
// Wait for the first analyzed frame so an already frontal face can skip
// the spoken front cue without queuing two commands back to back.
const awaitingPose = ref(false)
const cue = computed(() => {
  if (phase.value === 'verify') return 'verify'
  if (phase.value !== 'capture' || awaitingPose.value) return null
  return guide.value === 'front' || !guide.value ? 'start' : guide.value
})
watch(cue, message => { if (message) speak(message) })

function stop() {
  requestId++
  requesting.value = false
  if (localStream.value) {
    localStream.value.getTracks().forEach(track => track.stop())
    localStream.value = null
    window.speechSynthesis?.cancel()
  }
  socket.value?.close()
  socket.value = frame.value = null
  opened.value = false
  canvas.width = 0
  pending.value = ''
}

// Keep playback independent of inference. Only one JPEG may be in flight.
watch([videoState, socket], ([state, ws], _, cleanup) => {
  if (state !== 'online' || !ws) return
  const video = camera.value
  let callback, active = true
  function next() {
    if (active) callback = video.requestVideoFrameCallback(sample)
  }
  function sample() {
    if (!active) return
    if (ws.readyState !== WebSocket.OPEN || pending.value || ws.inflight) return next()
    if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight
    }
    context.drawImage(video, 0, 0)
    canvas.toBlob(blob => {
      if (active && blob && !pending.value && ws.readyState === WebSocket.OPEN) {
        ws.inflight = true
        ws.send(blob)
      }
      next()
    }, 'image/jpeg', .93)
  }
  next()
  cleanup(() => {
    active = false
    video.cancelVideoFrameCallback(callback)
  })
}, {flush:'post'})
watch(() => rtc.tab, () => {
  if (!opened.value || localStream.value) return
  stop()
  error.value = '设备连接已变化，本次未保存的样本已清空，请重新连接并打开相机。'
})

async function openLocal() {
  const id = ++requestId
  requesting.value = true
  error.value = ''
  try {
    const stream = await navigator.mediaDevices.getUserMedia({video:true, audio:false})
    if (id !== requestId) {
      stream.getTracks().forEach(track => track.stop())
      return
    }
    localStream.value = stream
    stream.getVideoTracks()[0].onended = () => {
      if (localStream.value !== stream) return
      stop()
      error.value = '电脑摄像头已断开'
    }
    open()
  } catch (err) {
    if (id === requestId) error.value = err.name === 'NotAllowedError'
      ? '请在浏览器的网站权限中允许使用摄像头。' : '无法使用电脑摄像头，请检查设备是否被占用。'
  } finally {
    if (id === requestId) requesting.value = false
  }
}

function open() {
  opened.value = true
  error.value = saved.value = voiceError.value = ''
  const ws = new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/api/faces/enroll`)
  socket.value = ws
  ws.onopen = () => { if (socket.value === ws) ws.send(localStream.value ? 'local-camera' : rtc.tab) }
  ws.onclose = () => {
    if (socket.value !== ws) return
    error.value ||= '本机分析连接已断开，请关闭相机后重新打开。'
    socket.value = frame.value = null
    pending.value = ''
  }
  ws.onmessage = event => {
    if (socket.value !== ws) return
    const data = JSON.parse(event.data)
    if (data.fatal) {
      error.value = data.fatal
    } else if (data.error) {
      error.value = data.error
      pending.value = ''
    } else if (data.saved) {
      saved.value = name.value.trim()
      name.value = ''
      const local = !!localStream.value
      stop()
      if (!local) speak('saved')
      refresh()
    } else {
      if (data.width) ws.inflight = false
      frame.value = data.width ? data : {...frame.value, ...data, faces:frame.value.faces}
      const expected = pending.value === 'reset' ? 'preview' : pending.value
      if (data.phase === expected) pending.value = ''
      if (data.phase === 'capture' && data.width) awaitingPose.value = false
    }
  }
}

function send(action) {
  if (pending.value || socket.value?.readyState !== WebSocket.OPEN) return
  error.value = ''
  awaitingPose.value = action === 'capture'
  pending.value = action
  socket.value.send(JSON.stringify(action === 'save' ? {action, name:name.value.trim()} : {action}))
}

async function refresh() {
  listError.value = ''
  try { people.value = await sensorRequest('/api/faces') }
  catch (err) { listError.value = err.message }
}
async function remove(person) {
  deleting.value = true
  listError.value = ''
  try {
    const result = await fetch('/api/faces/' + encodeURIComponent(person.id), {method:'DELETE'})
    if (!result.ok) throw Error((await result.json()).error || '删除失败')
    removing.value = null
    saved.value = ''
    await refresh()
  } catch (err) { listError.value = err.message }
  finally { deleting.value = false }
}
onMounted(refresh)
onBeforeUnmount(stop)
useEventListener(window, 'pagehide', stop)
</script>

<template>
  <div class="enrollment">
    <section class="monitor" aria-label="前置相机">
      <div class="screen" :class="{live:opened}">
        <video ref="video" v-show="visible" autoplay muted playsinline aria-label="人脸录入实时画面"/>
        <template v-if="visible && frame?.width && videoState==='online'">
          <svg :viewBox="`0 0 ${frame.width} ${frame.height}`" aria-hidden="true">
            <rect v-for="({box}, i) in frame.faces" :key="i" :x="box[0]" :y="box[1]" :width="box[2]" :height="box[3]"
                  fill="none" :stroke="count===1?'#55ffcb':'#ffc661'" stroke-width="2" vector-effect="non-scaling-stroke" />
          </svg>
        </template>
        <div v-if="!visible" class="placeholder">
          <SvgIcon name="cam" :size="38"/>
          <span v-if="opened">{{ videoStatus }}</span>
          <template v-else>
            <button v-if="rtc.connected" class="ws-action primary" :disabled="requesting" @click="open">打开 AS2 前置相机</button>
            <button class="ws-action" :class="{primary:!rtc.connected}" :disabled="requesting" @click="openLocal">
              {{ requesting ? '等待摄像头授权…' : '使用电脑摄像头' }}
            </button>
            <span>{{ rtc.connected ? '视频仅在本机分析' : '无需机器狗 · 视频仅在本机分析' }}</span>
          </template>
        </div>
      </div>
      <div v-if="opened" class="row caption">
        <span role="status">{{ status }}</span>
        <button class="ws-action" :disabled="pending==='save'" @click="stop">
          {{ phase==='preview'?'关闭相机':'取消并关闭' }}
        </button>
      </div>
      <div v-if="opened" class="metrics">
        <div>画面尺寸<b>{{ frame ? frame.width+' × '+frame.height : '—' }}</b></div>
        <div>检测人数<b>{{ count ?? '—' }}</b></div>
        <div>人脸尺寸<b>{{ box ? Math.round(box[2])+' × '+Math.round(box[3])+' px' : '—' }}</b></div>
        <div>检测分数<b>{{ score(box && frame.faces[0].score) }}</b></div>
      </div>
    </section>

    <section class="panel">
      <div class="row">
        <h2>{{ localStream ? '电脑录入' : '现场录入' }}</h2>
        <label><input type="checkbox" v-model="voice">语音提示</label>
        <button class="ws-action" :disabled="(!rtc.connected && !localStream) || !voice" @click="speak('test')">试听</button>
      </div>
      <p v-if="voice && !localStream && !rtc.connected">电脑录入使用本机语音，连接 AS2 后可选择机身相机和扬声器。</p>
      <p v-else-if="voice && voiceError" class="problem" role="alert">{{ voiceError }}</p>
      <p v-else-if="voice && audition" role="status">{{ audition }}</p>
      <div class="steps">
        <span v-for="(label, key, i) in steps" :key="key" :aria-current="key===phase?'step':undefined">{{ i+1 }} · {{ label }}</span>
      </div>
      <label class="field">姓名
        <input class="ws-field" v-model="name" maxlength="64" autocomplete="off" placeholder="输入录入人姓名" :disabled="pending==='save'">
      </label>
      <div v-if="guide" class="poses">
        <span v-for="(label, key, i) in poses" :key="key" :aria-current="guide===key?'step':undefined">
          {{ i < Object.keys(poses).indexOf(guide) ? '✓ ' : '' }}{{ label }}
        </span>
      </div>
      <dl v-if="phase!=='preview'">
        <div><dt>已采集</dt><dd>{{ frame?.samples ?? 0 }} 帧</dd></div>
        <template v-if="phase==='verify'">
          <div><dt>独立验证</dt><dd>{{ frame.checks }} 帧</dd></div>
          <div><dt>当前相似度</dt><dd>{{ score(frame.similarity) }}</dd></div>
          <div><dt>平均相似度</dt><dd>{{ score(frame.mean) }}</dd></div>
          <div><dt>最低 / 最高</dt><dd>{{ score(frame.min) }} / {{ score(frame.max) }}</dd></div>
        </template>
      </dl>
      <p v-if="phase==='verify'">比较新画面与已采集的模板。相似度越高越接近，不能视为识别准确率。</p>
      <p v-else-if="guide">按自己的左右方向轻转头，采齐后自动验证。请勿中途换人。</p>
      <p v-else-if="phase==='capture'">采集期间请勿换人。</p>
      <p v-else>经本人同意后开始。正对镜头，按提示向左、向右转头。确认后由本机 Windows 账户加密保存。</p>
      <p v-if="error" class="problem" role="alert">{{ error }}</p>
      <p v-if="saved" class="success" role="status">{{ saved }} 的人脸模板已保存</p>
      <div class="actions">
        <button v-if="phase!=='preview'" class="ws-action" :disabled="!!pending" @click="send('reset')">清空重录</button>
        <button v-if="phase==='preview'" class="ws-action primary" :disabled="!!pending || !name.trim() || !box || videoState!=='online'" @click="send('capture')">开始采集</button>
        <button v-else-if="phase==='capture'" class="ws-action primary" :disabled="!!pending || !frame.samples" @click="send('verify')">{{ guide ? '手动结束采集' : '结束采集并验证' }}</button>
        <button v-else class="ws-action primary" :disabled="!!pending || !name.trim() || !frame.checks" @click="send('save')">
          {{ pending==='save'?'正在保存…':'确认保存' }}
        </button>
      </div>
    </section>

    <section class="library">
      <div class="row"><h2>已录入人员 · {{ people.length }}</h2>
        <button class="ws-tool" aria-label="刷新人员列表" @click="refresh"><SvgIcon name="reset"/></button>
      </div>
      <p v-if="listError" class="problem" role="alert">{{ listError }}</p>
      <p v-else-if="!people.length">本机暂无已保存的人脸模板</p>
      <table v-if="people.length">
        <thead><tr><th>姓名</th><th>录入时间</th><th>采集帧</th><th>验证帧</th><th>平均相似度</th><th>操作</th></tr></thead>
        <tbody><tr v-for="person in people" :key="person.id">
          <td>{{ person.name }}</td><td>{{ date.format(new Date(person.created)) }}</td><td>{{ person.samples }}</td>
          <td>{{ person.checks }}</td><td>{{ score(person.mean) }}</td>
          <td v-if="removing===person.id">
            <button class="ws-action" :disabled="deleting" @click="removing=null">取消</button>
            <button class="ws-action problem" :disabled="deleting" @click="remove(person)">确认删除</button>
          </td>
          <td v-else><button class="ws-tool" :aria-label="'删除 '+person.name" :disabled="deleting" @click="removing=person.id"><SvgIcon name="trash"/></button></td>
        </tr></tbody>
      </table>
    </section>
  </div>
</template>

<style scoped>
.enrollment{display:grid;grid-template-columns:minmax(0,1fr) clamp(330px,29%,400px);gap:16px}
.monitor{display:flex;flex-direction:column}
.monitor .screen{position:relative;flex:1;min-height:220px;background:var(--surface);color:var(--muted)}
.monitor .screen.live{flex:auto;height:clamp(260px,45vh,560px);background:#101c30;color:#b5c6df}
.screen video{object-fit:contain}
.screen video,.screen>svg,.placeholder{position:absolute;inset:0;width:100%;height:100%}
.placeholder{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;font-size:13px}
.row,dl div,.actions{display:flex;align-items:center;justify-content:space-between;gap:8px}
.caption{min-height:48px;padding:8px 16px;border-bottom:1px solid var(--edge);font-size:15px;font-weight:550}
.metrics,.steps{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;text-align:center}
.metrics{padding:10px 0;color:var(--muted);font-size:13px}
.metrics div+div{border-left:1px solid var(--edge)}
.metrics b{display:block;color:var(--ink);margin-top:4px;font-weight:600;font-size:clamp(13px,1.1vw,17px)}
.panel,.library{padding:18px}
.panel{display:grid;align-content:start;gap:12px}
.panel label{display:flex;align-items:center;gap:6px;font-size:13px}
.panel input[type=checkbox]{margin:0}
.panel label.field{flex-direction:column;align-items:stretch}
.poses{display:flex;gap:4px;padding:4px;border-radius:10px;background:var(--surface)}
.poses span{flex:1;text-align:center;padding:6px 0;color:var(--muted);border-radius:7px}
.poses [aria-current]{background:var(--brand);color:white;font-weight:600}
.steps{font-size:13px;color:var(--muted)}
.steps span{padding:8px;border-bottom:2px solid var(--edge)}
.steps [aria-current]{border-color:var(--accent);color:var(--accent);font-weight:600}
dl,dd,p{margin:0}
dl{display:grid;gap:7px}
dt,p{font-size:13px;color:var(--muted)}
dd{font-weight:600}
p{line-height:1.65;overflow-wrap:anywhere}
.actions .primary:disabled{opacity:.5}
.actions .primary{flex:1;min-height:36px}
.enrollment .problem{color:var(--danger)}
.success{color:var(--positive)}
.library{grid-column:1/-1;overflow:auto}
.library p,.library table{margin-top:12px}
.library th{background:var(--surface);color:var(--muted)}
.library th,.library td{border-color:var(--edge);padding:7px 12px}
.library td:first-child{max-width:230px;white-space:normal;overflow-wrap:anywhere}
.library td:last-child{width:170px}
.library td button+button{margin-left:6px}
@media(max-width:900px){.enrollment{grid-template-columns:minmax(0,1fr)}}
</style>
