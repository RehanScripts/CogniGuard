/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // SOC professional light palette
        soc: {
          bg: "#F2F5F8",
          surface: "#FFFFFF",
          elevated: "#F8FAFB",
          border: "#E2E8F0",
          text: "#1A2330",
          muted: "#64748B",
          primary: "#0f766e",
          "primary-dark": "#0b5d57",
          "primary-light": "#e3f4f1",
          accent: "#b42318",
          "accent-light": "#fdeceb",
          success: "#15803D",
          "success-light": "#DCFCE7",
          warning: "#B45309",
          "warning-light": "#FEF3C7",
          danger: "#DC2626",
          "danger-light": "#FEE2E2",
          critical: "#9F1239",
          "critical-light": "#FFE4E6",
        },
        // Risk band semantic colors (light theme)
        band: {
          low: "#15803D",
          "low-bg": "#DCFCE7",
          medium: "#B45309",
          "medium-bg": "#FEF3C7",
          high: "#DC2626",
          "high-bg": "#FEE2E2",
          "very-high": "#9F1239",
          "very-high-bg": "#FFE4E6",
        },
      },
      fontFamily: {
        sans: ["Inter", "Public Sans", "system-ui", "sans-serif"],
        headline: ["Hanken Grotesk", "Inter", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
