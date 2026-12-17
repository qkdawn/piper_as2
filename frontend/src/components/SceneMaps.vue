<script setup>
import {ref,watch} from 'vue'
const props=defineProps({frame:Object,send:Function})
const emit=defineEmits(['extend'])
const rows=ref([]),error=ref(''),editing=ref(''),name=ref(''),remove=ref('')
async function load(){
  try{
    const response=await fetch('/api/scene-maps')
    if(!response.ok)throw Error('无法读取地图')
    rows.value=(await response.json()).items.filter(m=>m.saved)
  }catch(e){error.value=e.message}
}
watch(()=>[props.frame.scene,props.frame.mapId],load,{immediate:true})
async function thumbnail(canvas,id){
  if(!canvas||canvas.dataset.key===id)return
  canvas.dataset.key=id
  try{
    const response=await fetch('/api/scene-maps/'+id)
    const {w,h,cells}=await response.json()
    const bytes=atob(cells)
    canvas.width=w
    canvas.height=h
    const ctx=canvas.getContext('2d'),image=ctx.createImageData(w,h)
    const colors={0:[163,199,216,255],100:[255,255,255,255],255:[21,42,63,255]}
    for(let i=0;i<w*h;i++)image.data.set(colors[bytes.charCodeAt(i)],4*((h-1-Math.floor(i/w))*w+i%w))
    ctx.putImageData(image,0,0)
  }catch{error.value='缩略图读取失败'}
}
async function change(op,mapId){
  error.value=''
  if(!await props.send(op,{mapId,mapFrame:'map',name:name.value}))return
  remove.value=editing.value=''
  await load()
}
</script>

<template>
  <div class="library">
    <small v-if="error">{{error}}</small>
    <p v-else-if="!rows.length">当前场景暂无已保存地图</p>
    <section v-for="m in rows" :key="m.mapId" :class="{chosen:m.mapId===frame.mapId}">
      <div class="summary">
        <canvas :ref="el=>thumbnail(el,m.mapId)"/>
        <div><strong>{{m.name}}</strong><small>{{m.algorithm}} · {{m.resolution*100}} cm / 格</small></div>
      </div>
      <form v-if="editing===m.mapId" @submit.prevent="change('rename_map',m.mapId)">
        <input aria-label="地图名称" v-model="name" maxlength="50" required>
        <button>保存</button><button type="button" @click="editing=''">取消</button>
      </form>
      <div v-else-if="remove===m.mapId">
        移入回收站？<button @click="change('delete_map',m.mapId)">确认删除</button><button @click="remove=''">取消</button>
      </div>
      <template v-else>
        <div>
          <button v-if="frame.mapId!==m.mapId" @click="change('load_map',m.mapId)">载入查看</button>
          <template v-else>
            <a href="/simulation#nav">使用此图巡检</a>
            <button v-if="m.extendable" @click="emit('extend',m.mapId)">继续建图</button>
          </template>
        </div>
        <div>
          <button @click="editing=m.mapId;name=m.name">重命名</button>
          <button @click="remove=m.mapId">删除</button>
        </div>
      </template>
    </section>
  </div>
</template>
<style scoped>
.library{display:grid;gap:10px;overflow:auto;max-height:48vh}
section{border:1px solid #e1e8ee;border-radius:10px;padding:10px}
section.chosen{border-color:#3872d4}
section>div,form{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px}
.summary canvas{position:static!important;width:68px!important;height:58px!important;background:#152a3f;object-fit:contain;border-radius:5px}
.summary div{flex:1;min-width:0;overflow-wrap:anywhere}
small{display:block;margin-top:4px}
input{width:125px}
a{color:#2056bc}
</style>
