<script setup>
import {nextTick,onBeforeUnmount,shallowRef,useTemplateRef} from 'vue'

const dialog=useTemplateRef('dialog')
const request=shallowRef(null)
let resolve
function finish(accepted=false){
  dialog.value?.close()
  resolve?.(accepted)
  resolve=null
  request.value=null
}
async function ask(options){
  if(request.value)return false
  request.value=options
  await nextTick()
  if(!dialog.value||!request.value)return false
  dialog.value.showModal()
  return new Promise(done=>{resolve=done})
}
function onSpace(event){
  if(request.value?.stop){
    event.preventDefault()
    stop()
  }
}
function stop(){
  const action=request.value?.stop
  finish()
  action?.()
}
onBeforeUnmount(()=>finish())
defineExpose({ask})
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="ws-modal switchPrompt" aria-labelledby="switchTitle" aria-describedby="switchEffects"
            @cancel.prevent="finish()" @keydown.space="onSpace">
      <template v-if="request">
        <h2 id="switchTitle">切换{{request.kind}}到「{{request.name}}」？</h2>
        <p id="switchEffects">{{ request.effects }}</p>
        <div>
          <button autofocus type="button" id="keepCurrent" @click="finish()">取消</button>
          <button v-if="request.stop" type="button" class="brake" @click="stop">停止</button>
          <button type="button" id="confirmSwitch" @click="finish(true)">{{request.action}}</button>
        </div>
      </template>
    </dialog>
  </Teleport>
</template>

<style scoped>
.switchPrompt{width:420px;padding:20px;overflow-wrap:anywhere}
.switchPrompt h2{font-size:16px;line-height:1.5;margin:0}
.switchPrompt p{margin:10px 0 20px;color:var(--muted)}
.switchPrompt div{display:flex;gap:8px;justify-content:flex-end}
.switchPrompt button{font:inherit;border-radius:7px;border:1px solid var(--edge);color:var(--ink);background:white;padding:5px 14px;cursor:pointer}
.switchPrompt button:hover{filter:brightness(.95)}
.switchPrompt .brake{order:-1;margin-right:auto;color:#b42318;border-color:#ffc8c3;background:#fff5f4}
.switchPrompt #confirmSwitch{background:var(--brand);border-color:var(--brand);color:white}
</style>
