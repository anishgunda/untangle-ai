import "dotenv/config";
import { defineConfig, devices } from "@playwright/test";

const url = "http://127.0.0.1:3100";
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;
const api = process.env.FASTAPI_URL ?? "http://127.0.0.1:8000";
const python = process.env.PLAYWRIGHT_PYTHON ? `"${process.env.PLAYWRIGHT_PYTHON}"` : "python";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  workers: 2,
  reporter: "list",
  use: {
    baseURL: url,
    trace: "retain-on-failure",
    launchOptions: executablePath ? { executablePath } : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    ...(!process.env.PLAYWRIGHT_API_EXTERNAL ? [{
      command: `${python} -m untangle --port ${new URL(api).port || "8000"}`,
      cwd: "./backend",
      url: `${api}/api/v1/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 120000,
    }] : []),
    {
      command: process.env.PLAYWRIGHT_USE_BUILD ? "npm run start -- --hostname 127.0.0.1 --port 3100" : "npm run dev -- --hostname 127.0.0.1 --port 3100",
      url: `${url}/sign-in`,
      reuseExistingServer: !process.env.CI && !process.env.PLAYWRIGHT_USE_BUILD,
      timeout: 120000,
    },
  ],
});
