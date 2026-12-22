<script setup>
import {computed} from 'vue'

const {code}=defineProps({code:String})
// Illustrations of the command, independent of the live joint state.
const poses={
  KeyZ:{height:12,leg:'M17 13 12 24 17 35M45 13 40 24 45 35',arrow:'M6 27V9m-4 4 4-4 4 4'},
  KeyC:{height:20,leg:'M17 21 9 28 17 35M45 21 37 28 45 35',arrow:'M5 6v15m-4-4 4 4 4-4'},
  KeyJ:{height:16,tilt:-15,leg:'M17 21 10 28 17 35M45 14 40 24 45 35',arrow:'M59 25Q66 18 61 6m-4 5 4-5 5 4'},
  KeyL:{height:16,tilt:15,leg:'M17 14 12 24 17 35M45 21 38 28 45 35',arrow:'M57 7q7 8 4 19m-4-5 4 5 5-4'},
  KeyU:{yaw:-24},
  KeyO:{yaw:24}
}
const pose=computed(()=>poses[code])
</script>

<template>
  <svg class="body-pose" viewBox="0 0 68 40" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <template v-if="pose.yaw">
      <path d="M34 2v36" stroke="currentColor" stroke-dasharray="2 3" opacity=".4"/>
      <g :transform="'rotate('+pose.yaw+' 34 22)'">
        <g v-for="y in [11,26]" :key="y" class="leg">
          <rect x="23" :y="y" width="5" height="8" rx="2"/>
          <rect x="40" :y="y" width="5" height="8" rx="2"/>
        </g>
        <rect x="28" y="8" width="12" height="28" rx="4" class="shell"/>
        <rect x="30" y="5" width="8" height="6" rx="2" class="leg"/>
        <path d="M32 7h4M34 15v7" class="accent"/>
      </g>
      <path :transform="pose.yaw>0?'translate(68 0) scale(-1 1)':null" d="M34 2Q16 1 10 15m-1-6 1 6 6-1" class="accent"/>
    </template>
    <template v-else>
      <path d="M8 36h46" stroke="currentColor" opacity=".25"/>
      <g stroke="currentColor" stroke-width="3.2">
        <path :d="pose.leg" transform="translate(5 0)" opacity=".38"/>
        <path :d="pose.leg"/>
      </g>
      <g :transform="'translate(0 '+pose.height+') rotate('+(pose.tilt||0)+' 31 0)'">
        <path d="M13-2 17-5H45l5 3v4l-5 2H16l-3-2Z" class="shell"/>
        <rect x="47" y="-7" width="8" height="8" rx="2.5" class="leg"/>
        <path d="M53-5v3M26-1h10" class="accent"/>
        <circle v-for="x in [17,45]" :key="x" :cx="x" cy="1" r="2.6" class="leg"/>
      </g>
      <path :d="pose.arrow" class="accent"/>
    </template>
  </svg>
</template>

<style scoped>
.body-pose{display:block;width:74px;height:44px;flex:none;color:var(--muted)}
.leg{fill:currentColor}
.shell{fill:color-mix(in srgb,currentColor 22%,var(--panel,#fff));stroke:currentColor;stroke-width:1.2}
.accent{stroke:var(--accent,var(--brand));stroke-width:2.2}
button:disabled .body-pose{opacity:.8}
button:is(.pressed,:enabled:active) .body-pose{color:white}
button:is(.pressed,:enabled:active) .accent{stroke:white}
button:is(.pressed,:enabled:active) .shell{fill:#ffffff44}
</style>
