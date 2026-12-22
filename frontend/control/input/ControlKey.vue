<script setup>
import {computed, inject} from 'vue'
const {code} = defineProps({code:String,stance:Boolean,bodyIcon:Boolean})
const bodyPaths={
  KeyR:'M4 5v6h6M4 11a8 8 0 1 1 2 7',
  Digit5:'M5 3h14M5 21h14M12 3v3L7 8l10 3-10 3 10 2-5 2v3',
}
const stancePaths={
  Digit1:'M4 10h12l2-4 4 1v3h-3l-2 3H6L4 10Zm2 3-2 6m5-6v6m6-6-2 6m4-6 2 6M4 10 2 7',
  Digit2:'M3 17h17m-15 0-2-4 3-2h9l3-4 4 1v3h-3l-2 4h-5m-7 0h3',
  KeyN:'M3 19h8m4 0h4M5 19l3-7 7-3 2-4 4 1v3h-3l-2 4 1 6m-2-10-2 10M6 15l5 1-2 3',
  KeyM:'M3 19h7m5 0h4M5 19l2-6 8-3 2-4 4 1v3h-3l-2 3 1 6M4 9V3m-3 3 3-3 3 3',
  Digit3:'M3 20h18M5 17l2-6h10l2 6M5 11l-2-3m14 3 2-5 3 1v2h-3M7 6h7m-3.5-2v4',
  Digit4:'M3 11a9 9 0 1 1 2 7M3 5v6h6m-1 5 1-4h7l1 4m-1-4 1-3h2'
}
const {cap, keyButton, label, pointerDown, pointerUp, pointerCancel, click, enter, keyUp,
       control, modeLocked, changeMode, escape} = inject('controls')
const button = computed(() => keyButton(code))
</script>

<template>
<button v-if="button" type="button" class="keyboard-key" :class="[button.group, {pressed:button.pressed}]"
  :data-code="code" :data-key="button.key" :data-command="button.command" :data-sdk="button.sdk"
  :data-kind="code === 'Escape' ? escape.kind : null"
  :disabled="button.disabled" :aria-pressed="button.pressed" :title="button.sdk || button.label" :aria-label="label(code) + '：' + button.label"
  @keydown.enter="enter(button, $event)" @blur="keyUp({code:'Enter'})"
  @pointerdown="pointerDown(button, $event)" @pointerup="pointerUp(button, $event)"
  @pointercancel="pointerCancel(button, $event)" @lostpointercapture="pointerCancel(button, $event)"
  @contextmenu.prevent @click="click(button, $event)">
  <slot/>
  <svg v-if="stance||bodyIcon" class="stance-icon" viewBox="0 0 24 24" aria-hidden="true"><path :d="bodyIcon?bodyPaths[code]:stancePaths[code]"/></svg>
  <svg v-else-if="button.path" viewBox="0 0 24 24" aria-hidden="true"><path :d="button.path"/></svg>
  <kbd>{{ label(code) }}</kbd>
  <small>{{ button.label }}</small>
</button>
<button v-else-if="code === 'KeyV' && control.live" :data-code="code" class="keyboard-key rotation" type="button"
  aria-label="V：切换 WASD 模式" :disabled="modeLocked" @click="changeMode(!control.poseMode)">
  <kbd>V</kbd><small>切换模式</small>
</button>
<span v-else-if="code" class="keyboard-key" :data-code="code" aria-hidden="true"><kbd>{{ cap(code) }}</kbd></span>
</template>
