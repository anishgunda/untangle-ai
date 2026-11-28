import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { chromium } from "playwright";

const profileDir = resolve(".runtime", "ext-" + randomUUID().slice(0, 8));
await mkdir(profileDir, { recursive: true });
const extension = resolve(profileDir, "extension");
await cp("extension/dist", extension, { recursive: true });
const manifestFile = resolve(extension, "manifest.json");
const manifest = JSON.parse(await readFile(manifestFile, "utf8"));
// Grant the harmless fixture origin in this isolated copy. The production package requests it interactively.
manifest.host_permissions = ["http://127.0.0.1/*"];
await writeFile(manifestFile, JSON.stringify(manifest));

const dashboard = createServer((_, response) => {
  response.setHeader("Content-Type", "text/html");
  response.end("<!doctype html><title>Extension smoke test</title>");
});
const fixtureOrigin = "http://127.0.0.1:4173";
const fixture = createServer(async (request, response) => {
  const page = new URL(request.url, fixtureOrigin).pathname.slice(1) || "index.html";
  if (!["index.html", "manage.html", "sign-in.html", "receipt.html"].includes(page)) {
    response.writeHead(404).end();
    return;
  }
  response.setHeader("Content-Type", "text/html");
  response.end(await readFile(resolve("extension/fixture", page)));
});
const listen = (server, port) =>
  new Promise((ok, fail) => server.once("error", fail).listen(port, "127.0.0.1", ok));

let context;
try {
  await Promise.all([listen(dashboard, 3000), listen(fixture, 4173)]);
  context = await chromium.launchPersistentContext(resolve(profileDir, "profile"), {
    executablePath: process.env.CHROMIUM_TEST_EXECUTABLE || chromium.executablePath(),
    args: ["--disable-extensions-except=" + extension, "--load-extension=" + extension],
    ignoreDefaultArgs: ["--disable-extensions"],
    headless: true,
  });
  const page = context.pages()[0];
  const worker = context.serviceWorkers()[0] ?? await context.waitForEvent("serviceworker", { timeout: 5000 });
  const id = new URL(worker.url()).hostname;
  await page.goto("http://127.0.0.1:3000/");
  const send = message => page.evaluate(({ id, message }) => new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error("Message timed out: " + message.type)), 8000);
    chrome.runtime.sendMessage(id, message, response => {
      clearTimeout(timer);
      if (chrome.runtime.lastError || !response?.ok) fail(new Error(chrome.runtime.lastError?.message || response?.error));
      else ok(response.data);
    });
  }), { id, message });

  const grant = { taskId: randomUUID(), capability: "c".repeat(64) };
  assert.equal((await send({ type: "ping" })).splitSupported, true, "Use Chrome for Testing 155 or later.");
  assert.equal((await send({ type: "ping" })).dynamicProviders, true);
  const prompt = context.waitForEvent("page");
  assert.deepEqual(await send({ type: "permission", url: "https://billing.example.org/subscriptions" }), { permission: false });
  const permissionPage = await prompt;
  await permissionPage.getByText("https://billing.example.org", { exact: true }).waitFor();
  assert.equal(await worker.evaluate(() => chrome.permissions.contains({ origins: ["https://billing.example.org/*"] })), false);
  await permissionPage.close();
  await assert.rejects(send({ type: "permission", url: "http://billing.example.org/" }), /HTTPS/);
  const opened = await send({ type: "start", ...grant, url: fixtureOrigin + "/", expiresAt: new Date(Date.now() + 300000).toISOString() });
  assert.equal(opened.split, true);
  const provider = context.pages().find(candidate => candidate !== page) ?? await context.waitForEvent("page");
  await provider.waitForURL(fixtureOrigin + "/");

  const command = (tool, args = {}) => send({ type: "execute", ...grant, command: { id: randomUUID(), tool, ...args } });
  const observed = await command("observe_page");
  const link = observed.elements.find(element => element.label === "Manage membership");
  assert.ok(link?.navigable);
  assert.equal((await command("click_element", { element: link.id })).state, "ok");
  await provider.waitForURL("**/manage.html");
  assert.equal((await command("click_element", { element: link.id })).state, "stale");

  const offer = await command("observe_page");
  const final = offer.elements.find(element => element.label === "Confirm cancellation");
  assert.ok(final);
  assert.equal((await command("click_element", { element: final.id })).state, "blocked");
  await provider.getByRole("button", { name: "Confirm cancellation" }).click();
  await provider.waitForURL("**/receipt.html*");
  assert.deepEqual((await command("verify_cancellation")).evidence, ["Membership cancelled"]);

  await provider.goto(fixtureOrigin + "/sign-in.html");
  assert.deepEqual(await command("observe_page"), { state: "auth" });
  await assert.rejects(command("observe_page"), /paused/i);
  await provider.getByLabel("Sample password").fill("fixture-only");
  await provider.getByRole("button", { name: "Continue to membership" }).click();
  await provider.waitForURL("**/index.html*");
  await send({ type: "resume", ...grant });
  assert.equal((await command("observe_page")).state, "ok");

  await send({ type: "close", ...grant });
  assert.equal(context.pages().length, 1);

  const existing = await context.newPage();
  await existing.goto(fixtureOrigin + "/");
  await existing.evaluate(() => sessionStorage.setItem("tab-state", "present before connecting"));
  const reuse = { taskId: randomUUID(), capability: "c".repeat(64), url: fixtureOrigin + "/",
    expiresAt: new Date(Date.now() + 300000).toISOString(), reuseProviderTab: true };
  assert.equal((await send({ type: "start", ...reuse })).split, true);
  assert.equal(context.pages().length, 2);
  assert.equal((await send({ type: "execute", ...reuse, command: { id: randomUUID(), tool: "observe_page" } })).state, "ok");
  await send({ type: "close", ...reuse });
  assert.equal(existing.isClosed(), false);
  assert.equal(await existing.evaluate(() => sessionStorage.getItem("tab-state")), "present before connecting");
  console.log("Verified Split View, scoped messaging, sign-in handoff, receipt checking, tab cleanup and reuse of the original provider tab.");
} finally {
  await context?.close();
  dashboard.close();
  fixture.close();
}
