// --- FILE: frontend/vite.config.ts ---

/// <reference types="vitest/config" />

import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import {sentryVitePlugin} from '@sentry/vite-plugin'

// Source maps for Sentry (project regence-web): enabled only when built with the SENTRY_AUTH_TOKEN token (deployment,
// see DEPLOY.md, section 6). Maps are uploaded to Sentry and removed from the build - the site does not serve them; without the token
// (development, CI) the build is normal, nothing is sent. Organization and project - SENTRY_ORG / SENTRY_PROJECT.
const sentryToken = process.env.SENTRY_AUTH_TOKEN

export default defineConfig({
    plugins: [
        react(),
        tailwindcss(),
        ...(sentryToken ? [sentryVitePlugin({
            authToken: sentryToken,
            org: process.env.SENTRY_ORG ?? 'regence-club',
            project: process.env.SENTRY_PROJECT ?? 'regence-web',
            telemetry: false,
            sourcemaps: {filesToDeleteAfterUpload: ['./dist/**/*.map']},
        })] : []),
    ],
    // hidden: maps exist, but the build files have no references to them; without the token the maps are not needed at all.
    build: {
        sourcemap: sentryToken ? 'hidden' : false,
        rollupOptions: {
            output: {
                // Libraries that change only with a dependency update get files of their own (task 48.10): a release of
                // our code then reloads only our code, and a returning player keeps React, the router and chess.js
                // from the cache. The first load is the same bytes, fetched in parallel (index.html preloads them).
                manualChunks(id: string) {
                    if (!id.includes('node_modules')) return undefined;
                    if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) return 'vendor-react';
                    if (/node_modules\/(react-router|react-router-dom)\//.test(id)) return 'vendor-router';
                    if (/node_modules\/chess\.js\//.test(id)) return 'vendor-chess';
                    return undefined;
                },
            },
        },
    },
    server: {
        host: '127.0.0.1',
        port: 3000,
        strictPort: true,
    },
    test: {
        environment: 'jsdom',
        // storage.ts - first: on Node 25+ replaces Node's own localStorage with the jsdom storage.
        setupFiles: ['./src/test/storage.ts', './src/test/setup.ts'],
        // npm run test:coverage (in CI): coverage is computed over all of src/, not only over the files
        // imported by tests - otherwise uncovered components would not get into the report at all.
        coverage: {
            provider: 'v8',
            include: ['src/**/*.{ts,tsx}'],
            exclude: ['src/**/__tests__/**', 'src/test/**', 'src/main.tsx', 'src/**/*.d.ts'],
            reporter: ['text-summary', 'text'],
            thresholds: {
                // Measured 22.11.2026: lines and statements ~98.8%, branches ~90.6%, functions ~92.6% - thresholds with a margin of 2-5 points.
                statements: 96,
                branches: 87,
                functions: 89,
                lines: 96,
            },
        },
    },
})