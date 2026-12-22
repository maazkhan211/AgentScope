import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// base "./" lets the static build run from any path (Cloudflare Pages, GitHub Pages, file preview).
export default defineConfig({ base: "./", plugins: [react(), tailwindcss()] });
