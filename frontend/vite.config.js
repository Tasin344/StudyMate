import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The build goes to static/spa/dist, which Django serves (spa_view reads
// dist/index.html).  `npm run dev` proxies the API to the Django dev server.
export default defineConfig(({ command }) => ({
    plugins: [react()],
    // Built assets are served by Django from /static/spa/dist/; the dev server serves from /.
    base: command === 'build' ? '/static/spa/dist/' : '/',
    build: {
        outDir: '../static/spa/dist',
        emptyOutDir: true,
        sourcemap: true,
        chunkSizeWarningLimit: 700,
        rollupOptions: {
            output: {
                manualChunks: { react: ['react', 'react-dom'] },
            },
        },
    },
    server: {
        port: 5173,
        // changeOrigin stays false so Django sees the dev-server host as both
        // Host and Origin and its CSRF origin check passes.
        proxy: Object.fromEntries(
            ['/api', '/media', '/sw.js', '/static', '/admin', '/accounts', '/health', '/offline.html']
                .map((p) => [p, { target: 'http://127.0.0.1:8000', changeOrigin: false }])
        ),
    },
}));
