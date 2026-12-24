<script setup>
import {inject} from 'vue'
import {Activity} from '@lucide/vue'
import Button from '../shared/ui/Button.vue'
const bench=inject('bench')
</script>
<template>
 <Button class="diagnostic-trigger" variant="outline" size="sm" aria-haspopup="dialog"
   :aria-expanded="!!bench.diagnosticTab" @click="bench.diagnosticTab=bench.diagnosticTab?'':'overview'"><Activity/>机载诊断</Button>
</template>
<style scoped>
.diagnostic-trigger[aria-expanded=true]{background:var(--tint);color:var(--accent);border-color:var(--accent)}
</style>
