<script setup>
import {useTimeout} from '@vueuse/core'

// Keep fast reads silent. Unmounting cancels the timer, never the request.
const visible=useTimeout(300)
</script>

<template>
  <slot v-if="visible"/>
</template>
