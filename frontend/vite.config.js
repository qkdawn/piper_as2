import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'

const port = Number(process.env.AS2_DASHBOARD_PORT || 8765)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error('Invalid AS2_DASHBOARD_PORT')
const target = 'http://127.0.0.1:' + port
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    strictPort: true,
    proxy: {
      '^/(api/|diagnostics/|live/|rtc$|check$|disconnect$|snapshot$|status$|walk/data.json$|cloud$|pointcloud/viewer|as2/|sensors/[^?])': {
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
