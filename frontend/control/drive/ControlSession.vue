<script setup>
import {inject, provide, toRef, watch} from 'vue'
import {useLive} from './useLive'
import {useControls} from './useControls'

// One mounted session per tab, scoped to the two real manual control pages.
const props = defineProps({capture:Boolean})
const live = useLive()
const controls = useControls(live, inject('config'), toRef(props, 'capture'))
provide('live', live)
provide('controls', controls)
defineExpose({live})

watch(() => props.capture, capture => {
  live.handoff()
  controls.control.poseMode = false
  if (capture) controls.control.grouped = true
}, {flush:'sync'})
</script>

<template><slot/></template>
