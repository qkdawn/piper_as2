<script setup>
import {computed} from 'vue'
import {storeToRefs} from 'pinia'
import OnboardInspection from '../navigation/mission/OnboardInspection.vue'
import ReleaseRecord from './ReleaseRecord.vue'
import {useDevice} from './device'
import {date,links,useOrin} from './orin'

const device = useDevice()
const orin = useOrin()
const {report,error,busy,transport,history,view,selected} = storeToRefs(orin)
const {query} = orin
const states = {active:'运行中',inactive:'未运行',failed:'失败',activating:'启动中',deactivating:'停止中',unknown:'未知'}
const modules = computed(() => report.value?.modules || [])
const labels = computed(() => Object.fromEntries(modules.value.map(m=>[m.id,m.label])))
const release = computed(() => report.value?.release)
const task = computed(() => report.value?.task?.token ? report.value.task : null)
const latestDetails = computed(() => !!task.value && task.value.token===release.value?.token)
const historical = computed(() => !!task.value && !latestDetails.value &&
  history.value?.items.some(item=>item.token===task.value.token))
const resources = computed(() => report.value?.resources)
</script>

<template>
  <div class="orin-page">
    <section class="ws-card">
      <div class="row">
        <strong>Orin · {{busy?'查询中':report?.reachable?'SSH 可达':'未确认'}} {{report?.host}}</strong>
        <div class="ws-switch" role="group" aria-label="开发连接">
          <button v-for="(name,key) in links" :key="key" :disabled="busy"
            :aria-pressed="transport===key" @click="query(key)">{{name}}</button>
        </div>
        <button v-if="transport" class="ws-action" :disabled="busy" @click="query(transport)">刷新</button>
        <span role="status">{{busy?'正在查询…':report?.at?'快照 · '+date(report.at):error?'查询失败':'请选择开发连接进行只读查询'}}</span>
      </div>
      <small>AS2 机身 · {{device.connected?'已连接 '+device.panel.identity:'未连接'}}　无线 SSH 使用项目 .env 的目标，独立于浏览器所选设备。</small>
      <p v-if="error||report?.error" role="alert">{{error||report.error}}</p>
      <details v-if="resources">
        <summary>机载资源</summary>
        1 分钟负载 {{resources.load||'未知'}} · 可用内存 {{resources.memory||'未知'}} · 磁盘剩余 {{resources.disk||'未知'}}
      </details>
    </section>
    <section v-if="report" class="ws-card">
      <div class="row">
        <h2>最近部署</h2>
        <button class="ws-action" :disabled="busy||!report.reachable" @click="query(transport,'history')">部署历史</button>
      </div>
      <ReleaseRecord v-if="release?.action" :record="latestDetails?task:release" :labels="labels" :detailed="latestDetails">
        <button v-if="release.token" class="ws-action" :disabled="busy||!report.reachable" @click="query(transport,'task',release.token)">查看详情</button>
      </ReleaseRecord>
      <small v-else>未获取到发布记录</small>
      <ReleaseRecord v-if="task&&!latestDetails&&!historical" class="entry" :record="task" :labels="labels" detailed/>
      <details v-if="history" open>
        <summary>历史记录 · {{date(history.at)}}</summary>
        <small v-if="!history.items.length">未获取到历史记录</small>
        <ReleaseRecord v-for="item in history.items" :key="item.token" class="entry" :labels="labels"
          :record="historical&&task.token===item.token?task:item" :detailed="historical&&task.token===item.token">
          <button v-if="item.token!==release?.token" class="ws-action" :disabled="busy||!report.reachable" @click="query(transport,'task',item.token)">查看详情</button>
          <small v-else>最近部署</small>
        </ReleaseRecord>
        <div v-if="history.offset||history.more" class="row">
          <button class="ws-action" :disabled="busy||!history.offset" @click="query(transport,'history','',Math.max(0,history.offset-20))">上一页</button>
          <button class="ws-action" :disabled="busy||!history.more" @click="query(transport,'history','',history.offset+history.items.length)">下一页</button>
        </div>
      </details>
    </section>
    <section v-if="modules.length" class="ws-card">
      <h2>服务与版本</h2>
      <div class="versions" :aria-busy="busy">
        <table>
          <thead><tr><th>模块 / 服务</th><th>状态</th><th>进程版本</th><th>机载已安装</th><th>本地待发布</th><th>上一版本</th><th>查询</th></tr></thead>
          <tbody v-for="m in modules" :key="m.id">
            <tr>
              <th scope="row">{{m.label}}<small>{{m.unit}}</small></th>
              <td :class="{warn:m.state==='failed'}">{{m.unit?(states[m.state]||m.state||'未知'):'按需执行'}}</td>
              <template v-if="m.versioned">
                <td>{{m.running||'未知'}}<small :class="{warn:m.active_match===false}">{{m.active_match===true?'与安装一致':m.active_match===false?'与安装不同':'未确认'}}</small></td>
                <td>{{m.installed||'未知'}}</td>
                <td>{{m.local||'未知'}}<small :class="{warn:m.match===false}">{{m.match===true?'与安装一致':m.match===false?'与安装不同':'未确认'}}</small></td>
                <td>{{m.previous||'未确认'}}<small>{{m.rollback}}</small></td>
              </template>
              <td v-else colspan="4">仅服务状态与日志</td>
              <td><div class="actions" role="group" :aria-label="m.label">
                <button v-if="m.versioned" class="ws-action" :disabled="busy||!report.reachable" @click="query(transport,'diff',m.id)">差异</button>
                <button class="ws-action" :disabled="busy||!report.reachable" @click="query(transport,'logs',m.id)">日志</button>
              </div></td>
            </tr>
            <tr v-if="m.error||m.profile||m.evidence||selected===m.id"><td colspan="7" class="detail">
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
    </section>
    <OnboardInspection v-if="device.connected&&device.form.mode!=='STA-T'" :maps="[]" locked/>
  </div>
</template>

<style scoped>
.orin-page{display:grid;grid-template-columns:minmax(0,1fr);gap:14px;overflow-wrap:anywhere}
section{padding:16px 18px}
h2{margin:0;font-size:16px}
.row,.actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.row{margin-bottom:10px}
.actions{gap:4px;flex-wrap:nowrap}
.versions{overflow:auto;margin-top:12px}
table{border-collapse:collapse;width:100%;min-width:900px;text-align:left;font-size:13px;white-space:normal}
th,td{vertical-align:top;padding:9px 6px;border-top:1px solid var(--edge);max-width:156px}
th{background:none;color:inherit}
thead,small,.detail,[role=status]{color:var(--muted)}
small{display:block;font-weight:400;font-size:12px}
.detail{border:0;padding-top:0;font-size:12px;max-width:none}
.warn,[role=alert]{color:var(--danger)}
details{margin-top:12px;padding:0}
summary{cursor:pointer;font-weight:600}
.entry{border-top:1px solid var(--edge);padding:10px 0}
pre{white-space:pre-wrap;max-height:220px;overflow:auto;background:#101925;color:#d9eee7;padding:10px;border-radius:6px}
</style>
