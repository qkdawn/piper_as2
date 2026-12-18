<script setup>
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch,nextTick} from 'vue'
import {sensorRequest} from '../workspace.js'
import NavigationExecution from './NavigationExecution.js'
const live=inject('live',null)
const calibration=ref(['','','','','','',''])
const calibrationNames=['x','y','z','qx','qy','qz','qw']
const needsCalibration=computed(()=>!state.value.frameCalibration||
 state.value.runtime?.requirements?.includes('AS2_NAV_BASE_FROM_BODY'))
async function saveCalibration(){
 if(busy.value)return
 busy.value=true;error.value=''
 try{
  if(calibration.value.some(v=>v===''||v===null||!Number.isFinite(Number(v))))throw Error('请填写七项实测安装参数')
  const reply=await sensorRequest('/api/navigation/control',{op:'configure_frames',transform:calibration.value.map(Number)})
  if(reply.error)throw Error(reply.error)
  state.value=reply
  await refresh()
 }catch(e){error.value=e.message}finally{busy.value=false}
}
const maps=shallowRef([]),mapId=ref(''),grid=shallowRef(null),canvas=ref(null)
const state=shallowRef({available:false,phase:'offline'}),error=ref(''),busy=ref(false),points=ref([]),returnHome=ref(true),home=ref(null)
const pendingCommand=shallowRef(null)
const loops=ref(1)
const taskPresent=computed(()=>Array.isArray(state.value.waypoints)&&state.value.waypoints.length>0&&['running','starting','paused','failed','canceling','returning'].includes(state.value.phase))
const active=computed(()=>['running','starting','canceling','returning'].includes(state.value.phase))
const loading=computed(()=>['uploading','loading','localizing'].includes(state.value.phase))
const labels={uploading:'正在传输地图',loading:'正在加载地图',localizing:'正在自动定位',idle:'待巡检',failed:'未完成',stopped:'已停止',offline:'机载导航未连接',ready:'待命',running:'巡检中',starting:'正在启动',paused:'已暂停',arrived:'已完成',blocked:'未完成',error:'运行异常',canceled:'已停止',stopped:'已停止',returning:'返航中',canceling:'正在停车'}
let timer,disposed=false,polling=false
async function refresh(){
 if(polling)return
 polling=true
 try{
  const next=await sensorRequest('/api/navigation/state',undefined,5000)
  const pending=pendingCommand.value
  if(pending&&(next.ack===pending.id||(pending.epoch&&next.epoch&&pending.epoch!==next.epoch)))pendingCommand.value=null
  state.value=next
 }catch(e){state.value={available:false,phase:'offline',note:e.message}}finally{polling=false}
}
async function loadMap(){
 if(!mapId.value||busy.value||taskPresent.value||active.value)return
 busy.value=true;error.value=''
 try{state.value=await sensorRequest('/api/navigation/control',{op:'load_map',mapId:mapId.value});await refresh()}catch(e){error.value=e.message}finally{busy.value=false}
}
watch(()=>[mapId.value,state.value.connected,state.value.epoch],([id,connected,epoch])=>{if(id&&connected&&epoch&&state.value.mapId!==id&&!loading.value&&!taskPresent.value&&!active.value)loadMap()})
async function mapList(){try{maps.value=(await sensorRequest('/sensors/maps/list')).filter(m=>m.hasGrid!==false&&!String(m.source||'').startsWith('sim-')&&!m.simulation);if(!mapId.value)mapId.value=state.value.mapId||maps.value[0]?.id||''}catch(e){error.value=e.message}}
watch(mapId,async id=>{
 points.value=[];grid.value=null;error.value=''
 if(!id)return
 try{const item=await sensorRequest('/sensors/maps/grid?id='+encodeURIComponent(id));if(mapId.value!==id)return;grid.value=item;await nextTick();draw()}catch(e){error.value=e.message}
})
function draw(){
 const g=grid.value,c=canvas.value
 if(!g||!c)return
 c.width=g.width;c.height=g.height
 const ctx=c.getContext('2d'),image=ctx.createImageData(g.width,g.height)
 for(let i=0;i<g.pixels.length;i++){const v=g.pixels[i],color=v===0?[75,86,101,255]:v===254?[235,240,245,255]:[170,180,190,255];image.data.set(color,4*((g.height-1-Math.floor(i/g.width))*g.width+i%g.width))}
 ctx.putImageData(image,0,0)
 const at=p=>{const dx=p[0]-g.origin[0],dy=p[1]-g.origin[1],a=g.yaw||0;return [(dx*Math.cos(a)+dy*Math.sin(a))/g.resolution,g.height-(-dx*Math.sin(a)+dy*Math.cos(a))/g.resolution]}
 const line=state.value.mapId===mapId.value?state.value.path:[]
 if(line?.length){ctx.strokeStyle='#168ace';ctx.lineWidth=2;ctx.beginPath();line.forEach((p,i)=>{const [x,y]=at(p);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()}
 const route=taskPresent.value?state.value.waypoints:points.value
 route.forEach((p,i)=>{const [x,y]=at(p);ctx.fillStyle='#1477db';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.font='12px sans-serif';ctx.fillText(String(i+1),x+5,y-4)})
 if(state.value.mapId===mapId.value&&state.value.pose){const p=state.value.pose,[x,y]=at(p);ctx.fillStyle='#d47020';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.strokeStyle='#d47020';ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+10*Math.cos(p[2]),y-10*Math.sin(p[2]));ctx.stroke()}
}
function pick(event){
 if(active.value||taskPresent.value||!grid.value)return
 const g=grid.value,b=canvas.value.getBoundingClientRect()
 const u=(event.clientX-b.left)/b.width*g.width*g.resolution,v=(1-(event.clientY-b.top)/b.height)*g.height*g.resolution,a=g.yaw||0
 points.value.push([+(g.origin[0]+u*Math.cos(a)-v*Math.sin(a)).toFixed(3),+(g.origin[1]+u*Math.sin(a)+v*Math.cos(a)).toFixed(3),null])
}
watch(()=>[state.value.epoch,state.value.mapId,taskPresent.value],()=>{if(taskPresent.value&&state.value.mapId)mapId.value=state.value.mapId;home.value=state.value.home?.slice()||home.value})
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
   home.value=state.value.pose?.slice()
   Object.assign(body,{mapId:mapId.value,waypoints:points.value.map(([x,y,a])=>[x,y,a===null||a===''?null:Number(a)*Math.PI/180])})
   if(loops.value!==1)body.loops=loops.value
   if(returnHome.value){if(!home.value)throw Error('等待机载定位后可设置返航');body.returnPose=home.value}
  }
  if(['start','resume','return'].includes(op)&&live?.panel.lease)await live.lock(true)
  const reply=await sensorRequest('/api/navigation/control',body)
  if(reply.error)throw Error(reply.error)
  state.value=reply
  pendingCommand.value=reply.pending&&reply.ack!==reply.pending?{id:reply.pending,epoch:reply.epoch}:null
  await refresh()
 }catch(e){error.value=e.message}finally{busy.value=false}
}
onMounted(async()=>{await refresh();await mapList();if(!disposed)timer=setInterval(refresh,1000)})
onBeforeUnmount(()=>{disposed=true;clearInterval(timer)})
</script>

<template>
 <section class="live-navigation" aria-label="真机导航巡检">
  <div class="heading"><strong>导航巡检</strong><span>{{labels[state.phase]||state.phase}}</span></div>
  <p v-if="state.note" class="note" role="status">{{state.note}}</p>
  <label>地图 <select v-model="mapId" :disabled="active||taskPresent||busy" aria-label="巡检地图"><option value="">选择已保存地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select></label>
  <button :disabled="busy||active||taskPresent||loading||!mapId||!state.connected" @click="loadMap">加载地图并定位</button>
  <p v-if="!maps.length" class="note">暂无地图，请先前往采集建图保存地图。</p>
  <canvas v-if="grid" ref="canvas" aria-label="点击地图添加巡检点" @click="pick"/>
  <p v-if="grid" class="note">点击地图添加巡检点，坐标单位为米。朝向留空可自由停靠。</p>
  <ol v-if="!taskPresent">
   <li v-for="(p,i) in points" :key="i"><span>{{i+1}}</span><input v-model.number="p[0]" type="number" step="0.01" :disabled="active" :aria-label="'第'+(i+1)+'站 X'"><input v-model.number="p[1]" type="number" step="0.01" :disabled="active" :aria-label="'第'+(i+1)+'站 Y'"><input v-model="p[2]" type="number" step="1" placeholder="朝向 °" :disabled="active" :aria-label="'第'+(i+1)+'站朝向'"><button :disabled="active" @click="points.splice(i,1)" :aria-label="'删除第'+(i+1)+'站'">×</button></li>
  </ol>
  <button v-if="mapId&&!active&&!taskPresent" @click="points.push([0,0,null])">添加巡检点</button>
  <label v-if="!taskPresent" class="return"><input v-model="returnHome" type="checkbox" :disabled="active">完成后返回本次起点和朝向</label>
  <label v-if="!taskPresent">圈数 <input v-model.number="loops" type="number" min="1" step="1" :disabled="active||busy" aria-label="巡检圈数"></label>
  <div class="actions">
   <button v-if="!taskPresent" :disabled="busy||active||loading||!state.available||state.mapId!==mapId||!points.length" @click="send('start')">开始巡检</button>
   <button v-if="active" :disabled="busy" @click="send('pause')">暂停</button>
   <button v-if="['paused','failed'].includes(state.phase)" :disabled="busy||!state.available" @click="send('resume')">继续</button>
   <button :disabled="busy||!state.connected" @click="send('stop')">停止</button>
   <button :disabled="busy||!state.available" @click="send('return')">返航</button>
  </div>
  <NavigationExecution :state="state"/>
  <p v-if="pendingCommand" role="status" class="note">指令已发送，等待机载确认</p>
  <details v-if="needsCalibration" class="frame-calibration">
   <summary>安装参数</summary>
   <p class="note">机身至雷达 IMU 的实测安装参数。平移单位为米，旋转为四元数 XYZW。</p>
   <div class="frame-fields">
    <label v-for="(name,i) in calibrationNames" :key="name">{{name}}<input v-model="calibration[i]" type="number" step="any" :aria-label="'安装参数 '+name" :disabled="busy||active||state.phase==='paused'||state.cancelling"></label>
   </div>
   <button :disabled="busy||active||state.cancelling||!state.connected" @click="saveCalibration">保存安装参数</button>
  </details>
  <p v-if="error" role="alert">{{error}}</p>
 </section>
</template>
<style scoped>
.live-navigation{padding:16px 0;border-top:1px solid #dce2ea}.heading{display:flex;justify-content:space-between;gap:8px;margin-bottom:12px}.heading span,.note,small{font-size:12px;color:#66758a}.live-navigation label{display:flex;align-items:center;gap:8px}.live-navigation select{min-width:0;flex:1}.live-navigation canvas{width:100%;height:auto;display:block;margin:12px 0;cursor:crosshair;background:#aab4be}.live-navigation ol{padding:0;list-style:none}.live-navigation li{display:flex;gap:5px;align-items:center;margin:6px 0}.live-navigation li input{width:0;min-width:0;flex:1;padding:5px}.live-navigation li button{padding:4px 7px}.return{margin:12px 0;font-size:12px}.actions{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.frame-calibration{margin-top:14px}.frame-calibration summary{cursor:pointer;font-size:12px}.frame-fields{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:10px 0}.frame-fields label{display:flex;flex-direction:column;align-items:stretch;font-size:12px}.frame-fields input{min-width:0;width:100%;box-sizing:border-box}.live-navigation [role=alert]{color:#a52929;font-size:12px}
</style>
