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
const apps = origins(store ? destinations.slice(0, 1) : destinations);
const patterns = list => [...new Set(list.map(value => {
  const url = new URL(value);
  return url.protocol + "//" + url.hostname + "/*";
}))];
const output = store ? resolve(directory, "../.runtime/chrome-web-store/package") : resolve(directory, "dist");
mkdirSync(output, { recursive: true });
execFileSync(process.execPath, [require.resolve("typescript/bin/tsc"), "-p", resolve(directory, "tsconfig.json"), "--outDir", output], { stdio: "inherit" });
writeFileSync(resolve(output, "config.js"), "export const apps = " + JSON.stringify(apps) + ";\nexport const localFixture = " + !store + ";");
const manifest = {
  manifest_version: 3, name: "Untangle AI", version: "0.3.0", description: "Connects Untangle to your provider tab.",
  minimum_chrome_version: "116", incognito: "not_allowed",
  background: {service_worker: "worker.js", type: "module"},
  externally_connectable: {matches: patterns(apps)},
  permissions: ["storage", "scripting", "alarms", "sidePanel", "tabCapture", "activeTab"],
  optional_host_permissions: store ? ["https://*/*"] : ["https://*/*", "http://127.0.0.1/*"],
  action: {default_title: "Inspect the paired provider tab"},
  side_panel: {default_path:"sidepanel.html"},
};
if (store) {
  const icon = readFileSync(resolve(directory, "store/icon128.png"));
  writeFileSync(resolve(output, "icon128.png"), icon);
  manifest.icons = {128: "icon128.png"};
  manifest.minimum_chrome_version = "155";
  manifest.homepage_url = apps[0];
}
writeFileSync(resolve(output, "manifest.json"), JSON.stringify(manifest, null, 2));
copyFileSync(resolve(directory, "permissions.html"), resolve(output, "permissions.html"));

writeFileSync(resolve(output, "structured.js"), "export " + readFileSync(resolve(directory,"../backend/untangle/provider_page.js"),"utf8"));
for (const file of ["sidepanel.html","sidepanel.js"]) copyFileSync(resolve(directory,file),resolve(output,file));
if (!store) writeFileSync(resolve(directory,"manifest.json"),JSON.stringify({...manifest,
  background:{...manifest.background,service_worker:"dist/worker.js"},side_panel:{default_path:"dist/sidepanel.html"}},null,2));
