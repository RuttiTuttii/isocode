import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// keep the host env prefix narrow so secrets never leak into the bundle by accident
export default defineConfig({
  plugins: [svelte()],
  clearScreen: false,
  envPrefix: ["VITE_"],
  server: {
    port: 1420,
    strictPort: true
  },
  build: {
    target: "es2022"
  }
});
