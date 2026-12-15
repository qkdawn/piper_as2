<script setup>
import {computed, inject} from 'vue'
const {code} = defineProps({code:String})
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
  <svg v-if="button.path" viewBox="0 0 24 24" aria-hidden="true"><path :d="button.path"/></svg>
  <kbd>{{ label(code) }}</kbd>
  <small>{{ button.label }}</small>
</button>
<button v-else-if="code === 'KeyV' && control.live" :data-code="code" class="keyboard-key rotation" type="button"
  aria-label="V：切换 WASD 模式" :disabled="modeLocked" @click="changeMode(!control.poseMode)">
  <kbd>V</kbd><small>切换模式</small>
</button>
<span v-else-if="code" class="keyboard-key" :data-code="code" aria-hidden="true"><kbd>{{ cap(code) }}</kbd></span>
</template>
