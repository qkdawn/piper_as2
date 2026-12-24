<script setup>
import {inject} from 'vue'
import {Activity} from '@lucide/vue'
import Button from '../shared/ui/Button.vue'
const bench=inject('bench')
</script>
<template>
 <Button class="ws-tool" variant="ghost" size="icon-sm" title="机载诊断" aria-label="机载诊断"
   :aria-expanded="!!bench.diagnosticTab" @click="bench.diagnosticTab=bench.diagnosticTab?'':'overview'"><Activity/></Button>
</template>
