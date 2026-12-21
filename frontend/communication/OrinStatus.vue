<script setup>
import {computed, ref} from 'vue'
import {sensorRequest} from '../app/workspace'
import DialogHeading from '../shared/components/DialogHeading.vue'
import OnboardInspection from '../navigation/mission/OnboardInspection.vue'
import {useDevice} from './device'

defineProps({locked:Boolean})
const device = useDevice()
const dialog = ref(), open = ref(false), busy = ref(false)
const report = ref(), error = ref(''), transport = ref(''), selected = ref(''), view = ref('')
const links = {wired:'有线 SSH', wireless:'无线 SSH'}
const states = {active:'运行中',inactive:'未运行',failed:'失败',activating:'启动中',deactivating:'停止中',unknown:'未知'}
const modules = computed(() => report.value?.modules || [])
const release = computed(() => report.value?.release)
const resources = computed(() => report.value?.resources)
function close(){
  open.value = false
  transport.value = error.value = selected.value = ''
  report.value = null
}
async function query(link, mode='status', id=''){
  if(busy.value)return
  busy.value = true
  transport.value = link
  selected.value = id
  view.value = mode
  error.value = ''
  if(mode==='status')report.value = null
  try {
    const data = await sensorRequest('/api/orin',{transport:link,view:mode,module:id||undefined},60000)
    // A closed dialog discards even a successful reply from an earlier visit.
    if(transport.value===link)report.value = data
  } catch(e){
    report.value = null
    if(transport.value===link)error.value = e.name==='TimeoutError'?'查询超时，Orin 状态未确认':e.message
  } finally {busy.value = false}
}
</script>

<template>
  <button class="ws-action" type="button" aria-haspopup="dialog" title="查看 Orin 机载状态"
    :disabled="locked" @click="open=true;dialog.showModal()">Orin</button>
  <Teleport to="body">
    <dialog ref="dialog" class="ws-modal orin" aria-label="Orin 机载状态" @close="close" @keydown.stop>
      <DialogHeading title="Orin 机载状态" @close="dialog.close()"/>
      <div class="row">
        <span>AS2 机身 · {{device.connected?'已连接 '+device.panel.identity:'未连接'}}</span>
        <span>Orin · {{busy?'查询中':report?.reachable?'SSH 可达':'未确认'}} {{report?.host}}</span>
      </div>
      <div class="row">
        <div class="ws-switch" role="group" aria-label="开发连接">
          <button v-for="(name,key) in links" :key="key" :disabled="busy||locked"
            :aria-pressed="transport===key" @click="query(key)">{{name}}</button>
        </div>
        <button v-if="transport" class="ws-action" :disabled="busy||locked" @click="query(transport)">刷新</button>
        <span role="status">{{busy?'正在查询…':report?.at?'查询快照 · '+new Date(report.at).toLocaleString():error?'查询失败':'请选择开发连接进行只读查询'}}</span>
      </div>
      <small v-if="transport==='wireless'">无线 SSH 使用项目 .env 的目标，独立于浏览器所选设备。</small>
      <p v-if="error||report?.error" role="alert">{{error||report.error}}</p>
      <div v-if="resources" class="row">
        <span>1 分钟负载 {{resources.load||'未知'}}</span><span>可用内存 {{resources.memory||'未知'}}</span><span>磁盘剩余 {{resources.disk||'未知'}}</span>
      </div>
      <div v-if="modules.length" class="scroll" :aria-busy="busy">
        <table>
          <thead><tr><th>模块 / 服务</th><th>状态</th><th>本地待发布</th><th>机载已安装</th><th>进程版本</th><th>查询</th></tr></thead>
          <tbody v-for="m in modules" :key="m.id">
            <tr>
              <th scope="row">{{m.label}}<small>{{m.unit}}</small></th>
              <td :class="{warn:m.state==='failed'}">{{m.unit?(states[m.state]||m.state||'未知'):'按需执行'}}</td>
              <template v-if="m.versioned">
                <td>{{m.local||'未知'}}<small :class="{warn:m.match===false}">{{m.match===true?'与安装一致':m.match===false?'与安装不同':'未确认'}}</small></td>
                <td>{{m.installed||'未知'}}</td>
                <td>{{m.running||'未知'}}<small :class="{warn:m.active_match===false}">{{m.active_match===true?'与安装一致':m.active_match===false?'与安装不同':'未确认'}}</small></td>
              </template>
              <td v-else colspan="3">仅服务状态与日志</td>
              <td><div class="actions" role="group" :aria-label="m.label">
                <button v-if="m.versioned" class="ws-action" :disabled="busy||locked||!report.reachable" @click="query(transport,'diff',m.id)">差异</button>
                <button class="ws-action" :disabled="busy||locked||!report.reachable" @click="query(transport,'logs',m.id)">日志</button>
              </div></td>
            </tr>
            <tr v-if="m.error||m.profile||m.evidence||selected===m.id"><td colspan="6" class="detail">
              <span v-if="m.error" class="warn">{{m.error}} </span>{{m.profile}} {{m.evidence}}
              <template v-if="selected===m.id&&!busy">
                <pre v-if="view==='logs'">{{m.logs||'暂无可显示的日志'}}</pre>
                <template v-else>
                  <div v-for="change in m.changes" :key="change.path">{{change.kind}} · {{change.path}}</div>
                  <div v-if="!m.changes?.length">{{m.match===true?'文件一致':'暂无完整的文件差异'}}</div>
                </template>
              </template>
            </td></tr>
          </tbody>
        </table>
      </div>
      <details v-if="release?.action">
        <summary>最近发布 · {{release.action}} · {{release.release}} · {{release.exit==null?'结果未确认':'退出码 '+release.exit}}</summary>
        <pre>{{release.log||'暂无发布日志'}}</pre>
      </details>
      <OnboardInspection v-if="open&&device.connected&&device.form.mode!=='STA-T'&&!locked" :maps="[]" locked/>
    </dialog>
  </Teleport>
</template>

<style scoped>
.orin{width:960px;overflow-wrap:anywhere}
.row,.actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.row{margin-bottom:14px}
.actions{gap:4px;flex-wrap:nowrap}
.scroll{overflow:auto}
table{border-collapse:collapse;width:100%;min-width:750px;text-align:left;font-size:13px}
th,td{vertical-align:top;padding:9px 6px;border-top:1px solid var(--edge);max-width:156px}
thead,small,.detail,[role=status]{color:var(--muted)}
small{display:block;font-weight:400;font-size:12px}
.detail{border:0;padding-top:0;font-size:12px;max-width:none}
.warn,[role=alert]{color:var(--danger)}
details{margin-top:12px}
summary{cursor:pointer;font-weight:600}
pre{white-space:pre-wrap;max-height:220px;overflow:auto;background:#101925;color:#d9eee7;padding:10px;border-radius:6px}
</style>
