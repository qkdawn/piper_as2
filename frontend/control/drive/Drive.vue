<script setup>
import {computed, inject, onBeforeUnmount, onMounted, provide, ref, useTemplateRef, watch, watchEffect} from 'vue'
import {pageTitles, SvgIcon} from '../../app/workspace'
import {onBeforeRouteLeave} from 'vue-router'
import {useControls} from './useControls'
import {useLive} from './useLive'
import {useVideo} from '../../communication/useVideo'
import DeviceLink from '../../communication/DeviceLink.vue'
import CameraSplit from '../../shared/components/CameraSplit.vue'
import Environment from '../../shared/components/Environment.vue'
import TaskStatus from '../../data/capture/TaskStatus.vue'
import LiveStop from './LiveStop.vue'
import {useControlHeader} from './useControlHeader'
import ControlPanel from './ControlPanel.vue'
import ControlTools from './ControlTools.vue'
import ControlStatus from './ControlStatus.vue'
import Shortcuts from '../input/Shortcuts.vue'
import Keyboard from '../input/Keyboard.vue'

const config = inject('config')
const layout = inject('layout')
const bench = inject('bench',null)
const live = useLive()
const controls = useControls(live, config)
useControlHeader(live, controls)
onBeforeRouteLeave(() => { live.lock() })
provide('live', live)
provide('controls', controls)
const {panel, data, low, valid, degrees, age, interruptions, ready, warning, toggleControl} = live
const {control, sticks} = controls
const connected = computed(() => live.connected)
const {visible, state, label, status, toggle} = useVideo(connected)
const view = ref('split'), hud = ref(true)
const foldLabel = computed(() => layout.folded ? '展开导航' : '收起导航')
const padLabel = computed(() => sticks.state.selected === null ? '启用手柄' : '停用手柄')
const rigHost = useTemplateRef('rigHost')
const instruments = useTemplateRef('instruments')
const side = useTemplateRef('side')
const source = ref('加载模型…')

function metrics() {
  instruments.value.open = true
  instruments.value.scrollIntoView({block:'nearest'})
}
function angle(index) {
  const value = data.value.state?.rpy_deg?.[index]
  return Number.isFinite(value) ? value.toFixed(1) + '°' : '—'
}

const lifetime = new AbortController()
let twin
watch(()=>layout.theme, async theme=>{
  const rig=await twin
  if(!lifetime.signal.aborted)rig?.setDark(theme==='dark')
})
async function resetView() {
  const rig = await twin
  rig?.reset()
}
onMounted(() => {
  watchEffect(async cleanup => {
    const current = data.value
    if (current.warning && !current.connected) side.value.scrollTop = 0
    if (view.value === 'video') return
    let stale = false
    cleanup(() => { stale = true })
    twin ??= import('./driveTwin').then(async module => {
      const rig=await module.init(lifetime.signal, source, rigHost.value)
      rig?.setDark(layout.theme==='dark')
      return rig
    })
      .catch(() => { source.value = '三维模型不可用' })
    const rig = await twin
    if (!stale) rig?.update(current)
  })
})
onBeforeUnmount(() => lifetime.abort())
</script>

<template>
<div id="driver">
  <div id="drive-top" class="platform-head">
    <button class="ws-tool" type="button" id="rail-toggle" :aria-label="foldLabel" :title="foldLabel" :aria-expanded="!layout.folded" @click="layout.folded = !layout.folded">
      <SvgIcon name="fold" :size="18"/>
    </button>
    <h1>{{ pageTitles.operate }}</h1>
    <Environment v-if="bench"/>
    <div class="fill"></div>
    <TaskStatus v-if="bench"/>
    <DeviceLink :locked="!!(panel.lease || panel.pending || data.stop_pending)" @changed="live.poll"/>
    <LiveStop :live="live"/>
    <button id="immersive" class="ws-tool" type="button" :title="layout.immersive ? '退出沉浸模式' : '沉浸模式'" :aria-label="layout.immersive ? '退出沉浸模式' : '沉浸模式'" :aria-pressed="layout.immersive" @click="layout.immersive = !layout.immersive" >
      <SvgIcon name="focus" :size="18"/>
    </button>
  </div>
  <div class="drive-tools">
    <div id="drive-tools-slot"><ControlTools/></div>
  </div>
  <div id="drive-stage" :data-view="view">
    <CameraSplit :split="view === 'split'">
      <template #camera>
        <div id="live-camera" aria-label="前置相机">
          <div class="camera-preview">
            <video autoplay muted playsinline id="camera-frame" role="img" aria-label="机械狗前置相机画面" aria-describedby="camera-status" ref="video" :hidden="!visible"></video>
            <span id="camera-placeholder" :hidden="visible" aria-hidden="true">
              <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round">
                <rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-3v10l-6-3"/>
              </svg>
            </span>
          </div>
          <span id="camera-status" role="status" :data-state="state">前置相机 · {{ status }}</span>
          <div class="pane-actions">
            <button id="camera-toggle" type="button" :title="connected ? label : '连接设备后自动预览前置相机'" @click="toggle">{{ label }}</button>
            <button type="button" class="icon-btn" :title="view === 'video' ? '恢复上下布局' : '放大前置相机'" @click="view = view === 'video' ? 'split' : 'video'">
              <SvgIcon :name="view === 'video' ? 'focus' : 'expand'"/>
            </button>
          </div>
        </div>
      </template>
      <div id="drive-model">
        <div ref="rigHost" id="rig-view"></div>
        <span id="rig-source" role="status">{{ source }}</span>
        <div class="pane-actions">
          <button class="icon-btn" type="button" id="hud-toggle" title="姿态读数" aria-label="姿态读数" :aria-pressed="hud" @click="hud = !hud">
            <svg viewBox="0 0 24 24"><path d="M2 12q10-16 20 0-10 16-20 0M9 12a3 3 0 1 0 6 0 3 3 0 1 0-6 0"/></svg>
          </button>
          <button id="rig-reset" @click="resetView" type="button" class="icon-btn" title="重置视角" aria-label="重置视角">
            <SvgIcon name="reset" :size="18"/>
          </button>
          <button type="button" class="icon-btn" :title="view === 'model' ? '恢复上下布局' : '放大三维姿态'" @click="view = view === 'model' ? 'split' : 'model'">
            <SvgIcon :name="view === 'model' ? 'focus' : 'expand'"/>
          </button>
        </div>
      </div>
    </CameraSplit>
    <div id="hud" :hidden="!connected || !hud">
      <span>横滚 <b id="hud-roll">{{ angle(0) }}</b></span>
      <span>俯仰 <b id="hud-pitch">{{ angle(1) }}</b></span>
      <span>偏航 <b id="hud-yaw">{{ angle(2) }}</b></span>
    </div>
    <div id="sticks" :hidden="!sticks.state.visible">
      <div v-for="index in [0,1]" :key="index" :data-stick="index"
        @pointerdown="sticks.start" @pointermove="sticks.move" @pointerup="sticks.end"
        @pointercancel="sticks.lost" @lostpointercapture="sticks.lost" @contextmenu.prevent>
        <span></span><b>{{ !index ? '原生左摇杆' : '原生右摇杆' }}</b>
      </div>
    </div>
    <div id="keyboard-tray"><Keyboard/></div>
  </div>
  <div class="drive-side" ref="side">
    <section id="live" :hidden="!connected" aria-label="控制授权" :data-connected="connected" :data-armed="live.enabled"
      :data-paused="!!data.paused" :data-retrying="!!data.retrying">
      <div class="live-actions" id="access-controls" :hidden="!connected">
        <div class="access-row">
          <label id="consent-label" :hidden="!connected || !!panel.lease">
            <input type="checkbox" id="consent" v-model="panel.consent" :disabled="!ready || !!panel.lease || !!panel.pending">已确认周围安全且无其他控制端
          </label>
          <span class="access-state" :hidden="!panel.lease">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0M12 14v3"/><path class="lock-bar" d="M16 7v3"/></svg>
            <span id="permission" role="status">{{ !panel.lease ? '控制已锁定' : panel.current.paused ? '控制已保留 · 动作暂停'
                : panel.current.seat_only ? '仅限退出坐姿' : '真机控制已启用' }}</span>
          </span>
          <button type="button" id="enable" @click="toggleControl()" :hidden="!connected" :disabled="!!panel.pending || (!panel.lease && (!ready || !panel.consent))">
            {{ panel.pending ? '授权中…' : panel.lease ? '锁定控制' : panel.current.check_sit ? '授权退出坐姿' : '启用控制' }}
          </button>
        </div>
      </div>
    </section>
    <div class="drive-pad-title">
      <h2>运动遥控</h2>
      <small v-if="data.manualCBF">手动 CBFKit · {{ data.manualCBF }} · 仅方向键</small>
      <button v-if="!data.manualCBF" id="stick-toggle" class="icon-btn" type="button" aria-label="虚拟摇杆" title="原生四轴摇杆，速度和模式由设备决定" :aria-pressed="sticks.state.visible" :disabled="sticks.state.blocked" @click="sticks.toggle">
        <svg viewBox="0 0 24 24"><path d="M4 16h16l2 5H2zM12 16V9m-4-4a4 4 0 1 0 8 0 4 4 0 1 0-8 0"/></svg>
      </button>
      <button v-if="!data.manualCBF" id="pad-toggle" class="icon-btn" type="button" :aria-label="padLabel" :title="padLabel" :aria-pressed="sticks.state.selected !== null" :disabled="sticks.state.blocked" @click="sticks.togglePad" :hidden="!sticks.state.available">
        <svg viewBox="0 0 24 24"><path d="M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1"/></svg>
      </button>
    </div>
    <ControlPanel/>
    <Shortcuts/>
    <details class="extra" id="instruments" ref="instruments" :hidden="!connected"><summary>姿态与通信</summary>
      <div id="telemetry" :hidden="!connected">
    <table aria-label="运动状态与底层 IMU 姿态">
      <thead><tr>
        <th scope="col">姿态数据</th>
        <th scope="col"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 14 21 10M6 9a7 7 0 0 1 11-3m-3 .5 3-.5-.3-3M18 15a7 7 0 0 1-11 3.5m3-1-3 1 .5 3"/></svg>横滚</th>
        <th scope="col"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 18h18M3 18 18 5M13 18a10 10 0 0 0-2.4-6.5M17 10l1-5-5 .2"/></svg>俯仰</th>
        <th scope="col"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m16 7-2.2 7L8 17l2-7Z"/></svg>偏航</th>
      </tr></thead>
      <tbody>
        <tr><th scope="row">运动状态<small id="freshness" v-text="age(data.age_ms)"></small></th><td id="sport-roll" v-text="degrees(data.state?.rpy_deg?.[0])"></td><td id="sport-pitch" v-text="degrees(data.state?.rpy_deg?.[1])"></td><td id="sport-yaw" v-text="degrees(data.state?.rpy_deg?.[2])"></td></tr>
        <tr><th scope="row">底层 IMU<small id="low-age" v-text="low?.paused ? '已暂停' : age(low?.age_ms)"></small></th><td id="low-roll" v-text="degrees(valid ? low.rpy_deg?.[0] : null)"></td><td id="low-pitch" v-text="degrees(valid ? low.rpy_deg?.[1] : null)"></td><td id="low-yaw" v-text="degrees(valid ? low.rpy_deg?.[2] : null)"></td></tr>
      </tbody>
    </table>
    <dl class="telemetry-counts">
      <div><dt>运动频率</dt><dd id="sport-rate" v-text="panel.sportRate"></dd></div>
      <div><dt id="low-source" title="WebRTC">底层频率</dt><dd id="low-rate" v-text="panel.lowRate"></dd></div>
      <div><dt>关节读数</dt><dd id="joint-count" v-text="valid && low.joint_positions != null ? low.joint_positions + '/12' : '—'"></dd></div>
      <div><dt>近 60 秒中断</dt><dd id="sport-interruptions" v-text="interruptions"></dd></div>
    </dl>
  </div>
    </details>
  </div>
  <div class="drive-bottom">
    <div id="drive-state"><ControlStatus/></div><div class="fill"></div>
    <button id="metrics" type="button" aria-controls="instruments" @click="metrics" :hidden="!connected">运动反馈 <span id="frame-age">{{ data.age_ms == null ? '—' : data.age_ms + ' ms' }}</span></button>
  </div>
  <p id="live-warning" role="alert">{{ warning }}</p>
</div>
</template>
