<script setup>
import {inject} from 'vue'
import ControlKey from './ControlKey.vue'
const {keyRows, control, slot} = inject('controls')
</script>

<template>
<div class="keyboard-scroll" :hidden="control.grouped" tabindex="0" role="region" aria-label="QWERTY 键盘布局与实时按键状态">
  <div class="keyboard">
    <div class="keyboard-main" id="keyboard-main">
      <div v-for="row in keyRows" :key="row[0]" class="keyboard-row" :class="{'space-row':row[0] === 'Space'}">
        <div v-for="code in row" :key="code" class="keyboard-slot" :data-code="code"
          :data-alias="!slot(code) ? code.slice(3) : null">
          <ControlKey :code="slot(code)"/>
        </div>
      </div>
    </div>
  </div>
</div>
</template>
