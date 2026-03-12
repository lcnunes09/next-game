import type { Config } from "tailwindcss"

const config: Config = {
  darkMode: "class",
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // Gaming dark palette
        bg: {
          base: "#09090f",
          surface: "#13131f",
          card: "#1a1a2e",
          elevated: "#1f1f35",
          border: "#2a2a3e",
        },
        purple: {
          50: "#f5f3ff",
          100: "#ede9fe",
          200: "#ddd6fe",
          300: "#c4b5fd",
          400: "#a78bfa",
          500: "#8b5cf6",
          600: "#7c3aed",
          700: "#6d28d9",
          800: "#5b21b6",
          900: "#4c1d95",
          950: "#2e1065",
          glow: "rgba(124, 58, 237, 0.4)",
        },
        green: {
          50: "#f0fdf4",
          100: "#dcfce7",
          200: "#bbf7d0",
          300: "#86efac",
          400: "#4ade80",
          500: "#22c55e",
          600: "#16a34a",
          700: "#15803d",
          glow: "rgba(34, 197, 94, 0.35)",
        },
        text: {
          primary: "#e2e8f0",
          secondary: "#94a3b8",
          // #9ca3af gives ~5.74:1 contrast against the darkest bg (#09090f),
          // meeting WCAG AA 4.5:1 for normal text. Previously #4b5563 was ~2.25:1.
          muted: "#9ca3af",
        },
      },
      fontFamily: {
        orbitron: ["var(--font-orbitron)", "sans-serif"],
        inter: ["var(--font-inter)", "sans-serif"],
      },
      boxShadow: {
        "purple-glow": "0 0 20px rgba(124, 58, 237, 0.4)",
        "purple-glow-lg": "0 0 40px rgba(124, 58, 237, 0.3), 0 0 80px rgba(124, 58, 237, 0.1)",
        "green-glow": "0 0 20px rgba(34, 197, 94, 0.4)",
        "green-glow-sm": "0 0 8px rgba(34, 197, 94, 0.5)",
        "card": "0 4px 24px rgba(0, 0, 0, 0.4)",
        "card-hover": "0 8px 40px rgba(0, 0, 0, 0.6)",
      },
      backgroundImage: {
        "gradient-radial": "radial-gradient(var(--tw-gradient-stops))",
        "purple-glow-radial": "radial-gradient(ellipse at center, rgba(124,58,237,0.15) 0%, transparent 70%)",
        "hero-grid":
          "linear-gradient(rgba(42,42,62,0.4) 1px, transparent 1px), linear-gradient(90deg, rgba(42,42,62,0.4) 1px, transparent 1px)",
        "card-shine":
          "linear-gradient(135deg, rgba(255,255,255,0.03) 0%, transparent 50%)",
      },
      backgroundSize: {
        "hero-grid": "60px 60px",
      },
      animation: {
        "pulse-purple": "pulse-purple 2s cubic-bezier(0.4, 0, 0.6, 1) infinite",
        "glow-pulse": "glow-pulse 3s ease-in-out infinite",
        "slide-up": "slide-up 0.3s ease-out",
        "dialog-in": "dialog-in 0.25s ease-out",
        "fade-in": "fade-in 0.4s ease-out",
        "shimmer": "shimmer 1.5s infinite",
      },
      keyframes: {
        "pulse-purple": {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.6" },
        },
        "glow-pulse": {
          "0%, 100%": { boxShadow: "0 0 20px rgba(124,58,237,0.3)" },
          "50%": { boxShadow: "0 0 40px rgba(124,58,237,0.6), 0 0 60px rgba(124,58,237,0.2)" },
        },
        "slide-up": {
          from: { transform: "translateY(8px)", opacity: "0" },
          to: { transform: "translateY(0)", opacity: "1" },
        },
        "dialog-in": {
          from: { transform: "translate(-50%, calc(-50% + 10px))", opacity: "0" },
          to:   { transform: "translate(-50%, -50%)",              opacity: "1" },
        },
        "fade-in": {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        "shimmer": {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
      },
    },
  },
  plugins: [],
}

export default config
