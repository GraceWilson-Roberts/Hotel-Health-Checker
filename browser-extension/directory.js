"use strict";

const HOSTS = new Set(["virginatlantic.com", "www.virginatlantic.com", "holidays.virginatlantic.com"]);

function nameKey(value) {
  return String(value ?? "").normalize("NFKD").replace(/\p{Mark}/gu, "").toLowerCase()
    .replace(/[’']/g, "").replace(/&/g, " and ").match(/[\p{Letter}\p{Number}]+/gu)?.join(" ") ?? "";
}

function directoryAddress(value) {
  const url = new URL(value);
  if (url.protocol !== "https:" || !HOSTS.has(url.hostname) || url.username || url.password || url.port
    || !/^(?:\/[a-z]{2}(?:-[a-z]{2})?|\/[a-z]{2}\/[a-z]{2})?\/holidays\/(?:destinations\/.+|[^/]+-hotels(?:\.html)?\/?)$/i.test(url.pathname)
    || /-browse(?:\.html)?\/?$/i.test(url.pathname)) {
    throw Error("Open an official Virgin Atlantic Holidays destination directory first.");
  }
  return url;
}

function directoryIdentity(url) {
  const leaf = url.pathname.split("/").filter(Boolean).at(-1).replace(/\.html$/i, "").replace(/-hotels$/i, "");
  return nameKey(leaf);
}

function propertyLink(value, base) {
  try {
    const url = new URL(value, base);
    if (url.protocol !== "https:" || !HOSTS.has(url.hostname) || url.username || url.password || url.port) return "";
    if (!/\/holidays\/(?:destinations\/.+-browse(?:\.html)?\/?$|(?:hotels|accommodation)\/[^/]+\/?$)/i.test(url.pathname)) return "";
    return url.origin + url.pathname;
  } catch { return ""; }
}

function photoLink(value, base) {
  if (Array.isArray(value)) return value.map(item => photoLink(item, base)).find(Boolean) || "";
  if (value && typeof value === "object") return photoLink(value.contentUrl || value.url, base);
  if (typeof value !== "string" || !value) return "";
  try {
    const url = new URL(value, base);
    return url.protocol === "https:" && /^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}$/i.test(url.hostname)
      && !url.hostname.endsWith(".local") && !url.hostname.endsWith(".internal") && !url.username && !url.password && !url.port
      && !/logo|placeholder|\.svg$/i.test(url.pathname) ? url.href : "";
  } catch { return ""; }
}

function readDirectory(root, base) {
  const main = root.querySelector("main, [role=main]") || root;
  const names = new Map();
  const properties = new Map();
  function add(name, rawLink, rawPhoto) {
    if (typeof name !== "string" || !name.trim() || name.length > 160 || !nameKey(name)) return;
    const key = nameKey(name);
    const url = propertyLink(rawLink, base);
    const photo = photoLink(rawPhoto, base);
    const found = names.get(key) ?? {name:name.trim(), link:"", photo:""};
    names.set(key, {name:found.name, link:found.link || url, photo:found.photo || photo});
    if (url) properties.set(url, found.name);
  }
  for (const script of root.querySelectorAll('script[type="application/ld+json"], script[type="application/json"]')) {
    let pending;
    try { pending = [JSON.parse(script.textContent)]; } catch { continue; }
    while (pending.length) {
      const item = pending.pop();
      if (Array.isArray(item)) pending.push(...item);
      else if (item && typeof item === "object") {
        const types = [item["@type"]].flat().map(value => String(value).split("/").at(-1).toLowerCase());
        if (types.some(type => ["hotel", "resort", "lodgingbusiness", "motel"].includes(type))) add(item.name, item.url, item.image);
        if (item.hotelId || item.hotelCode || item.hCode) add(item.hotelName || item.propertyName, item.hotelUrl || item.url, item.hotelImage || item.image);
        pending.push(...Object.values(item));
      }
    }
  }
  for (const item of main.querySelectorAll("[data-hotel-name]")) add(item.dataset.hotelName, item.dataset.hotelUrl, item.dataset.hotelImage);
  for (const anchor of main.querySelectorAll("a[href]")) {
    const url = propertyLink(anchor.getAttribute("href"), base);
    if (!url) continue;
    const slug = new URL(url).pathname.split("/").filter(Boolean).at(-1).replace(/-browse(?:\.html)?$/i, "");
    const label = anchor.textContent.trim();
    const name = properties.get(url) || (nameKey(label) === nameKey(slug) ? label : slug.replaceAll("-", " "));
    const image = anchor.querySelector("img") || anchor.closest("article,[data-testid*='hotel-card']")?.querySelector("img");
    add(name, url, image?.currentSrc || image?.getAttribute("data-src") || image?.getAttribute("src"));
  }
  const pageText = main.textContent.replace(/\s+/g, " ");
  const counts = [...pageText.matchAll(/(?:showing\s+\d+\s*[-–]\s*\d+\s+of\s+([\d,]+)|([\d,]+)\s+hotels?\s+(?:found|available))/gi)]
    .map(match => Number((match[1] || match[2]).replaceAll(",", "")));
  const more = [...main.querySelectorAll("button,a")].some(item => !item.hasAttribute("disabled")
    && item.getAttribute("aria-disabled") !== "true" && /^(?:load|show|view|see) more(?: hotels| results)?$/i.test(item.textContent.trim()));
  return {listings:[...names.values()], complete: counts.length > 0 && counts.every(count => count === names.size) && !more};
}

async function readLoadedDirectory(expected) {
  const url = directoryAddress(location.href);
  if (expected && directoryIdentity(url) !== expected) throw Error("Virgin Atlantic Holidays opened a different destination.");
  const base = url.origin + url.pathname;
  let result = readDirectory(document, base);
  for (let wait = 0; wait < 10 && !result.listings.length && !result.complete; wait++) {
    await new Promise(resolve => setTimeout(resolve, 350));
    result = readDirectory(document, base);
  }
  for (let step = 0; step < 6 && !result.complete && result.listings.length; step++) {
    const main = document.querySelector("main, [role=main]") || document.body;
    const next = [...main.querySelectorAll("button[type=button], button:not([type])")].find(item =>
      !item.disabled && item.getAttribute("aria-disabled") !== "true" && item.getClientRects().length
      && /^(?:load|show|view|see) more(?: hotels| results)?$/i.test((item.getAttribute("aria-label") || item.textContent).trim()));
    if (!next) break;
    next.click();
    let updated = result;
    for (let wait = 0; wait < 6; wait++) {
      await new Promise(resolve => setTimeout(resolve, 350));
      updated = readDirectory(document, base);
      if (updated.complete || updated.listings.length > result.listings.length) break;
    }
    if (!updated.complete && updated.listings.length <= result.listings.length) break;
    result = updated;
  }
  if (directoryIdentity(directoryAddress(location.href)) !== directoryIdentity(url)) {
    throw Error("Virgin Atlantic Holidays opened another page during the scan.");
  }
  if (!result.listings.length) throw Error("The page has no readable listings yet. Wait for the hotel results to appear and try again.");
  return {type:"hotel-health-checker-directory", version:1, source:base, ...result};
}
