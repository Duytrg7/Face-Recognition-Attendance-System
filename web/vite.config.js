import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Khi phát triển: `npm run dev` (cổng 5173) chuyển tiếp /api và /auth sang server FastAPI ở cổng 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/auth": "http://localhost:8000",
    },
  },
});
