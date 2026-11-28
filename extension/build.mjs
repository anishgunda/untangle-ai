import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const directory = fileURLToPath(new URL(".", import.meta.url));
const require = createRequire(import.meta.url);
const store = process.argv.includes("--store");

const destinations = [
  "https://untangle-ai-three.vercel.app", "http://localhost:3000", "http://127.0.0.1:3000",
  ...(process.env.UNTANGLE_APP_ORIGINS || "").split(",").filter(Boolean),
];
function origins(list) {
  return [...new Set(list.map(value => {
    const input = value.trim();
    const url = new URL(input);
    if (url.origin !== input || (url.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(url.hostname))) {
      throw new Error("Use exact HTTPS origins or loopback HTTP origins.");
    }
    return input;
  }))];
}
const apps = origins(store ? destinations.filter(value => value.startsWith("https://")) : destinations);
const apiOrigin = process.env.UNTANGLE_EXTENSION_API_URL?.trim();
const bridge = apiOrigin ? new URL("/ws/extension", origins([apiOrigin])[0]) : null;
if (bridge) bridge.protocol = bridge.protocol === "https:" ? "wss:" : "ws:";
const patterns = list => [...new Set(list.map(value => {
  const url = new URL(value);
  return url.protocol + "//" + url.hostname + "/*";
}))];
const output = store ? resolve(directory, "../.runtime/chrome-web-store/package") : resolve(directory, "dist");
mkdirSync(output, { recursive: true });
execFileSync(process.execPath, [require.resolve("typescript/bin/tsc"), "-p", resolve(directory, "tsconfig.json"), "--outDir", output], { stdio: "inherit" });
writeFileSync(resolve(output, "page.js"), "export " + readFileSync(resolve(directory, "../backend/untangle/provider_page.js"), "utf8").trimStart());
writeFileSync(resolve(output, "config.js"), "export const apps = " + JSON.stringify(apps) +
  ";\nexport const localFixture = " + !store + ";\nexport const bridgeUrl = " + JSON.stringify(bridge?.href || "") + ";");
const manifest = {
  manifest_version: 3, name: "Untangle AI", version: "0.4.0", description: "Connects Untangle to your provider tab.",
  minimum_chrome_version: "106", incognito: "not_allowed",
  background: {service_worker: "worker.js", type: "module"},
  externally_connectable: {matches: patterns(apps)},
  permissions: ["storage", "scripting", "alarms"],
  optional_host_permissions: store ? ["https://*/*"] : ["https://*/*", "http://127.0.0.1/*"],
  action: {default_popup: "permissions.html"},
};
if (!store) manifest.key = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA2udAJy0h50b6It446axu+IQoidn1e2h7fUZxsrOVtThUPt4rnzFPF6hyNgXVLZPyqHVx2xcYylSBLYpMlFNtbg7Jgx8rcN/wyStkjdmRbXFFzHmYGZn04iM07dcFjfvtis5VNOLZQ+QClU0s0FYh7Db4hr8IpEdxywHWTpz7BVscjux6vV3jRKOC0I7lM8hoE7/FphZbiwHz2eq9af+dkBirFUqRQXLBUJaZa7tVn2z/7p7U66227vbYaHkseYlL95VuILZEsfekLSR65jEpSL+tJvQOnzlBn0S0rl2jJwdH2O59IoRltUeMo7BNxYWFzgi1diWuZr/q5MlXDqtLlQIDAQAB";
if (store) {
  const icon = readFileSync(resolve(directory, "store/icon128.png"));
  writeFileSync(resolve(output, "icon128.png"), icon);
  manifest.icons = {128: "icon128.png"};
  manifest.minimum_chrome_version = "155";
  manifest.homepage_url = apps[0];
}
writeFileSync(resolve(output, "manifest.json"), JSON.stringify(manifest, null, 2));
copyFileSync(resolve(directory, "permissions.html"), resolve(output, "permissions.html"));
