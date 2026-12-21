<script setup>
import {onBeforeUnmount,ref,watch} from 'vue'
import {useDevice} from '../../communication/device'
import CameraPane from '../../shared/components/CameraPane.vue'

const device=useDevice()
const external=ref(false),preview=ref(null),sources=ref([]),message=ref('')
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
  <CameraPane v-if="!external" :connected="device.connected"><slot/></CameraPane>
  <video ref="preview" v-show="external&&!message" autoplay muted playsinline aria-label="外接相机实拍"></video>
  <div v-if="external" class="viewHead">
   <span class="viewLabel">第三人称实拍</span>
   <div class="viewTools"><slot/></div>
  </div>
  <span v-if="external&&message" class="viewLabel">{{message}}</span>
  <div class="sources viewTools">
   <select v-if="external&&sources.length>1" aria-label="选择外接相机" :value="preview?.srcObject?.getVideoTracks()[0]?.getSettings().deviceId" @change="openCamera($event.target.value)">
    <option v-for="(source,i) in sources" :key="source.deviceId" :value="source.deviceId">{{source.label||'相机 '+(i+1)}}</option>
   </select>
   <button type="button" @click="external?external=false:openCamera()">{{external?'返回前置相机':'开启外接相机'}}</button>
  </div>
 </div>
</template>
<style scoped>
.patrol-camera{position:relative;min-width:0;min-height:0;background:#0b1017;display:grid;place-items:center;color:#bdd4ec;font-size:12px;overflow:hidden}
.cameraPane,video{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
.sources{position:absolute;bottom:14px;display:flex;flex-wrap:wrap;justify-content:center;gap:5px;max-width:100%}
select{max-width:100%;background:#152e48;color:#d5eaff;border:1px solid #486078;padding:5px;border-radius:5px;cursor:pointer;font:inherit}
</style>
