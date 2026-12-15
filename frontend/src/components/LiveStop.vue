<script setup>
import {computed} from 'vue'
const {live} = defineProps({live:{type:Object,required:true}})
const status = computed(()=>live.stopping?'停止待确认':live.panel.current.paused?'动作暂停':
  live.panel.lease?(live.seatOnly?'仅限退出坐姿':'已启用控制'):'控制已锁定')
</script>

<template>
  <span class="leaseLabel" role="status" :class="{enabled:!!live.panel.lease}">{{ status }}</span>
  <button type="button" id="lockMotion" :disabled="!live.panel.lease" @click="live.lock()">停止并锁定</button>
</template>
