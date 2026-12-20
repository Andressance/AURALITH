import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: {
      "/api": "http://localhost:8000"
    }
  },
  preview: {
    allowedHosts: process.env.VITE_PREVIEW_ALLOWED_HOSTS
      ? process.env.VITE_PREVIEW_ALLOWED_HOSTS.split(",").map((host) => host.trim()).filter(Boolean)
      : undefined,
    proxy: {
      "/api": "http://localhost:8000"
    }
  }
});
