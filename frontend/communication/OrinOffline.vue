<script setup>
import {ref} from 'vue'
import {SvgIcon} from '../app/workspace'
import DeviceLink from './DeviceLink.vue'
const link=ref()
defineExpose({openWireless:()=>link.value.openWireless()})
</script>

<template>
  <div class="offline">
    <SvgIcon name="chip" :size="40"/>
    <h2 role="status">机载电脑未连接</h2>
    <DeviceLink ref="link" v-slot="{open,busy}">
      <button type="button" class="ws-action primary" aria-haspopup="dialog" :disabled="busy" @click="open">连接 AS2</button>
    </DeviceLink>
  </div>
</template>

<style scoped>
.offline{margin:auto;display:grid;justify-items:center;gap:14px;color:var(--muted)}
.offline h2{margin:0;font-size:17px;letter-spacing:-.2px;font-weight:600;color:var(--ink)}
.offline button.ws-action.primary{
  display:inline-flex;align-items:center;justify-content:center;margin-top:4px;min-width:132px;min-height:36px;
  border:0;border-radius:8px;background:var(--brand,#215fc8);color:white;font:500 14px var(--ui-font)
}
.offline button.ws-action.primary:hover:enabled{background:#194aa8;color:white}
</style>
