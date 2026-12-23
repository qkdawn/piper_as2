<script setup>
import {SvgIcon} from '../../app/workspace.js'
defineProps({manual:Boolean,zoomOnly:Boolean})
const tool=defineModel('tool')
const emit=defineEmits(['fit','magnify'])
</script>

<template>
  <div class="mapZoom" role="group" aria-label="地图操作">
  <template v-if="!zoomOnly">
  <button id="pick" :hidden="manual" :aria-pressed="tool==='pick'" @click="tool='pick'"  title="选择目标" aria-label="选择目标"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/><path d="M12 1v6m0 10v6M1 12h6m10 0h6"/></svg></button>
  <button id="pan" :aria-pressed="manual||tool==='pan'" @click="tool='pan'"  title="平移" aria-label="平移"><svg viewBox="0 0 24 24"><path d="M2 12h20M12 2v20M5 9l-3 3 3 3m14-6 3 3-3 3M9 5l3-3 3 3M9 19l3 3 3-3"/></svg></button>
  </template>
  <slot/>
  <button id="plus" @click="emit('magnify',1.25)" title="放大" aria-label="放大">+</button><button id="minus" @click="emit('magnify',.8)" title="缩小" aria-label="缩小">−</button>
  <button id="fit" @click="emit('fit')" title="视图复位" aria-label="视图复位"><SvgIcon name="reset"/></button>
  </div>
</template>
