<script setup>
import {computed, ref, watch} from 'vue'
import MapSave from './MapSave.vue'
import {manualSurvey, settled} from '../composables/useSimulationControl.js'

const props=defineProps({
  visible:Boolean, frame:Object, sceneName:String, blocked:Boolean, review:Boolean,
  recorder:Object, recordable:Boolean, access:Object, send:Function, archive:Object, records:String,
})
const full=defineModel('full',{type:Boolean,default:false})
const emit=defineEmits(['leave'])
const slam=ref(true), raw=ref(false), method=ref('survey')
const starting=ref(''), saving=ref(false), name=ref(''), completed=ref(''), stored=ref('')
const dismissed=ref('')
const recording=computed(()=>props.recorder?.active)
const mapping=computed(()=>props.frame.phase==='mapping')
const manual=computed(()=>manualSurvey(props.frame))
const finishing=computed(()=>props.frame.saving||!!props.access.state.saving||props.access.state.waiting?.intent==='save')
const result=computed(()=>!!completed.value&&completed.value===props.frame.mapId&&!!props.frame.map&&!mapping.value)
const saved=computed(()=>result.value&&(props.frame.mapSaved||stored.value===completed.value))
const allowed=computed(()=>{
  const s=props.frame
  if(props.blocked||starting.value||recording.value||mapping.value||!raw.value&&!slam.value)return false
  if(!s.active)return true
  if(!slam.value)return props.recordable
  return ['unmapped','ready','arrived'].includes(s.phase)&&settled(s)&&!props.access.state.granted&&!props.access.state.waiting
})
const description=computed(()=>manual.value?'手动遥控':mapping.value?'自动扫描':'仅录制')

// Wait for the requested session to produce its own first frame. Never
// append the previous map to a new survey or arm recording on a page return.
watch(()=>props.visible,show=>{if(!show)starting.value=''})
watch(()=>props.frame,(s,prev)=>{
  if(s.scene!==prev?.scene||s.sceneVersion!==prev?.sceneVersion){
    dismissed.value=completed.value=stored.value=starting.value=''
  }
  if(s.phase==='error'||s.phase==='stopping'||s.phase==='offline'&&prev?.active)starting.value=''
  if(mapping.value){
    dismissed.value=completed.value=stored.value=''
    if(prev?.phase!=='mapping'){
      method.value=manual.value?'survey':'rebuild'
      slam.value=true
    }
  }
  if(starting.value&&props.recordable&&(starting.value==='launch'||mapping.value)){
    if(raw.value)props.recorder?.start()
    starting.value=''
  }
  if(prev?.phase==='mapping'&&s.phase!=='mapping'&&s.phase!=='boot')props.recorder?.stop()
  if(s.mapId&&s.map&&s.mapFrame==='map'&&s.phase!=='mapping'&&s.mapId!==completed.value&&s.mapId!==dismissed.value&&
     (prev?.phase==='mapping'||s.mapSaved===false)){
    completed.value=s.mapId
    name.value=s.mapName||props.sceneName+' · '+new Date().toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
  }
},{flush:'post',immediate:true})
async function start(){
  if(!allowed.value)return
  if(!slam.value&&props.frame.active)return props.recorder.start()
  props.access.release()
  const op=slam.value?method.value:'launch'
  starting.value=op
  if(!await props.send(op))starting.value=''
}
function end(){
  if(finishing.value)return
  if(!mapping.value)return props.recorder.stop()
  if(manual.value)props.access.save()
  else props.send('save_map')
}
async function save(value){
  if(saving.value||saved.value||!result.value)return
  saving.value=true
  const mapId=completed.value
  try{
    if(await props.send('store_map',{name:value,mapId,mapFrame:'map'})){
      stored.value=mapId
      name.value=value
    }
  }finally{saving.value=false}
}
</script>

<template>
  <article class="surveySettings" v-show="visible">
    <div class="bar">
      <b>{{ review?'采集回放':result&&!recording?'建图完成':mapping||recording?'正在采集':'采集设置' }}</b>
      <div class="captureLinks">
        <span id="surveyRecent"></span>
        <a :href="records+(archive?.saved?'view/'+archive.id:'library')" @click="emit('leave')">{{archive?.saved?'查看记录':'数据'}}</a>
      </div>
    </div>
    <div class="form">
      <template v-if="visible&&!review">
        <template v-if="mapping||recording">
          <div class="surveyLine">
            <span>{{description}}</span>
            <small v-if="recording">原始数据 · {{archive?.frames||0}} 帧</small>
            <small v-else>{{frame.surveyPaused?'已暂停':frame.localization||'建图中'}}</small>
          </div>
          <div class="surveyLine">
            <button v-if="mapping&&!manual&&frame.surveyPaused" id="resumeSurvey" :disabled="blocked||finishing" @click="send('resume')">继续扫描</button>
            <button id="capture" class="on" :disabled="mapping&&(finishing||!frame.map||manual&&!access.canSave.value||!manual&&blocked)" @click="end">
              {{finishing?'正在生成地图…':'结束采集'}}
            </button>
          </div>
        </template>
        <template v-else-if="result">
          <MapSave v-model="name" :saved="saved" :busy="saving" @save="save"/>
          <div class="surveyLine">
            <small>{{frame.map.w}} × {{frame.map.h}} · {{Math.round(frame.map.res*100)}} cm / 格</small>
            <button class="again" :disabled="saving" @click="dismissed=completed;completed=''">再次采集</button>
          </div>
        </template>
        <template v-else>
          <fieldset :disabled="!!starting">
            <div class="surveyLine options">
              <label><input id="surveySlam" type="checkbox" v-model="slam">SLAM 建图</label>
              <label><input id="surveyRaw" type="checkbox" v-model="raw">保存原始数据</label>
            </div>
            <div class="surveyLine" v-if="slam">
              <label for="surveyMethod">采集方式</label>
              <select id="surveyMethod" v-model="method">
                <option value="survey">手动遥控</option>
                <option value="rebuild">自动扫描</option>
              </select>
              <small title="导航栅格分辨率">5 cm / 格</small>
            </div>
            <div class="surveyLine" v-if="raw">
              <label for="surveyContents">录制内容</label>
              <select id="surveyContents" v-model="full">
                <option :value="false">激光、位姿和地图</option>
                <option :value="true">加录代价图和定位粒子</option>
              </select>
            </div>
          </fieldset>
          <small v-if="!slam&&!raw">请选择建图或保存原始数据</small>
          <small v-else-if="slam&&access.state.granted">请先停止并锁定控制</small>
          <small v-else-if="slam&&method==='rebuild'">开始后将沿预设路线自动行走</small>
          <button id="capture" class="primary" :disabled="!allowed" @click="start">{{starting?'正在启动…':'开始采集'}}</button>
        </template>
        <a v-if="!recording&&archive?.saved&&archive.frames>=3" id="rebuildRecord" :href="records+'map/offline/'+archive.id" @click="emit('leave')">从记录建图</a>
      </template>
      <div id="surveyNotice"></div>
    </div>
  </article>
</template>
