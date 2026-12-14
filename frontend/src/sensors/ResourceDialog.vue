<script setup>
import {computed,inject,nextTick,ref,shallowRef,watch} from 'vue'
import {SvgIcon,sensorRequest} from '../workspace.js'
import {bytes} from './library.js'

const props=defineProps({storage:Object})
const emit=defineEmits(['notify','refresh'])
const layout=inject('layout')
const dialog=ref(),input=ref(),files=ref(),folders=ref()
const op=ref(''),rows=shallowRef([]),value=ref(''),keep=ref(false)
const busy=ref(false),error=ref(''),progress=ref(''),groups=ref(new Map())
const labels={rename:'重命名',import:'导入数据',export:'导出数据',trash:'移入回收站',restore:'恢复',purge:'永久删除',configure:'数据与存储'}
const accept=computed(()=>({import:'确认导入',export:'导出',configure:'保存',rename:'保存'})[op.value]||labels[op.value])
const name=computed(()=>rows.value.length>1?rows.value.length+' 项资源':rows.value[0]?.name)
const total=list=>bytes(list.reduce((sum,x)=>sum+x.size,0))
const formats=computed(()=>{
  const r=rows.value[0]
  if(rows.value.length!==1)return {}
  if(r.type==='bag')return {imu:'IMU · CSV',ply:'点云 · PLY',pcd:'点云 · PCD',quality:'质量报告 · JSON'}
  if(r.type==='sim')return {track:'轨迹 · CSV',params:'实验参数 · JSON',stats:'运行指标 · JSON'}
  return {...(r.hasGrid?{grid:'栅格 · '+r.format,metadata:'地图属性 · JSON'}:{}),
    ...(r.cloudFormat?{[r.cloudFormat]:'点云 · '+r.cloudFormat.toUpperCase()}:{})}
})
function open(operation,selected=[]){
  if(operation==='purge'&&!selected.length)return
  op.value=operation
  rows.value=selected
  error.value=progress.value=''
  groups.value.clear()
  keep.value=false
  value.value=operation==='rename'?name.value.replaceAll(':','-'):operation==='configure'?props.storage.path:'raw'
  dialog.value.showModal()
  nextTick(()=>input.value?.select())
}
defineExpose({open})
function add(list){
  for(const file of list){
    const key=/\.zip$/i.test(file.name)?file.name.slice(0,-4):file.webkitRelativePath?.split('/')[0]||
      (/\.(ply|pcd)$/i.test(file.name)?file.name.slice(0,100):'本地导入')
    if(!groups.value.has(key))groups.value.set(key,[])
    groups.value.get(key).push(file)
  }
}
const jobs=new Set()
watch(()=>layout.tasks,tasks=>{
  for(const task of tasks||[]){
    if(!jobs.has(task.id)||['处理中','等待'].includes(task.phase))continue
    jobs.delete(task.id)
    if(task.download){
      const link=document.createElement('a')
      link.href=task.download
      link.download=''
      link.click()
    }
    emit('refresh')
    emit('notify',task.error||task.title+' · '+task.phase)
  }
},{deep:true})
async function send(payload){
  const result=await sensorRequest('./resources',payload)
  if(result.id){
    jobs.add(result.id)
    emit('notify','任务已加入队列')
  }else emit('refresh')
}
async function submit(operation){
  if(busy.value)return
  busy.value=true
  error.value=''
  try{
    if(operation==='import'){
      if(!groups.value.size)throw Error('请选择资源文件')
      for(const [name,list] of groups.value){
        const upload=crypto.randomUUID().replaceAll('-','')
        for(const file of list){
          progress.value='正在复制 '+file.name
          const response=await fetch('./resources/upload?id='+upload+'&name='+encodeURIComponent(file.name),{method:'POST',body:file})
          if(!response.ok)throw Error((await response.json()).error)
        }
        await send({op:'import',upload,name,keep:keep.value})
        groups.value.delete(name)
      }
    }else if(operation==='configure'){
      if(value.value!==props.storage.path)await send({op:'configure',path:value.value})
    }else{
      const ids=rows.value.map(x=>x.id)
      const extra={rename:{name:value.value},export:{format:value.value},purge:{confirm:ids}}
      await send({op:operation,ids,...extra[operation]})
    }
    dialog.value.close()
  }catch(e){error.value=e.message}
  finally{busy.value=false;progress.value=''}
}
</script>

<template>
<dialog ref="dialog" class="ws-modal dcModal" :aria-label="labels[op]" @cancel="busy&&$event.preventDefault()">
  <div class="ws-heading"><h2>{{ labels[op] }}</h2>
    <button class="ws-tool" aria-label="关闭" :disabled="busy" @click="dialog.close()"><SvgIcon name="close"/></button>
  </div>
  <template v-if="op==='import'">
    <div class="dcDrop" @dragover.prevent @drop.prevent="add($event.dataTransfer.files)">
      <div>{{ progress||'拖放录包、地图或仿真记录到这里' }}</div>
      <input type="file" hidden multiple ref="files" @change="add(files.files);files.value=''">
      <input type="file" hidden multiple webkitdirectory ref="folders" @change="add(folders.files);folders.value=''">
      <button :disabled="busy" @click="files.click()">选择文件</button>
      <button :disabled="busy" @click="folders.click()">选择文件夹</button>
    </div>
    <div v-for="[key,list] in groups" :key="key" class="dcLine">
      <span>{{ key }} · {{ list.length }} 个文件</span><small>{{ total(list) }}</small>
      <button class="ws-tool" aria-label="移除" :disabled="busy" @click="groups.delete(key)"><SvgIcon name="close"/></button>
    </div>
    <label><input type="checkbox" v-model="keep"> 同名时保留两份</label>
  </template>
  <template v-else-if="op==='configure'">
    <b>新资源存储目录</b><input ref="input" aria-label="存储目录" v-model="value">
    <dl><dt>资源总量</dt><dd>{{ bytes(storage.used) }}</dd><dt>当前磁盘可用</dt><dd>{{ bytes(storage.free) }}</dd>
      <dt>索引缓存</dt><dd>{{ bytes(storage.cache) }}</dd></dl>
    <button :disabled="busy" @click="submit('clear')">清理索引和导出缓存</button>
  </template>
  <input v-else-if="op==='rename'" ref="input" v-model="value" maxlength="100" aria-label="显示名称" @keydown.enter="!$event.isComposing&&submit(op)">
  <template v-else-if="op==='export'">
    <b>{{ name }}</b><select v-model="value" aria-label="导出格式"><option value="raw">完整原始数据 · ZIP</option>
      <option v-for="(title,key) in formats" :value="key" :key="key">{{ title }}</option></select>
  </template>
  <template v-else>
    <p>确认{{ labels[op] }}「{{ name }}」？</p>
    <b v-if="op==='purge'" class="error">将释放 {{ total(rows) }}，此操作无法撤销。</b>
    <span v-if="op==='trash'&&rows.some(x=>x.type==='bag')">关联的地图将继续保留。</span>
  </template>
  <div class="error" role="alert">{{ error }}</div>
  <div class="dcActions"><button :disabled="busy" @click="dialog.close()">取消</button>
    <button class="dcPrimary" :disabled="busy" @click="submit(op)">{{ accept }}</button></div>
</dialog>
</template>
