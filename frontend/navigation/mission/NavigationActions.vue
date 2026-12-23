<script setup>
import Button from '../../shared/ui/Button.vue'
// The environment owns permissions, acknowledgements and command transport.
defineProps({label:String,disabled:Boolean,pausing:Boolean,stopLabel:String,stopDisabled:Boolean})
const emit=defineEmits(['submit','stop'])
</script>

<template>
  <div class="navCommands" role="group" aria-label="任务操作">
    <slot name="preview"/>
    <Button size="sm" id="go" :data-pause="pausing" :class="{primary:!disabled}" :disabled="disabled"
            @click="emit('submit')">{{label}}</Button>
    <Button size="sm" variant="outline" v-if="stopLabel" id="cancel" :disabled="stopDisabled" @click="emit('stop')">{{stopLabel}}</Button>
    <slot/>
  </div>
</template>
