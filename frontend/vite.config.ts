import { defineConfig } from 'vite'
export default defineConfig({
  server: {
    host: '127.0.0.1',
    port: 5174,
    proxy: {
      '/api': 'http://127.0.0.1:8011',
      '/health': 'http://127.0.0.1:8011',
      '/docs': 'http://127.0.0.1:8011',
      '/openapi.json': 'http://127.0.0.1:8011',
    },
  },
})
