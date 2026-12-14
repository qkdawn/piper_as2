<script setup>
defineProps({manual:Boolean,physics:Boolean,dashboard:{type:String,default:''}})
const emit=defineEmits(['manual','auto','experiment'])
</script>

<template>
  <div class="ws-switch simTabs" role="group" aria-label="实验模式">
    <component :is="physics?'a':'button'" :href="physics?'/simulation':null"
               :id="physics?null:'manual'" :aria-pressed="physics?null:manual" @click="emit('manual')">
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M8 5h8q4 0 5 6l1 6c.4 3-2.6 4-4.5 2L15 16H9l-2.5 3c-1.9 2-4.9 1-4.5-2l1-6q1-6 5-6ZM6 11h4M8 9v4m7-1h.2m2.3-2.5h.2"/></svg>手动遥操作
    </component>
    <component :is="physics?'a':'button'" :href="physics?'/simulation#nav':null"
               :id="physics?null:'auto'" :aria-pressed="physics?null:!manual" @click="emit('auto')">
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m3 10 18-7-7 18-3-8z"/></svg>自主导航
    </component>
    <a :id="physics?null:'experiment'" :aria-current="physics?'page':null" @click="emit('experiment')"
       :href="dashboard+'/simulation?mode=mujoco'">
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10"/></svg>MuJoCo 物理仿真
    </a>
  </div>
</template>
