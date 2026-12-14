// A self-contained file for opening exported maps via file:// without a service.
import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'
import {viteSingleFile} from 'vite-plugin-singlefile'

export default defineConfig(({mode})=>({
  plugins: [vue(),viteSingleFile()],
  build: {
    outDir: 'dist/export',
    emptyOutDir: false,
    rolldownOptions: {input: mode==='viewer' ? 'viewer.html' : 'walk.html'},
  },
}))
