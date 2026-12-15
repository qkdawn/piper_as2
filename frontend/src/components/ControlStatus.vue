<script setup>
import {computed, inject} from 'vue'
const {control, posture} = inject('controls')
const live = inject('live', null)
const connected = computed(() => live ? live.connected : !!control.result.state)
const state = computed(() => connected.value ? 'online' : control.busy ? '' : 'offline')
const label = computed(() => live ? live.connection.value : connected.value ? '已连接' : control.busy ? '查询中' : '未连接')
</script>

<template>
<dl class="device-status">
  <div :hidden="!!live && connected && !live.panel.current.retrying"><dt>连接状态</dt><dd><span class="pill" id="connection" role="status" :data-state="state">{{ label }}</span></dd></div>
  <div>
    <dt>当前姿态</dt>
    <dd aria-live="polite"><span id="posture">{{ live && !connected ? '—' : posture }}</span><small id="posture-hint" :hidden="control.live || control.result.state?.fsm_id !== 2 || !control.result.allowed.has('balance-stand')">按 3 平衡站立后可移动</small></dd>
  </div>
</dl>
</template>
