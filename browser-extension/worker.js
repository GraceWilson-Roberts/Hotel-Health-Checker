"use strict";

importScripts("directory.js");

const dashboard = "http://127.0.0.1:8765";
let scanning = false;

async function scanTab(value, windowId) {
  const requested = directoryAddress(value);
  const destination = directoryIdentity(requested);
  const tab = await chrome.tabs.create({url:requested.origin + requested.pathname, active:false, windowId});
  const target = {tabId:tab.id};
  try {
    const deadline = Date.now() + 22000;
    let loaded;
    while (Date.now() < deadline) {
      const current = await chrome.tabs.get(tab.id);
      if (current.status === "complete" && current.url && current.url !== "about:blank") {
        try { loaded = directoryAddress(current.url); } catch { break; }
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    if (!loaded || directoryIdentity(loaded) !== destination) {
      throw Error("The browser could not open this hotel directory. Check that the destination page loads in Edge or Chrome.");
    }

    await chrome.scripting.executeScript({target, files:["directory.js"]});
    const [capture] = await chrome.scripting.executeScript({
      target, args:[destination],
      func: async expected => {
        try { return {data:await readLoadedDirectory(expected)}; }
        catch (error) { return {error:error.message}; }
      },
    });
    return capture?.result || {error:"The hotel directory closed before it could be read."};
  } finally {
    await chrome.tabs.remove(tab.id).catch(() => {});
  }
}

chrome.runtime.onMessage.addListener((request, sender, respond) => {
  if (sender.origin !== dashboard || !sender.tab || typeof request?.url !== "string") return;
  if (scanning) {
    respond({error:"A browser scan is already running. Try again when it finishes."});
    return;
  }
  scanning = true;
  const finish = result => {
    scanning = false;
    respond(result);
  };
  scanTab(request.url, sender.tab.windowId)
    .then(finish, error => finish({error:error.message}));
  return true;
});
