import react from '@vitejs/plugin-react'
import type { Plugin } from 'vite'
import { defineConfig } from 'vitest/config'

const packageBuild = process.env.ATP_WEB_PACKAGE_BUILD === '1'

export function normalizeGeneratedText(value: string): string {
  return `${value.replace(/\r\n?/g, '\n').replace(/[ \t]+$/gm, '').replace(/\n*$/, '')}\n`
}

export function deterministicTextArtifacts(): Plugin {
  return {
    name: 'deterministic-text-artifacts',
    generateBundle(_options, bundle) {
      for (const output of Object.values(bundle)) {
        if (output.type === 'chunk') {
          output.code = normalizeGeneratedText(output.code)
        }
      }
    },
  }
}

export default defineConfig({
  plugins: [react(), deterministicTextArtifacts()],
  build: {
    outDir: packageBuild ? '../FlightDynamics/Home/static' : 'dist',
    emptyOutDir: true,
  },
  test: {
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    css: true,
    exclude: ['e2e/**', 'node_modules/**'],
  },
})
