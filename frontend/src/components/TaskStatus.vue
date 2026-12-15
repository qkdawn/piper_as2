<script setup>
import {computed, inject, ref, shallowRef} from 'vue'
import {useIntervalFn} from '@vueuse/core'
import {sensorRequest, SvgIcon} from '../workspace.js'

const layout = inject('layout')
const bench = inject('bench',null)
const standalone = inject('config').entry === 'sensors'
const prefix = standalone ? '' : '/sensors'
const dialog = ref()
const status = shallowRef({})
const error = ref('')
const mapping = computed(() => ['running','stopping','ready','error'].includes(status.value.phase))
const label = computed(() => {
  const s = status.value
  const parts = []
  if (mapping.value) {
    const stage = {capture:'机载录制',sync:'同步校验',build:'本机建图'}[s.stage]
    parts.push({running:stage || '录包建图',
      stopping:'结束建图中',ready:'地图待保存',error:'建图中断'}[s.phase])
  }
  if (s.recording) parts.push('电脑录制中')
  if (s.dropped) parts.push('丢弃 '+s.dropped+' 条')
  if (!parts.length && s.error) return s.error
  return parts.join(' · ') || {live:'电脑采集中',connecting:'等待采集',waiting:'等待采集'}[s.capture]
})
const pending = job => ['处理中','等待'].includes(job.phase)
let polling = false
async function refresh() {
  if (polling || document.hidden) return
  polling = true
  try {
    const result = await sensorRequest(standalone ? '/resources/tasks' : '/api/archive', undefined, 2500)
    const jobs = standalone ? result : result.tasks
    if (result.path) layout.storage = result.path
    if (Array.isArray(jobs)) {
      if (jobs.some(job => !pending(job) && layout.tasks.some(old => old.id === job.id && pending(old))))
        layout.tasksVersion++
      layout.tasks = jobs.map(job => job.download ? {...job,download:prefix + job.download} : job)
    }
    error.value = ''
  } catch { error.value = '无法读取后台任务' }
  try { status.value = await sensorRequest(prefix+'/task-status', undefined, 2500) }
  catch { if (label.value) status.value = {error:'任务状态未知'} }
  polling = false
}
async function cancel(id) {
  try {
    await sensorRequest(prefix+'/resources',{op:'cancel',id})
    refresh()
  } catch (e) { error.value = e.message }
}
layout.showTasks = () => {
  dialog.value.showModal()
  refresh()
}
useIntervalFn(refresh, 1800, {immediateCallback:true})
</script>

<template>
  <RouterLink v-if="label" class="task-indicator" :class="{warning:status.error || status.dropped}"
    :title="status.error || label" :to="prefix+'/' + (mapping ? '?replay=latest'+(bench?.env==='sim'&&status.mode==='offline'?'&env=sim':'')+'#map/'+status.mode : '')">
    {{ bench?.env==='sim'&&status.mode!=='offline'?'真机 · ':'' }}{{ label }}
  </RouterLink>
  <button v-if="layout.tasks.length" class="ws-tool" title="后台任务" aria-label="后台任务"
    :class="{working:layout.tasks.some(pending)}" @click="layout.showTasks"><SvgIcon name="tasks"/></button>
  <Teleport to="body">
    <dialog ref="dialog" class="ws-modal taskDialog" aria-label="后台任务">
      <div class="ws-heading"><h2>后台任务</h2>
        <button class="ws-tool" aria-label="关闭" @click="dialog.close()"><SvgIcon name="close"/></button>
      </div>
      <p v-if="error">{{ error }}</p>
      <div class="taskList">
        <div v-for="job in layout.tasks" :key="job.id">
          <span>{{ job.title }} · {{ job.error || job.phase }}</span>
          <progress :value="job.progress" max="100"/>
          <button v-if="pending(job)" @click="cancel(job.id)">取消</button>
          <a v-if="job.download" :href="job.download" download>下载</a>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>
