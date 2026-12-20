<script setup>
import {computed,ref} from 'vue'

const {frame,archive}=defineProps({frame:Object,archive:Boolean})
const section=ref('commands'), cursor=ref(0)
const stages={nav:'导航输出',smoothed:'速度平滑',monitor:'碰撞监控',actual:'底盘实测'}
const metrics=[
  ['elapsedS','仿真用时','s'],['distanceM','行程','m'],['lateralM','横移','m'],['reverseM','后退','m'],
  ['rotationRad','累计旋转','rad'],['minScanClearanceM','激光最小净距估计','m'],
  ['trackingRmseM','跟踪 RMSE','m'],['goalErrorM','目标位置误差','m'],['yawErrorRad','目标朝向误差','rad'],
  ['peakAcceleration','峰值加速度','m/s²'],['peakAngularAcceleration','峰值角加速度','rad/s²'],
  ['controlHz','导航输出频率','Hz'],['recoveries','恢复次数',''],['controlTimeouts','控制超时',''],
  ...[50,95,99].map(p=>['controlP'+p+'Ms','控制耗时 P'+p,'ms'])
]
const commands=computed(()=>{
  const samples=frame.commands||[], latest={}
  for(let i=archive?cursor.value:samples.length-1;i>=0;i--){
    const sample=samples[i]
    if(sample)latest[sample[1]]??=sample
    if(latest.nav&&latest.smoothed&&latest.monitor&&latest.actual)break
  }
  return latest
})
const groups=computed(()=>{
  const sections=new Map()
  for(const [key,param] of Object.entries(frame.navParams||{})){
    if(!sections.has(param.group))sections.set(param.group,[])
    sections.get(param.group).push([key,param])
  }
  return sections
})
const number=v=>Number.isFinite(v)?v.toFixed(2):'—'
</script>

<template>
  <div role="group" class="navDiagnostics" aria-label="导航诊断">
    <select v-model="section" aria-label="诊断内容">
      <option value="commands">速度链路</option>
      <option value="evaluation">导航评测</option>
      <optgroup v-if="groups.size" label="启动参数">
        <option v-for="name in groups.keys()" :key="name" :value="name">{{name}}</option>
      </optgroup>
    </select>
    <template v-if="section==='commands'">
      <table>
        <thead><tr><th>阶段</th><th>t / s</th><th>vx</th><th>vy</th><th>wz</th></tr></thead>
        <tbody><tr v-for="(label,key) in stages" :key="key">
          <th scope="row">{{label}}</th>
          <td v-for="i in [0,2,3,4]" :key="i">{{number(commands[key]?.[i])}}</td>
        </tr></tbody>
      </table>
      <input v-if="archive&&frame.commands?.length" type="range" min="0" :max="frame.commands.length-1"
             v-model.number="cursor" aria-label="查看速度记录">
      <div>各阶段最近采样 · m/s，rad/s · — 无数据</div>
      <div v-if="frame.truncated">速度记录不完整</div>
    </template>
    <template v-else-if="section==='evaluation'">
      <div class="reading" v-for="[key,label,unit] in metrics" :key="key">
        <span>{{label}}</span>
        <b>{{Number.isFinite(frame.evaluation?.[key])?(unit?number(frame.evaluation[key])+' '+unit:frame.evaluation[key]):'不可用'}}</b>
      </div>
    </template>
    <template v-else>
      <div class="parameter" v-for="[key,p] in groups.get(section)" :key="key">
        <div class="reading"><span>{{key}}</span><b>{{p.value??'—'}} {{p.unit}}</b></div>
        {{p.source}} · 默认 {{p.default??'未提供'}} · {{p.reload?'需重载':'无需重载'}}
      </div>
    </template>
  </div>
</template>

<style scoped>
.navDiagnostics{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums;margin:12px 0;line-height:1.7}
.navDiagnostics select,.navDiagnostics input,.navDiagnostics table{width:100%;margin:4px 0}
.navDiagnostics select{border:1px solid var(--edge);border-radius:6px;padding:5px;background:white;color:var(--ink);font:inherit}
.navDiagnostics table{border-collapse:collapse;text-align:right}
.navDiagnostics th{font-weight:500}
.navDiagnostics th:first-child{text-align:left}
.navDiagnostics td,.navDiagnostics b{color:var(--ink);font-weight:500}
.navDiagnostics .reading{display:flex;justify-content:space-between;gap:6px;overflow-wrap:anywhere}
.navDiagnostics .parameter{padding:5px 0;border-bottom:1px solid var(--edge)}
</style>
