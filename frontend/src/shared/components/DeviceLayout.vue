<script setup>
import {useTitle} from '@vueuse/core'

const {diagnostic, dashboard} = defineProps({diagnostic:Boolean, dashboard:Boolean})
const title = diagnostic ? 'WebRTC 只读诊断' : '设备测试'
useTitle(title + ' · Unitree AS2')
const home = diagnostic || dashboard ? '/' : '/before/arm-test/python'
const path = location.pathname === '/' ? home : location.pathname
const tabs = [[home, diagnostic ? '局域网连接' : '动作控制']]
if (dashboard) tabs.push(['/pointcloud','点云'], ['/camera','相机'])
</script>

<template>
<div class="layout">
    <aside class="sidebar se-sidebar">
      <div class="brand">
        <svg class="company-brand-mark" viewBox="0 0 40 40" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3" stroke-linejoin="round">
          <path d="M5 27V12L20 3l15 9v16l-15 9-9-5V17l9-5 9 5v8l-9 5"/>
        </svg>
        <strong>Unitree AS2</strong>
      </div>
      <nav class="nav-scroller" aria-label="设备导航">
        <div class="nav-group">
          <div class="nav-group-title">真机设备</div>
          <a class="nav-item" :href="home" aria-current="page">
            <svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M2 12h5l3-9 5 18 3-9h4"/></svg>
            {{ diagnostic ? '只读诊断' : '设备测试' }}
          </a>
          <a class="nav-item" href="http://127.0.0.1:8765/sensors/">
            <svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 3v18h18M8 16v-6m5 6V4m5 12V8"/></svg>
            采集建图
          </a>
        </div>
      </nav>
    </aside>
    <main class="main">
      <header class="topbar">
        <h1>{{ title }}</h1>
        <span class="device-label">真机</span>
      </header>
      <nav v-if="tabs.length>1" class="tabs" aria-label="设备测试分类">
        <a v-for="[url, label] in tabs" :key="url" :href="url" :aria-current="url === path ? 'page' : null">{{ label }}</a>
      </nav>
      <slot />
    </main>
  </div>
</template>
