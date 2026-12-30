import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // React changes rarely, so it is a file of its own that browsers keep when a new version of the portal is released.
  build: { rollupOptions: { output: { manualChunks: { react: ["react", "react-dom"] } } } },
  server: { host: "127.0.0.1", port: Number(process.env.WEB_PORT ?? 5173), strictPort: true },
  preview: { host: "127.0.0.1", port: Number(process.env.WEB_PORT ?? 5173), strictPort: true }
});
