/** Tailwind config for the StudyMate SPA (moved from the runtime CDN config). */
export default {
    content: ['./index.html', './src/**/*.{js,jsx}'],

            darkMode: 'class',
            theme: {
                extend: {
                    fontFamily: {
                        display: ['"Fraunces Variable"', 'Fraunces', 'Georgia', 'serif'],
                        sans: ['"Inter Variable"', 'Inter', 'system-ui', 'sans-serif'],
                        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
                    },
                    colors: {
                        canvas: { DEFAULT: '#09090b', 50: '#18181b', 100: '#27272a' },
                        ink: { DEFAULT: '#fafafa', muted: '#a1a1aa', subtle: '#71717a' },
                        accent: { DEFAULT: '#f97316', soft: 'rgba(249,115,22,0.12)', glow: 'rgba(249,115,22,0.25)' },
                        violet: { DEFAULT: '#8b5cf6', soft: 'rgba(139,92,246,0.12)' },
                        emerald: { DEFAULT: '#10b981', soft: 'rgba(16,185,129,0.12)' },
                        rose: { DEFAULT: '#f43f5e', soft: 'rgba(244,63,94,0.12)' },
                    },
                    borderRadius: { '2xl': '1rem', '3xl': '1.5rem', '4xl': '2rem' },
                    animation: {
                        'mesh-drift': 'mesh-drift 15s ease-in-out infinite alternate',
                        'fade-up': 'fade-up 0.6s ease-out forwards',
                        'scale-in': 'scale-in 0.4s ease-out forwards',
                    },
                    keyframes: {
                        'mesh-drift': {
                            '0%': { transform: 'translate(0,0) scale(1)' },
                            '100%': { transform: 'translate(3%,-2%) scale(1.05)' },
                        },
                        'fade-up': {
                            '0%': { opacity: '0', transform: 'translateY(20px)' },
                            '100%': { opacity: '1', transform: 'translateY(0)' },
                        },
                        'scale-in': {
                            '0%': { opacity: '0', transform: 'scale(0.95)' },
                            '100%': { opacity: '1', transform: 'scale(1)' },
                        },
                    },
                },
            },
        }
