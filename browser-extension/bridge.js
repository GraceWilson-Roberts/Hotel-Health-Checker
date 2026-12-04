"use strict";

const dashboard = "http://127.0.0.1:8765";
if (location.origin === dashboard && document.querySelector('meta[name="hotel-health-checker-background"][content="enabled"]')) {
  window.addEventListener("message", async event => {
    const request = event.data;
    if (event.source !== window || event.origin !== dashboard || request?.channel !== "hhc-browser-request"
        || typeof request.id !== "string" || !["ready", "scan"].includes(request.action)) return;

    let result;
    try {
      result = request.action === "ready" ? {ready:true} : await chrome.runtime.sendMessage({url:request.url});
    } catch {
      result = {error:"The browser extension could not finish. Refresh the dashboard and try again."};
    }
    window.postMessage({channel:"hhc-browser-reply", id:request.id, result}, dashboard);
  });
}
