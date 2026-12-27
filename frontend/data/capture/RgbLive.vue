<script setup>
import {computed,onMounted,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
import {Maximize,LocateFixed} from '@lucide/vue'
import Button from '../../shared/ui/Button.vue'
import {rgbScene,unpackRgb} from '../../perception/cloud/rgbReplay.js'

const props=defineProps({task:Object,archive:String,visible:Boolean,toolbar:String})
const host=ref(),saved=shallowRef(null)
const source=computed(()=>props.archive?saved.value:props.task)
const frames=ref(0),points=ref(0),stamp=ref(0n),issue=ref(''),following=ref(false)
const refresh=ref(0),accumulated=ref(0),receiveHz=ref(0)
const active=computed(()=>source.value?.phase==='recording'&&!source.value.error)
const received=computed(()=>source.value?.rgbReceived||0)
const total=computed(()=>Math.max(frames.value,received.value,source.value?.rgbFrames||0))
const behind=computed(()=>Math.max(0,total.value-frames.value))
const lag=computed(()=>{
  const latest=source.value?.rgbTime||source.value?.rgbStamp
  if(!stamp.value||!latest)return '—'
  return Math.max(0,Number(BigInt(latest)-stamp.value)/1e9+(source.value.rgbAge||0)).toFixed(2)+' s'
})
const verified=computed(()=>source.value?.rgbVerified&&frames.value===received.value&&
  points.value===source.value.rgbReceivedPoints&&stamp.value===BigInt(source.value.rgbStamp))
const warning=computed(()=>source.value?.phase==='offline'?'连接已中断，保留上次画面':issue.value||source.value?.rgbError||
  (source.value?.rgbVerified&&frames.value===received.value&&!verified.value?'真彩累计与存档不一致':''))
const pending=computed(()=>props.archive?'正在读取真彩存档':active.value?
  source.value?.rgbFrames?'正在接收真彩点云':'等待首帧真彩点云':'等待开始建图')
const request=new AbortController()
let scene,timer,fetching=false,ready=false
let redraws=0,previous=0,priorReceived=received.value,lastSample=performance.now(),metrics
function sample(){
  const now=performance.now(),seconds=(now-lastSample)/1000
  refresh.value=Math.round(redraws/seconds)
  receiveHz.value=Math.max(0,(received.value-priorReceived)/seconds).toFixed(1)
  priorReceived=received.value
  accumulated.value=((frames.value-previous)/seconds).toFixed(1)
  previous=frames.value
  redraws=0
  lastSample=now
}
const signal=request.signal
const table=Uint32Array.from({length:256},(_,n)=>{
  for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0)
  return n
})
function parse(buffer,seq){
  const bytes=new Uint8Array(buffer),header=new DataView(buffer)
  const count=header.getUint32(16,true),time=header.getBigUint64(8,true)
  if(header.getUint32(0,false)!==0x52474231||header.getUint32(4,true)!==seq||
      !count||buffer.byteLength!==40+count*15||time<=stamp.value)throw Error('真彩帧顺序或点数错误')
  let crc=-1
  for(let i=0;i<36;i++)crc=table[(crc^bytes[i])&255]^(crc>>>8)
  for(let i=40;i<bytes.length;i++)crc=table[(crc^bytes[i])&255]^(crc>>>8)
  if((~crc>>>0)!==header.getUint32(36,true))throw Error('XYZ/RGB 字节校验失败')
  return {time,count,position:[20,24,28].map(i=>header.getFloat32(i,true)),...unpackRgb(bytes.subarray(40))}
}
function schedule(delay){
  clearTimeout(timer)
  if(!signal.aborted&&props.visible)timer=setTimeout(next,delay)
}
async function next(){
  if(!ready||fetching||!props.visible||signal.aborted||verified.value)return
  const task=source.value
  if(!task?.job||!task.level||!received.value||task.phase==='offline'||
    task.rgbIncomplete&&frames.value>=received.value)return
  fetching=true
  let delay=0
  try{
    const seq=frames.value+1
    const response=await fetch('/api/capture/livo/'+encodeURIComponent(task.job)+'/'+seq,{signal})
    if(response.status===204){issue.value='';delay=60;return}
    if(!response.ok)throw Error('真彩帧读取失败')
    const frame=parse(await response.arrayBuffer(),seq)
    if(signal.aborted)return
    scene??=rgbScene(host.value,{level:task.level,onDraw:()=>redraws++})
    scene.append(frame)
    scene.show(seq-1,active.value)
    frames.value=seq
    stamp.value=frame.time
    points.value+=frame.count
    issue.value=''
  }catch(e){
    if(!signal.aborted)issue.value=e.message+'，正在重读第 '+(frames.value+1)+' 帧'
    delay=1000
  }finally{
    fetching=false
    schedule(delay)
  }
}
function overview(){
  scene?.reset(true)
  following.value=false
}
function follow(){
  following.value=!following.value
  scene?.follow(following.value)
}
watch(active,on=>{if(frames.value)scene?.show(frames.value-1,on)})
watch([()=>props.visible,()=>!!received.value,()=>source.value?.phase],()=>schedule(0))
onMounted(async()=>{
  if(props.archive){
    try{
      const result=await fetch('/api/capture/livo/'+encodeURIComponent(props.archive),{signal})
      if(!result.ok)throw Error('未找到真彩存档')
      const info=await result.json()
      if(!info.rgbVerified&&!info.rgbIncomplete)throw Error('真彩存档尚未完成同步')
      saved.value=info
    }catch(e){issue.value=e.message;return}
  }
  ready=true
  if(!props.archive)metrics=setInterval(sample,1000)
  next()
})
onBeforeUnmount(()=>{
  request.abort()
  clearInterval(metrics)
  clearTimeout(timer)
  scene?.dispose()
})
</script>

<template>
  <div class="rgbSurface" ref="host">
    <div v-if="!frames&&!warning" class="pending">{{ pending }}</div>
    <div class="readout">
      <strong v-if="warning" role="alert">{{ warning }}</strong>
      <div><b>FAST-LIVO2</b>
        <template v-if="total">
          <span>{{ points.toLocaleString() }} 点</span>
          <span>{{ frames }} / {{ total }} 帧</span>
          <span v-if="verified">已校验</span>
          <template v-else-if="!archive&&source.phase!=='offline'">
            <span>积压 {{ behind }} 帧</span>
            <span>延迟 {{ lag }}</span>
          </template>
        </template>
      </div>
      <div v-if="active&&frames">
        <span>接收 {{ receiveHz }} 帧/秒</span>
        <span>累计 {{ accumulated }} 帧/秒</span>
        <span>绘制 {{ refresh }} 次/秒</span>
      </div>
    </div>
  </div>
  <Teleport defer :to="toolbar||'body'" :disabled="!toolbar">
    <div class="tools" :class="{floating:!toolbar}" v-if="frames">
      <Button variant="ghost" size="icon-sm" title="全景斜俯视" aria-label="全景斜俯视" @click="overview"><Maximize/></Button>
      <Button v-if="!archive" variant="ghost" size="icon-sm" title="跟随机器狗" aria-label="跟随机器狗" :aria-pressed="following" @click="follow"><LocateFixed/></Button>
    </div>
  </Teleport>
</template>

<style scoped>
.rgbSurface{position:absolute;inset:0;background:black;color:white;cursor:grab;touch-action:none}
.rgbSurface:active{cursor:grabbing}
.rgbSurface :deep(canvas){width:100%;height:100%;display:block}
.readout,.pending{position:absolute;pointer-events:none;font-size:13px;color:#d4d8de}
.pending{inset:50% auto auto 50%;transform:translate(-50%,-50%)}
.readout{left:14px;bottom:12px;max-width:calc(100% - 28px);font-variant-numeric:tabular-nums;line-height:1.75;background:#000b;padding:3px 8px;border-radius:5px}
.readout div{display:flex;align-items:center;flex-wrap:wrap;gap:0 14px}
.readout b{color:white;font-weight:600}
.readout strong{color:#ffce89;font-weight:500}
.tools{display:flex;gap:3px;align-items:center}
.floating{position:absolute;top:14px;right:14px;background:#15161bd9;border-radius:8px;color:white}
</style>
