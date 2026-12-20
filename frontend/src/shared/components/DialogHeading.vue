<script setup>
import {SvgIcon} from '../../app/workspace.js'

defineProps({title:{type:String,required:true},closeLabel:{type:String,default:'关闭'},busy:Boolean})
defineEmits(['close'])
</script>

<template>
  <div class="ws-heading">
    <h2>{{ title }}</h2>
    <slot/>
    <button type="button" class="ws-tool" :title="closeLabel" :aria-label="closeLabel" :disabled="busy"
            @click="$emit('close')"><SvgIcon name="close" :size="18"/></button>
  </div>
</template>
