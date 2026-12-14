import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'
import {fileURLToPath} from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
const target = 'http://127.0.0.1:8765'
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {'/workspace.js': root + 'web/workspace.js'},
    dedupe: ['vue', 'vue-router', 'three', 'ngraph.path', 'pinia', '@vueuse/core'],
  },
  server: {
    host: '127.0.0.1',
    strictPort: true,
    fs: {allow: [root + 'frontend', root + 'web']},
    proxy: {
      '^/(api/|live/|rtc$|check$|disconnect$|snapshot$|status$|walk/data.json$|cloud$|pointcloud/viewer|as2/|sensors/[^?])': {
        target, changeOrigin: true, ws: true,
        configure(proxy) {
          // Preserve loopback origin checks for requests from other sites.
          function local(proxyReq, req) {
            if (req.headers.origin === 'http://127.0.0.1:5173') proxyReq.setHeader('Origin', target)
          }
          proxy.on('proxyReq', local)
          proxy.on('proxyReqWs', local)
        },
      },
    },
  },
  build: {
    assetsInlineLimit: 0,
    rolldownOptions: {input: ['index.html', 'navigation.html', 'walk.html', 'viewer.html']},
  },
})
