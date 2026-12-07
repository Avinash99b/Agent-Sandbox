/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          50: "#f7f7f8", 100: "#ececf1", 200: "#d9d9e3", 300: "#c5c5d2",
          400: "#acacbe", 500: "#8e8ea0", 600: "#565869", 700: "#40414f",
          800: "#2a2b32", 900: "#1e1f26", 950: "#131318",
        },
        accent: { DEFAULT: "#10a37f", hover: "#0e8f70", soft: "#10a37f1a" },
      },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Helvetica", "Arial", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      keyframes: {
        pulseSoft: { "0%,100%": { opacity: "1" }, "50%": { opacity: ".45" } },
        slideUp: { from: { opacity: "0", transform: "translateY(8px)" }, to: { opacity: "1", transform: "none" } },
        shimmer: { "100%": { transform: "translateX(100%)" } },
      },
      animation: {
        pulseSoft: "pulseSoft 1.4s ease-in-out infinite",
        slideUp: "slideUp .18s ease-out",
      },
    },
  },
  plugins: [],
};
