<script setup>
// The environment owns permissions, acknowledgements and command transport.
defineProps({label:String,disabled:Boolean,pausing:Boolean,stopLabel:String,stopDisabled:Boolean})
const emit=defineEmits(['submit','stop'])
</script>

<template>
  <div class="navCommands" role="group" aria-label="任务操作">
    <slot name="preview"/>
    <button id="go" :data-pause="pausing" :class="{primary:!disabled}" :disabled="disabled"
            @click="emit('submit')">{{label}}</button>
    <button v-if="stopLabel" id="cancel" :disabled="stopDisabled" @click="emit('stop')">{{stopLabel}}</button>
    <slot/>
  </div>
</template>
