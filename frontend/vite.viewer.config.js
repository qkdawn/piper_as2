// A self-contained file for opening exported point clouds via file:// without a service.
import {defineConfig} from 'vite'
import vue from '@vitejs/plugin-vue'
import {viteSingleFile} from 'vite-plugin-singlefile'

export default defineConfig({
  plugins: [vue(),viteSingleFile()],
  build: {
    outDir: 'dist/export',
    emptyOutDir: false,
    rolldownOptions: {input: 'viewer.html'},
  },
})
