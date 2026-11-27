import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: { surface: "var(--surface)", ink: "var(--ink)", muted: "var(--muted)", line: "var(--line)", accent: "var(--accent)" },
      borderRadius: { panel: "15px" },
    },
  },
  plugins: [],
} satisfies Config;
