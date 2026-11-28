document.querySelector("#id").textContent = "Extension ID · " + chrome.runtime.id;
document.querySelector("#share").onclick = async () => {
  const status = document.querySelector("#status");
  try {
    const [tab] = await chrome.tabs.query({active:true,currentWindow:true});
    const entries = Object.entries(await chrome.storage.session.get(null));
    const tasks = entries.filter(([key,run]) => /^task:[a-f0-9-]{36}$/.test(key) &&
      !run.closed && run.tabId === tab?.id && run.expiresAt > Date.now() && tab.url && new URL(tab.url).origin === run.origin);
    if (tasks.length !== 1) throw Error("Open the paired provider tab and click the Untangle toolbar icon on that tab.");
    const [key,run] = tasks[0];
    const stream = await chrome.tabCapture.getMediaStreamId({targetTabId:run.tabId,consumerTabId:run.openerId});
    await chrome.storage.session.set({["mirror:" + key.slice(5)]:{stream,until:Date.now()+15000}});
    await chrome.tabs.update(run.openerId,{active:true});
    status.textContent = "Select Watch provider tab in Untangle.";
  } catch(error) { status.textContent = error.message; }
};
