<script setup>
defineProps({angles:Array, physical:Boolean})
const degrees=q=>Number.isFinite(q)?(q*180/Math.PI).toFixed(1):'—'
</script>

<template>
  <table class="jointTable" :aria-label="(physical?'仿真':'设备')+'关节反馈，单位度'">
    <thead><tr><th scope="col">关节 °</th><th scope="col">髋</th><th scope="col">大腿</th><th scope="col">小腿</th></tr></thead>
    <tbody :id="physical?'jointFeedback':'legGrid'">
      <tr v-for="(leg,i) in ['右前','左前','右后','左后']" :key="leg">
        <th scope="row">{{leg}}</th>
        <td v-for="j in 3" :key="j"><span>{{ degrees(angles?.[i*3+j-1]) }}</span></td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
table.jointTable{width:100%;table-layout:fixed;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
.jointTable :is(th,td){text-align:right;border-top:1px solid var(--edge);padding:7px 4px;font-size:inherit}
.jointTable th{text-align:left;font-weight:500;color:var(--muted);background:none}
.jointTable thead th{background:var(--surface)}
.jointTable th:not(:first-child){text-align:right}
.jointTable tbody td{text-align:right}
@media(max-height:810px){.jointTable :is(th,td){padding:5px 4px}}
</style>
