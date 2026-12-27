import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'

// Os conjuntos de códigos viram 12 pacotes: abre rápido e não espalha centenas de arquivos.
const group = (id: string) => [...id].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 9973, 0) % 12
export default defineConfig({
  root: 'app', base: './', publicDir: 'public',
  define: { __VERSION__: JSON.stringify(JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8')).version) },
  build: {
    outDir: '../dist', emptyOutDir: true, target: 'es2020', cssTarget: 'chrome80', chunkSizeWarningLimit: 700,
    rollupOptions: { output: { manualChunks: (id: string) => { const m = id.match(/data\/codes\/(\w+)\.json/); return m ? `codes-${group(m[1])}` : undefined } } },
  },
})
