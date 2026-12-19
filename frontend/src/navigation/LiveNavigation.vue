<script setup>
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch,nextTick} from 'vue'
import {gridTransform,gridTile} from '../mapping/surface.js'
import {sensorRequest} from '../workspace.js'
import NavigationExecution from './NavigationExecution.js'
import MotionDiagnostics from './MotionDiagnostics.vue'
const bench=inject('bench')
const maps=shallowRef([]),mapId=ref(''),grid=shallowRef(null),canvas=ref(null)
const state=shallowRef({available:false,phase:'offline'}),error=ref(''),busy=ref(false),points=ref([]),returnHome=ref(true)
const loops=ref(1)
const taskPresent=computed(()=>Array.isArray(state.value.waypoints)&&state.value.waypoints.length>0&&['running','starting','paused','failed','canceling','returning'].includes(state.value.phase))
const active=computed(()=>['running','starting','canceling','returning'].includes(state.value.phase))
const loading=computed(()=>['uploading','loading','localizing'].includes(state.value.phase))
const labels={uploading:'正在传输地图',loading:'正在加载地图',localizing:'正在自动定位',idle:'待巡检',failed:'未完成',stopped:'已停止',offline:'机载导航未连接',ready:'待命',running:'巡检中',starting:'正在启动',paused:'已暂停',arrived:'已完成',blocked:'未完成',error:'运行异常',canceled:'已停止',returning:'返航中',canceling:'正在停车'}
let timer,disposed=false,polling=false
async function refresh(){
 if(polling)return
 polling=true
 try{
  state.value=await sensorRequest('/api/navigation/state',undefined,5000)
 }catch(e){state.value={available:false,phase:'offline',note:e.message}}finally{polling=false}
}
async function loadMap(){
 if(!mapId.value||mapId.value==='walk'||busy.value||taskPresent.value||active.value)return
 busy.value=true;error.value=''
 try{state.value=await sensorRequest('/api/navigation/control',{op:'load_map',mapId:mapId.value});await refresh()}catch(e){error.value=e.message}finally{busy.value=false}
}
async function mapList(){try{maps.value=(await sensorRequest('/sensors/maps/list')).filter(m=>m.hasGrid!==false&&!String(m.source||'').startsWith('sim-')&&!m.simulation);if(!mapId.value)mapId.value=state.value.mapId||maps.value.find(m=>m.id===bench.mapId)?.id||maps.value[0]?.id||''}catch(e){error.value=e.message}}
watch(mapId,async (id,_,onCleanup)=>{
 let stale=false
 onCleanup(()=>{stale=true})
 points.value=[];grid.value=null;error.value=''
 if(!id)return
 try{
  const item=await sensorRequest('/sensors/maps/grid?id='+encodeURIComponent(id))
  if(stale)return
  grid.value={...item,...gridTransform(item),tile:gridTile(item,0xff65564b,0xffbeb4aa,0xfff5f0eb)}
  await nextTick();draw()
 }catch(e){if(!stale)error.value=e.message}
})
function draw(){
 const g=grid.value,c=canvas.value
 if(!g||!c)return
 c.width=g.width;c.height=g.height
 const ctx=c.getContext('2d'),at=g.toCanvas
 ctx.drawImage(g.tile,0,0)
 const line=state.value.mapId===mapId.value?state.value.path:[]
 if(line?.length){ctx.strokeStyle='#168ace';ctx.lineWidth=2;ctx.beginPath();line.forEach((p,i)=>{const [x,y]=at(p);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()}
 const route=taskPresent.value?(state.value.mapId===mapId.value?state.value.waypoints:[]):points.value
 route.forEach((p,i)=>{const [x,y]=at(p);ctx.fillStyle='#1477db';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.font='12px sans-serif';ctx.fillText(String(i+1),x+5,y-4)})
 if(state.value.mapId===mapId.value&&state.value.pose){const p=state.value.pose,[x,y]=at(p),yaw=p[2]-(g.yaw||0);ctx.fillStyle='#d47020';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.strokeStyle='#d47020';ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+10*Math.cos(yaw),y-10*Math.sin(yaw));ctx.stroke()}
}
function pick(event){
 if(active.value||taskPresent.value||!grid.value)return
 const g=grid.value,b=canvas.value.getBoundingClientRect()
 const [x,y]=g.toMap((event.clientX-b.left)*g.width/b.width,(event.clientY-b.top)*g.height/b.height)
 points.value.push([+x.toFixed(3),+y.toFixed(3),null])
}
watch(()=>[state.value.epoch,state.value.mapId,taskPresent.value],()=>{if(taskPresent.value&&state.value.mapId)mapId.value=state.value.mapId})
watch([points,state],draw,{deep:true,flush:'post'})
async function send(op){
 if(busy.value)return
 busy.value=true;error.value=''
 try{
  const body={op}
  if(op==='return')body.mapId=mapId.value
  if(op==='start'){
   if(!Number.isInteger(loops.value)||loops.value<1)throw Error('巡检圈数必须为正整数')
   if(!points.value.length)throw Error('请在地图上选择巡检点')
   if(points.value.some(p=>!Number.isFinite(p[0])||!Number.isFinite(p[1])||(p[2]!==null&&p[2]!==''&&!Number.isFinite(Number(p[2])))))throw Error('请输入有效坐标和朝向')
   Object.assign(body,{mapId:mapId.value,waypoints:points.value.map(([x,y,a])=>[x,y,a===null||a===''?null:Number(a)*Math.PI/180])})
   if(loops.value!==1)body.loops=loops.value
   if(returnHome.value){if(!state.value.pose)throw Error('等待机载定位后可设置返航');body.returnPose=state.value.pose}
  }
  const reply=await sensorRequest('/api/navigation/control',body)
  if(reply.error)throw Error(reply.error)
  state.value=reply
  await refresh()
 }catch(e){error.value=e.message}finally{busy.value=false}
}
onMounted(async()=>{await refresh();await mapList();if(!disposed)timer=setInterval(refresh,1000)})
onBeforeUnmount(()=>{disposed=true;clearInterval(timer)})
</script>

<template>
 <section class="live-navigation" aria-label="真机导航巡检">
  <div class="map-view">
  <canvas v-if="grid" :style="{'--ratio':grid.width/grid.height}"  ref="canvas" aria-label="点击地图添加巡检点" @click="pick"/>
  <p v-if="grid" class="note">点击地图添加巡检点，坐标单位为米。朝向留空可自由停靠。</p>
   <a v-if="!maps.length" :href="bench.links.collect">前往采集建图</a>
  </div>
  <div class="patrol-controls">
  <div class="heading"><strong>巡检任务</strong><span>{{labels[state.phase]||state.phase}}</span></div>
  <p v-if="state.note" class="note" role="status">{{state.note}}</p>
  <label>地图 <select v-model="mapId" :disabled="active||taskPresent||busy" aria-label="巡检地图"><option value="">选择已保存地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select></label>
  <button :disabled="busy||active||taskPresent||loading||!mapId||mapId==='walk'||!state.connected" @click="loadMap">加载地图并定位</button>
  <p v-if="!maps.length" class="note">暂无地图，请先前往采集建图保存地图。</p>
  <p v-if="mapId==='walk'" class="note">这张栅格可用于规划。机载定位需选择采集建图中保存的导航地图。</p>
  <ol v-if="!taskPresent">
   <li v-for="(p,i) in points" :key="i"><span>{{i+1}}</span><input v-model.number="p[0]" type="number" step="0.01" :disabled="active" :aria-label="'第'+(i+1)+'站 X'"><input v-model.number="p[1]" type="number" step="0.01" :disabled="active" :aria-label="'第'+(i+1)+'站 Y'"><input v-model="p[2]" type="number" step="1" placeholder="朝向 °" :disabled="active" :aria-label="'第'+(i+1)+'站朝向'"><button :disabled="active" @click="points.splice(i,1)" :aria-label="'删除第'+(i+1)+'站'">×</button></li>
  </ol>
  <button v-if="mapId&&!active&&!taskPresent" @click="points.push([0,0,null])">添加巡检点</button>
  <label v-if="!taskPresent" class="return"><input v-model="returnHome" type="checkbox" :disabled="active">完成后返回本次起点和朝向</label>
  <label v-if="!taskPresent">圈数 <input v-model.number="loops" type="number" min="1" step="1" :disabled="active||busy" aria-label="巡检圈数"></label>
  <div class="actions">
   <button v-if="!taskPresent" :disabled="busy||active||loading||!state.available||state.mapId!==mapId||!points.length" @click="send('start')">开始巡检</button>
   <button v-if="active" :disabled="busy" @click="send('pause')">暂停</button>
   <button v-if="taskPresent&&['paused','failed'].includes(state.phase)" :disabled="busy||state.cancelling||!state.available" @click="send('resume')">继续</button>
   <button :disabled="busy||!state.connected" @click="send('stop')">停止</button>
   <button :disabled="busy||active||loading||state.cancelling||state.home===null||!state.available||state.mapId!==mapId" @click="send('return')">返航</button>
  </div>
  <p v-if="state.pending && state.pending!==state.ack" role="status" class="note">指令已发送，等待机载确认</p>
  <p v-if="error" role="alert">{{error}}</p>
  <MotionDiagnostics :state="state"/>
  <NavigationExecution :state="state"/>
  </div>
 </section>
</template>
<style scoped>
.live-navigation{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,30%);gap:16px;height:calc(100dvh - var(--bench-top) - 2 * var(--pad))}.heading{display:flex;justify-content:space-between;gap:8px;margin-bottom:12px}.heading span,.note,small{font-size:12px;color:#66758a}.live-navigation label{display:flex;align-items:center;gap:8px}.live-navigation select{min-width:0;flex:1}.live-navigation canvas{width:min(100%,calc((100dvh - var(--bench-top) - 2 * var(--pad) - 76px) * var(--ratio)));height:auto;display:block;cursor:crosshair;background:#aab4be}.live-navigation ol{padding:0;list-style:none}.live-navigation li{display:flex;gap:5px;align-items:center;margin:6px 0}.live-navigation li input{width:0;min-width:0;flex:1;padding:5px}.live-navigation li button{padding:4px 7px}.return{margin:12px 0;font-size:12px}.actions{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.live-navigation [role=alert]{color:#a52929;font-size:12px}
.map-view,.patrol-controls{min-height:0;border-radius:12px;border:1px solid var(--edge);background:white}
.map-view{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;background:#f4f7fa;padding:12px}
.patrol-controls{overflow:auto;padding:20px;font-size:14px;overflow-wrap:anywhere}
.patrol-controls :is(input:not([type=checkbox]),select,button){min-width:0;max-width:100%;border:1px solid var(--edge);border-radius:7px;padding:7px 9px;background:white;color:inherit;font:inherit}
.patrol-controls button:disabled{opacity:.52;cursor:default}
.patrol-controls button:not(:disabled):hover{border-color:var(--brand)}
.patrol-controls>button{margin-top:10px;width:100%}
.patrol-controls input[aria-label="巡检圈数"]{width:84px}
.actions{margin-top:12px;position:sticky;top:0;z-index:1;background:white;padding:6px 0}.actions button:first-child{background:var(--brand);color:white;flex:1}
.note{line-height:1.6;margin:8px 0}
@media(max-width:890px){.live-navigation{grid-template-columns:1fr;height:auto}.map-view{min-height:240px}}
</style>
