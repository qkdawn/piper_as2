<script setup>
import {inject} from 'vue'
const {control, layoutLocked, walking, refreshState, handleEscape, escape, escapeSdk, keyButton} = inject('controls')
</script>

<template>
<div class="control-header-actions">
  <div class="layout-switch ws-switch" id="layout-switch" role="group" aria-label="控制布局" v-if="control.live">
  <button type="button" id="group-view" :aria-pressed="control.grouped" :disabled="layoutLocked" @click="control.grouped = true">
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
    分组
  </button>
  <button type="button" id="keyboard-view" :aria-pressed="!control.grouped" :disabled="layoutLocked" @click="control.grouped = false">
    <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="2.5"/><path d="M6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15h8"/></svg>
    键盘
  </button>
</div>
  <button type="button" id="refresh" :disabled="!!(control.busy || walking() || control.stopping)" @click="refreshState" aria-label="刷新状态" title="刷新状态">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 10a8 8 0 1 0-.7 6M20 4v6h-6"/></svg>
    <span>刷新状态</span>
  </button>
  <button type="button" id="emergency-stop" @click="handleEscape" :aria-busy="control.stopping"
    :title="escapeSdk" :data-kind="escape.kind" :disabled="keyButton('Escape').disabled"  class="emergency-stop" aria-keyshortcuts="Escape"><span id="escape-label">{{ control.live ? escape.label : '即停' }}</span><kbd>Esc</kbd></button>
</div>
</template>
