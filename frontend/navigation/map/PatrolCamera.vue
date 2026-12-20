<script setup>
import {computed,onBeforeUnmount,ref,watch} from 'vue'
import {useDevice} from '../../communication/device'
import {useVideo} from '../../communication/useVideo'

const device=useDevice()
const external=ref(false),preview=ref(null),sources=ref([]),message=ref('')
const {visible,status,label,toggle}=useVideo(computed(()=>!external.value&&device.connected))
let generation=0
function closeCamera(){
 generation++
 const el=preview.value
 el?.srcObject?.getTracks().forEach(track=>track.stop())
 if(el)el.srcObject=null
}
async function openCamera(id){
 closeCamera()
 external.value=true
 message.value='等待相机授权'
 const request=generation
 try{
  const media=navigator.mediaDevices
  const stream=await media.getUserMedia({audio:false,video:id?{deviceId:{exact:id}}:true})
  if(request!==generation){stream.getTracks().forEach(track=>track.stop());return}
  preview.value.srcObject=stream
  const track=stream.getVideoTracks()[0]
  track.onended=()=>{if(request===generation)message.value='相机已断开'}
  message.value=''
  const list=await media.enumerateDevices()
  if(request===generation)sources.value=list.filter(d=>d.kind==='videoinput')
 }catch{
  if(request===generation&&!preview.value.srcObject)message.value='无法打开相机，请检查设备和权限'
 }
}
watch(external,on=>{if(!on)closeCamera()})
onBeforeUnmount(closeCamera)
</script>
<template>
 <div class="patrol-camera">
  <video ref="video" v-show="!external&&visible" autoplay muted playsinline aria-label="机载前置相机"></video>
  <video ref="preview" v-show="external&&!message" autoplay muted playsinline aria-label="外接相机实拍"></video>
  <b>{{external?'第三人称实拍':'机载前视'}}</b>
  <span v-if="external?message:!visible||status!=='实时'">{{external?message:status}}</span>
  <div class="sources">
   <select v-if="external&&sources.length>1" aria-label="选择外接相机" :value="preview?.srcObject?.getVideoTracks()[0]?.getSettings().deviceId" @change="openCamera($event.target.value)">
    <option v-for="(source,i) in sources" :key="source.deviceId" :value="source.deviceId">{{source.label||'相机 '+(i+1)}}</option>
   </select>
   <button v-if="!external&&device.connected" type="button" @click="toggle">{{label}}</button>
   <button type="button" @click="external?external=false:openCamera()">{{external?'返回机载前视':'开启外接相机'}}</button>
  </div>
 </div>
</template>
<style scoped>
.patrol-camera{position:relative;min-width:0;min-height:0;background:#071220;display:grid;place-items:center;color:#bdd4ec;font-size:12px;overflow:hidden}
video{position:absolute;width:100%;height:100%;object-fit:contain}
b,.sources,span{position:absolute;padding:6px 9px;background:#0b1d32e6;border-radius:5px}
b{left:9px;top:9px;color:#edf6ff;font-size:13px}
.sources{bottom:6px;display:flex;flex-wrap:wrap;justify-content:center;gap:5px;max-width:100%}
button,select{max-width:100%;background:#152e48;color:#d5eaff;border:1px solid #486078;padding:5px;border-radius:5px;cursor:pointer;font:inherit}
</style>
