import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "0.0.0.0",
    port: 4179,
    strictPort: true,
    allowedHosts: [
      "a458ec9162f075b84983-pod-h3h5zw5l7fhrhcnbg4mevsawpe-4179.us3.cursorvm.com",
      ".cursorvm.com",
    ],
    proxy: {
      "/api": "http://127.0.0.1:8741",
    },
  },
})
