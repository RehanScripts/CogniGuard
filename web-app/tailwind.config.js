/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: "#0b5d57",
        "primary-container": "#0f766e",
        "on-primary": "#ffffff",
        "on-primary-container": "#e6fffb",
        secondary: "#b42318",
        "secondary-container": "#912018",
        "on-secondary": "#ffffff",
        "background-custom": "#f8f9fb",
        "surface-container-lowest": "#ffffff",
        "surface-container-low": "#f2f4f6",
        "surface-container": "#eceef0",
        "surface-container-high": "#e6e8ea",
        "surface-container-highest": "#e0e3e5",
        "on-surface": "#191c1e",
        "on-surface-variant": "#414751",
        outline: "#717783",
        "outline-variant": "#c1c7d3",
        "error-custom": "#ba1a1a",
        "success-custom": "#15803d",
        "primary-fixed": "#ccefe9",
        "secondary-fixed": "#ffdada",
        "tertiary-fixed": "#ccefe9",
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
