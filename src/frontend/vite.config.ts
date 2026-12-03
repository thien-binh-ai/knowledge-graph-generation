import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The app's routes (/documents, /graph) share prefixes with the API: a browser page load asks for HTML and gets
// the app; fetch and EventSource calls go on to the backend.
const api = {
  target: 'http://localhost:8000',
  changeOrigin: true,
  bypass: (req: { headers: { accept?: string } }) => (req.headers.accept?.includes('text/html') ? '/index.html' : undefined),
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/auth': api,
      '/health': api,
      '/documents': api,
      '/review': api,
      '/map': api,
      '/graph': api,
      '/chat': api,
      '/conversations': api,
      '/prompts': api,
    },
  },
})
