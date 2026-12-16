import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig, searchForWorkspaceRoot } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    fs: { allow: [
      searchForWorkspaceRoot(fileURLToPath(new URL('.', import.meta.url))),
      realpathSync(new URL('./node_modules/katex/dist/fonts', import.meta.url)),
    ] },
    proxy: { '/api': process.env.JAVA_API_URL || 'http://127.0.0.1:8080' },
  },
  preview: { proxy: { '/api': process.env.JAVA_API_URL || 'http://127.0.0.1:8080' } },
})
