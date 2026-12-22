<script setup>
defineProps({stops:Array})
const xy=([x,y])=>'('+x.toFixed(3)+', '+y.toFixed(3)+') m'
</script>

<template>
  <section v-if="stops?.length" class="nearbyStops" aria-label="就近停靠记录">
    <strong>就近停靠 {{stops.length}} 次 · 未到原目标</strong>
    <div v-for="s in stops.slice().reverse()" :key="s.loop+'-'+s.station">
      <b>第 {{s.loop}} 圈 · 第 {{s.station}} 站 · 偏差 {{(s.distance*100).toFixed(1)}} cm</b>
      <span>原目标 {{xy(s.goal)}}</span>
      <span>实际停靠 {{xy(s.actual)}}</span>
      <span>{{s.reason}}</span>
    </div>
  </section>
</template>

<style scoped>
.nearbyStops{font-size:12px;line-height:1.55;max-height:180px;overflow:auto;padding:9px 10px;border-radius:10px;background:rgba(233,154,32,.13);font-variant-numeric:tabular-nums}
.nearbyStops div{display:grid;gap:2px;margin-top:6px;overflow-wrap:anywhere}
.nearbyStops div+div{padding-top:6px;border-top:1px solid rgba(156,124,52,.3)}
</style>
