import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    // `lib/highlight.tsx` pinta el resaltado de la búsqueda. Sin esta línea sus clases no
    // se generaban y el navegador ponía su amarillo fosforito por defecto (02-12-2026).
    "./lib/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Tokens "Entre Interiores"
        bg: { DEFAULT: "#0d0b0a", deep: "#070605" },
        paper: { DEFAULT: "#15110f", hi: "#1c1714" },
        // ink-dim/faint subidos para mejorar legibilidad en párrafos largos
        // y etiquetas pequeñas. Los hex anteriores caían por debajo del
        // contraste WCAG cómodo sobre #0d0b0a.
        // faint subido otra vez el 02-12-2026 (#8d8270 → #a89c88, de 5,2:1 a 7,3:1): en
        // cursiva y en el móvil no se leía. Sigue siendo distinguible de dim (1,4:1).
        ink: { DEFAULT: "#ede4d3", dim: "#c4b8a0", faint: "#a89c88" },
        // accent subido a granate vivo: el #a83a3a original daba ratio
        // ~1.7:1 y se desvanecía en mini-labels mono uppercase. Ahora ~5:1
        // (AA pass), conserva el alma rojo-vino del proyecto.
        accent: { DEFAULT: "#e85050", bright: "#ff6b6b" },
        divider: {
          DEFAULT: "rgba(237,228,211,0.08)",
          strong: "rgba(237,228,211,0.15)",
        },
        // Tonos de ESTADO del panel admin (aditivos: la web pública no los usa).
        // Contraste AA validado sobre bg/paper/paper-hi (≥7,7:1) y sobre su
        // propio fondo translúcido (≥6,7:1). Siempre van con texto, nunca solos.
        ok: { DEFAULT: "#7cc48a", bg: "rgba(124,196,138,0.12)" },
        warn: { DEFAULT: "#e6b450", bg: "rgba(230,180,80,0.12)" },
        danger: { DEFAULT: "#ff8a7a", bg: "rgba(255,138,122,0.12)" },
        info: { DEFAULT: "#8fb8de", bg: "rgba(143,184,222,0.12)" },
      },
      fontFamily: {
        serif: ["var(--font-serif)", "Spectral", "Georgia", "serif"],
        mono: ["var(--font-mono)", "JetBrains Mono", "Courier New", "monospace"],
        hand: ["var(--font-hand)", "Caveat", "cursive"],
        // Texto de interfaz del admin. NO se redefine `sans`: Preflight lo
        // aplica a <html> y cambiaría la web pública.
        ui: ["var(--font-admin)", "Inter", "system-ui", "sans-serif"],
      },
      animation: {
        "fade-up": "fadeUp 600ms ease",
      },
      keyframes: {
        fadeUp: {
          from: { opacity: "0", transform: "translateY(10px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
