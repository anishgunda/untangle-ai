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
    args: ["--enable-unsafe-extension-debugging","--disable-extensions-except=" + extension, "--load-extension=" + extension],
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
  const identity = await send({type:"ping"});
  assert.match(identity.instance,/^[a-f0-9]{64}$/);
  assert.equal((await send({ type: "ping" })).dynamicProviders, true);
  const prompt = context.waitForEvent("page");
  assert.deepEqual(await send({ type: "permission", url: "https://billing.example.org/subscriptions" }), { permission: false });
  const permissionPage = await prompt;
  await permissionPage.getByText("https://billing.example.org", { exact: true }).waitFor();
  assert.equal(await worker.evaluate(() => chrome.permissions.contains({ origins: ["https://billing.example.org/*"] })), false);
  await permissionPage.close();
  await assert.rejects(send({ type: "permission", url: "http://billing.example.org/" }), /HTTPS/);
  const panel = await context.newPage();
  await panel.goto("chrome-extension://" + id + "/sidepanel.html");
  await panel.getByRole("button",{name:"Share this tab with Untangle"}).waitFor();
  await panel.close();

  const integrated = Boolean(process.env.EXTENSION_TEST_SUBSCRIPTION);
  const api = async (path,body,token=process.env.EXTENSION_TEST_TOKEN) => {
    const response = await fetch("http://127.0.0.1:8000/api/v1/live-cancellations" + path,{
      method:"POST",headers:{authorization:token,origin:"http://127.0.0.1:3100","content-type":"application/json"},body:JSON.stringify(body)});
    assert.equal(response.status,200,await response.clone().text());
    return (await response.json()).data;
  };
  const task = integrated ? await api("",{subscriptionId:process.env.EXTENSION_TEST_SUBSCRIPTION,
    pairing:{extension:id,instance:identity.instance}}) : {id:grant.taskId,capability:grant.capability};
  const fields = {taskId:task.id,capability:task.capability};
  const binding = {type:"start",...fields,url:fixtureOrigin+"/sign-in.html",expiresAt:task.expiresAt || new Date(Date.now()+300000).toISOString()};
  const opened = await send(binding);
  assert.equal(opened.split, identity.splitSupported, "Starting a task should open the provider beside Untangle when Chrome supports Split View");
  const provider = context.pages().find(candidate => candidate !== page) ?? await context.waitForEvent("page");
  await provider.waitForURL(fixtureOrigin+"/sign-in.html");
  await assert.rejects(send({type:"execute",...fields,command:{id:"bad",tool:"observe_page"}}),/authenticated extension bridge/);
  await send({type:"focus",...fields});
  if (!integrated) {
    if (opened.split) await worker.evaluate(async () => {
      const tabs = await chrome.tabs.query({url:"http://127.0.0.1:4173/*"});
      await chrome.tabs.unsplit(tabs[0].splitViewId);
    });
    await provider.goto(fixtureOrigin + "/");
    await provider.evaluate(() => { document.body.style.background = "rgb(34, 128, 72)"; });
    const devtools = await context.newCDPSession(provider);
    const browserTools = await context.browser().newBrowserCDPSession();
    const allTabs = await browserTools.send("Target.getTargets",{filter:[{type:"tab"}]});
    const tabTarget = allTabs.targetInfos.find(t=>t.url === provider.url());
    assert.ok(tabTarget, JSON.stringify(allTabs.targetInfos.map(t=>[t.type,t.url])));
    await browserTools.send("Extensions.triggerAction",{id,targetId:tabTarget.targetId});
    let target;
    for (let attempt=0;attempt<30 && !target;attempt++) {
      const result = await devtools.send("Target.getTargets");
      target = result.targetInfos.find(t=>t.url === "chrome-extension://"+id+"/sidepanel.html");
      if (!target) await new Promise(ok=>setTimeout(ok,100));
    }
    assert.ok(target,"Toolbar opens the real side panel");
    const {sessionId} = await devtools.send("Target.attachToTarget",{targetId:target.targetId,flatten:false});
    let sequence = 0;
    async function panelEval(expression) {
      const id = ++sequence;
      const response = new Promise(resolve=>{
        function received(event) {
          const data=JSON.parse(event.message);
          if(event.sessionId===sessionId && data.id===id) {devtools.off("Target.receivedMessageFromTarget",received);resolve(data);}
        }
        devtools.on("Target.receivedMessageFromTarget",received);
      });
      await devtools.send("Target.sendMessageToTarget",{sessionId,message:JSON.stringify({id,method:"Runtime.evaluate",
        params:{expression,userGesture:true,returnByValue:true,awaitPromise:true}})});
      const data=await response;
      assert.ok(!data.error && !data.result.exceptionDetails,JSON.stringify(data));
      return data.result.result.value;
    }
    await panelEval("document.readyState==='complete' || new Promise(ok=>window.addEventListener('load',ok,{once:true}))");
    await panelEval("document.querySelector('#share').onclick()");
    const status = await panelEval("document.querySelector('#status').textContent");
    assert.match(status,/Watch provider tab/,status);
    const {stream}=await send({type:"mirror",...fields});
    await page.evaluate(async stream=>{
      const media = await navigator.mediaDevices.getUserMedia({audio:false,video:{mandatory:{chromeMediaSource:"tab",chromeMediaSourceId:stream}}});
      const video = document.createElement("video");
      video.muted = true;
      video.srcObject = media;
      document.body.append(video);
      await video.play();
    },stream);
    const frameHasColor = async rgb => page.waitForFunction(expected => {
      const video = document.querySelector("video");
      if (!video.videoWidth) return false;
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 1;
      const drawing = canvas.getContext("2d");
      drawing.drawImage(video, video.videoWidth >> 1, video.videoHeight >> 1, 1, 1, 0, 0, 1, 1);
      const pixel = drawing.getImageData(0,0,1,1).data;
      return expected.every((value,index) => Math.abs(pixel[index]-value)<10);
    },rgb,{timeout:7000});
    await frameHasColor([34,128,72]);
    const before = await send({type:"tabState",...fields});
    await provider.evaluate(() => {
      document.querySelector("#show-billing").click();
      document.body.style.background = "rgb(24, 64, 185)";
    });
    await frameHasColor([24,64,185]);
    await provider.goto(fixtureOrigin + "/manage.html");
    await provider.evaluate(() => { document.body.style.background = "rgb(155, 29, 87)"; });
    const after = await send({type:"tabState",...fields});
    assert.notEqual(before.revision,after.revision,"The bound provider tab changed documents");
    await frameHasColor([155,29,87]);
    await page.evaluate(() => document.querySelector("video").srcObject.getTracks().forEach(track => track.stop()));

  }
  if (integrated) {
    const invoke = (action,body={})=>api("/"+task.id+"/"+action,{capability:task.capability,...body});
    const ticket=await invoke("pair");
    await send({type:"pair",...fields,...ticket});
    async function waitFor(status) {
      for (let attempt=0;attempt<38;attempt++) {
        const state=await invoke("poll");
        assert.equal(state.command,null);
        if(state.status===status)return state;
        await new Promise(ok=>setTimeout(ok,550));
      }
      throw Error("Timed out waiting for "+status);
    }
    await waitFor("waiting_for_login");
    await provider.getByLabel("Sample password").fill("fixture-only");
    await provider.getByRole("button",{name:"Continue to membership"}).click();
    await provider.waitForURL("**/index.html*");
    await provider.evaluate(() => {
      const billing = document.getElementById("show-billing");
      new MutationObserver(() => {
        if (billing.style.outline.includes("865aff") || billing.style.outline.includes("134, 90, 255")) {
          sessionStorage.setItem("untangle-visible-action", "yes");
        }
      }).observe(billing,{attributes:true,attributeFilter:["style"]});
    });
    await send({type:"probe",...fields});
    await invoke("control",{action:"ready"});
    const review = await waitFor("waiting_for_login");
    assert.equal(review.blockedReason,"REVIEW_DESTINATION");
    assert.equal(new URL(provider.url()).origin,fixtureOrigin);
    await send({type:"probe",...fields});
    await invoke("control",{action:"ready"});
    const pending=await waitFor("waiting_for_approval");
    await provider.waitForURL("**/manage.html");
    assert.equal(await provider.evaluate(() => sessionStorage.getItem("untangle-visible-action")), "yes");
    assert.equal((await send(binding)).split, opened.split, "Navigation stays in the original Split View");
    assert.ok(!pending.events.some(event => event.message === "Following a membership link."), "Paired activity should follow Chrome's result");
    await provider.getByRole("button",{name:"Confirm cancellation"}).click();
    await invoke("control",{action:"approve",approvalId:pending.approval.id});
    assert.equal((await waitFor("completed")).outcome,"immediate");
  }
  await send({ type:"close",...fields });
  assert.equal(context.pages().length,1);
  if (!integrated) {
    assert.equal(identity.batchSupported, true);
    assert.equal((await send({type:"batchPermission",urls:["https://billing.example.org/"],checkOnly:true})).permission,false);
    assert.equal((await send({type:"batchPermission",urls:[fixtureOrigin+"/",fixtureOrigin+"/manage.html"]})).permission,true);
    const batch = Array.from({length:4}, () => ({
      type:"start",taskId:randomUUID(),capability:"f".repeat(64),batch:true,background:true,
      expiresAt:new Date(Date.now()+3600000).toISOString(),url:fixtureOrigin+"/manage.html",
    }));
    // Use four distinct task bindings for one extension installation.
    for (const item of batch) {
      assert.equal((await send(item)).split,false);
    }
    const providerCount = () => worker.evaluate(async () => (await chrome.tabs.query({url:"http://127.0.0.1:4173/*"})).length);
    assert.equal(await providerCount(),4);
    for (const task of batch) {
      const preview = await send({...task,background:false});
      assert.equal(preview.split, identity.splitSupported);
      assert.equal(await providerCount(),4,"Preview reuses the batch task's original provider tab");
    }
    for (const task of batch) await send({...task,type:"close"});
    assert.equal(context.pages().length,1);
  }
  console.log(integrated ? "Real Chrome, FastAPI, signed test identity and PostgreSQL verified with fixture H tool calls." :
    "Unpacked extension, panel document, provider permission, tab binding, native takeover and website command denial passed.");
} finally {
  await context?.close();
  dashboard.close();
  fixture.close();
}
