"use strict";

const $ = id => document.getElementById(id);
const ALL = "";
const UNASSIGNED = "Unassigned destination";
const OFFICIAL = "https://www.virginatlantic.com/holidays/destinations/";
const HOSTS = new Set(["virginatlantic.com", "www.virginatlantic.com", "holidays.virginatlantic.com"]);
const sourceFields = {
  sales: {
    code: ["H code", "hcode", "hotel code", "property code"],
    hotel: ["Hotel", "hotel name", "property name", "property", "hotel description"],
    destination: ["Destination", "destination name", "resort", "location", "country"],
    date: ["Last sold date", "last sold", "last sale", "last sale date", "last booking date", "date last sold"],
  },
  salus: {
    code: ["H code", "hcode", "hotel code", "property code"],
    destination: ["Destination", "destination name", "resort", "location", "country"],
    supplier: ["Supplier", "supplier name"],
    status: ["Status", "sale status", "on sale", "supplier status", "on sale status"],
  },
};
const requiredFields = {sales: new Set(["hotel", "date"]), salus: new Set(["code"])};
const sourceLabels = {sales: "Sales workbook", salus: "Salus supplier list"};
const backgroundMarker = 'meta[name="hotel-health-checker-background"][content="enabled"]';
const backgroundScan = location.protocol === "http:" && location.hostname === "127.0.0.1"
  && document.querySelector(backgroundMarker) !== null;
const htmlTemplate = document.documentElement.cloneNode(true);
htmlTemplate.querySelector(backgroundMarker)?.remove();
const snapshotSlot = htmlTemplate.querySelector("#embedded-data");
snapshotSlot.textContent = "null";
const state = {
  saved: {}, demo: false, destination: ALL, focus: ALL, limit: 12,
  evidence: {}, confirmations: {}, sampleConfirmations: {},
};
let storage;
let snapshotMode = false;
let loadingDestination = null;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(label, onClick, className) {
  const element = node("button", label, className);
  element.type = "button";
  element.addEventListener("click", onClick);
  return element;
}

function link(label, url) {
  const element = node("a", label);
  element.href = url;
  element.target = "_blank";
  element.rel = "noopener noreferrer";
  return element;
}

function nameKey(value) {
  return String(value ?? "").normalize("NFKD").replace(/\p{Mark}/gu, "").toLowerCase()
    .replace(/[’']/g, "").replace(/&/g, " and ").match(/[\p{Letter}\p{Number}]+/gu)?.join(" ") ?? "";
}

function codeKey(value) {
  return String(value ?? "").trim().toUpperCase();
}

function database() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("hotel-health-checker-standalone", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("files");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function requestStorage(mode, operation) {
  return new Promise((resolve, reject) => {
    const tx = storage.transaction("files", mode);
    const request = operation(tx.objectStore("files"));
    tx.oncomplete = () => resolve(request.result);
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

function storageNote(text) {
  $("storage-note").textContent = text;
  $("storage-note").hidden = false;
}

async function remember(key, value) {
  if (storage) {
    try {
      await requestStorage("readwrite", store => store.put(value, key));
      return true;
    } catch {
      storageNote("Browser storage could not save these changes. They are available while this page stays open.");
    }
  }
  return false;
}

function csvRows(content) {
  const text = content.replace(/^\ufeff/, "");
  const first = text.split(/\r?\n/, 1)[0].replace(/"(?:""|[^"])*"/g, "");
  const delimiter = [",", ";", "\t"].reduce((best, char) =>
    first.split(char).length > first.split(best).length ? char : best, ",");
  const rows = [];
  let row = [], field = "", quoted = false;
  const finishRow = () => {
    if ([...row, field].some(value => value.trim())) rows.push([...row, field]);
    row = [];
    field = "";
  };
  for (let index = 0; index < text.length; index++) {
    const char = text[index];
    if (quoted) {
      if (char === '"' && text[index + 1] === '"') {
        field += char;
        index++;
      } else if (char === '"') quoted = false;
      else field += char;
    } else if (char === '"' && !field) quoted = true;
    else if (char === delimiter) {
      row.push(field);
      field = "";
    } else if (char === "\r" || char === "\n") {
      finishRow();
      if (char === "\r" && text[index + 1] === "\n") index++;
    } else field += char;
  }
  if (quoted) throw Error("The CSV contains an unfinished quoted field.");
  if (row.length || field) finishRow();
  return rows;
}

function cellText(cell) {
  let value = cell.value;
  if (value && typeof value === "object" && !(value instanceof Date)) value = value.result ?? cell.text;
  if (value instanceof Date) return value.toISOString().slice(0, 10);
  if (typeof value === "number" && /^0+$/.test(cell.numFmt || "")) return String(value).padStart(cell.numFmt.length, "0");
  return String(value ?? "").trim();
}

async function sheetsFrom(file) {
  if (file.size > 50 * 1024 * 1024) throw Error("Choose a workbook or CSV under 50 MB.");
  if (/\.csv$/i.test(file.name)) {
    const rows = csvRows(await file.text());
    return [{name: "CSV", rows: () => rows}];
  }
  if (!/\.xlsx$/i.test(file.name)) throw Error("Choose an XLSX or CSV file.");
  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.load(await file.arrayBuffer());
  return workbook.worksheets.map(sheet => ({
    name: sheet.name,
    rows: () => {
      const rows = [];
      sheet.eachRow(row => {
        const values = [];
        row.eachCell({includeEmpty: true}, (cell, column) => { values[column - 1] = cellText(cell); });
        rows.push(values);
      });
      return rows;
    },
  }));
}

function labelled(text, input) {
  const label = node("label", text);
  label.append(input);
  return label;
}

function selectOptions(values) {
  const select = node("select");
  for (const [value, title] of values) {
    const option = node("option", title);
    option.value = value;
    select.append(option);
  }
  return select;
}

function salusStatusMapping(column, rows) {
  const fields = node("div", null, "column-grid");
  const selections = {};
  const update = () => {
    fields.replaceChildren();
    const values = column.value === "" ? [] : [...new Set(rows.map(row => String(row[Number(column.value)] ?? "").trim()).filter(Boolean))].sort();
    for (const [label, defaults] of [["On sale", ["on sale"]], ["Off sale", ["off sale", "not on sale"]]]) {
      const picker = selectOptions(values.map(value => [value, value]));
      picker.multiple = true;
      picker.size = Math.max(2, Math.min(5, values.length));
      for (const option of picker.options) option.selected = defaults.includes(nameKey(option.value));
      selections[label] = picker;
      if (values.length) fields.append(labelled(label + " values", picker));
    }
  };
  column.addEventListener("change", update);
  update();
  return {fields, values: label => [...selections[label].selectedOptions].map(option => nameKey(option.value))};
}

function sourceEditor(slot) {
  const section = node("section", null, "panel file-card");
  section.append(node("h3", sourceLabels[slot]));
  section.append(node("p", state.saved[slot]?.name || "Choose an XLSX or CSV file.", "muted"));
  const input = node("input");
  input.type = "file";
  input.accept = ".xlsx,.csv";
  section.append(labelled("Upload " + sourceLabels[slot].toLowerCase(), input));
  const fields = node("div", null, "uploads");
  const status = node("p", "", "message");
  status.role = "status";
  section.append(fields, status);

  input.addEventListener("change", async () => {
    fields.replaceChildren();
    const file = input.files[0];
    if (!file) return;
    status.textContent = "Opening " + file.name + "…";
    try {
      const sheets = await sheetsFrom(file);
      if (input.files[0] !== file) return;
      if (!sheets.length) throw Error("The workbook has no sheets.");
      const worksheet = selectOptions(sheets.map((sheet, index) => [String(index), sheet.name]));
      const mapping = node("div", null, "column-grid");
      const setMapping = () => {
        mapping.replaceChildren();
        const [header, ...data] = sheets[Number(worksheet.value)].rows();
        if (!header?.some(Boolean)) {
          mapping.append(node("p", "This sheet has no column headings."));
          return;
        }
        const columns = {};
        for (const [field, aliases] of Object.entries(sourceFields[slot])) {
          const options = [...header].flatMap((title, index) => title ? [[String(index), title]] : []);
          const select = selectOptions([["", requiredFields[slot].has(field) ? "Choose a column" : "None"], ...options]);
          const matches = options.find(([, title]) => aliases.some(alias => nameKey(alias) === nameKey(title)));
          select.value = matches?.[0] ?? "";
          columns[field] = select;
          mapping.append(labelled(aliases[0], select));
        }
        const statuses = slot === "salus" ? salusStatusMapping(columns.status, data) : null;
        if (statuses) mapping.append(statuses.fields);
        const save = button(state.saved[slot] ? "Replace saved file" : "Save file", async () => {
          if ([...requiredFields[slot]].some(field => columns[field].value === "")) {
            status.textContent = "Choose the required columns before saving.";
            return;
          }
          const selected = Object.values(columns).map(input => input.value).filter(Boolean);
          if (new Set(selected).size !== selected.length) {
            status.textContent = "Choose a different column for each field.";
            return;
          }
          const rows = data.map(row => Object.fromEntries(Object.entries(columns).map(([key, select]) =>
            [key, select.value === "" ? "" : String(row[Number(select.value)] ?? "").trim()])));
          const saved = {name: file.name, rows};
          if (statuses) {
            saved.onSale = statuses.values("On sale");
            saved.offSale = statuses.values("Off sale");
            if (saved.onSale.some(value => saved.offSale.includes(value))) {
              status.textContent = "A Salus value can only mean on sale or off sale.";
              return;
            }
          }
          state.saved[slot] = saved;
          state.demo = false;
          await remember(slot, saved);
          selectDestination(ALL);
          renderSources();
        }, "primary");
        mapping.append(save);
      };
      worksheet.addEventListener("change", setMapping);
      if (sheets.length > 1) fields.append(labelled("Worksheet", worksheet));
      fields.append(mapping);
      setMapping();
      status.textContent = "";
    } catch (error) {
      status.textContent = error.message || "This workbook could not be read.";
    }
  });
  return section;
}

function renderSources() {
  $("uploads").replaceChildren(sourceEditor("sales"), sourceEditor("salus"));
}

function utcDate(year, month, day) {
  const value = new Date(Date.UTC(year, month - 1, day));
  return value.getUTCFullYear() === year && value.getUTCMonth() === month - 1 && value.getUTCDate() === day
    ? value.getTime() : null;
}

function parseSold(value) {
  const text = String(value ?? "").trim();
  let match = text.match(/^(\d{4})-(\d{2})-(\d{2})(?:$|[ T])/);
  if (match) return utcDate(Number(match[1]), Number(match[2]), Number(match[3]));
  match = text.match(/^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})$/);
  if (match) return utcDate(Number(match[3]), Number(match[2]), Number(match[1]));
  if (/[a-z]{3}/i.test(text)) {
    const parsed = new Date(text);
    if (Number.isFinite(parsed.getTime())) return Date.UTC(parsed.getFullYear(), parsed.getMonth(), parsed.getDate());
  }
  return null;
}

function grouped(rows, key, skipEmpty = false) {
  const index = new Map();
  rows.forEach((row, position) => {
    const value = key(row);
    if (!value && skipEmpty) return;
    const id = value || "row:" + position;
    if (!index.has(id)) index.set(id, []);
    index.get(id).push(row);
  });
  return index;
}

const generic = new Set("a an and at by for in of on the to hotel hotels resort resorts beach spa suite suites villa villas lodge inn".split(" "));

function stringRatio(left, right) {
  left = left.slice(0, 240);
  right = right.slice(0, 240);
  if (!left || !right) return 0;
  const row = new Uint16Array(right.length + 1);
  for (const character of left) {
    let diagonal = 0;
    for (let index = 1; index <= right.length; index++) {
      const previous = row[index];
      row[index] = character === right[index - 1] ? diagonal + 1 : Math.max(row[index], row[index - 1]);
      diagonal = previous;
    }
  }
  return 2 * row[right.length] / (left.length + right.length);
}

function similarity(left, right) {
  if (left === right && left) return 100;
  const meaningful = text => [...new Set(text.split(" ").filter(word => word && !generic.has(word)))];
  const a = meaningful(left), b = meaningful(right);
  if (!a.length || !b.length) return 0;
  const common = a.filter(word => b.includes(word)).length;
  const one = a.join(" "), two = b.join(" ");
  if (common >= 2) {
    const factor = 0.47 * common / Math.min(a.length, b.length)
      + 0.31 * 2 * common / (a.length + b.length) + 0.22 * stringRatio(one, two);
    return Math.min(99, Math.round(100 * factor));
  }
  if (Math.min(one.length, two.length) >= 9 && 2 * Math.min(left.length, right.length) / (left.length + right.length) >= .9) {
    const spelling = stringRatio(left, right);
    if (spelling >= .9) return Math.round(95 * spelling);
  }
  return 0;
}

function websiteMatch(row, duplicate) {
  const key = nameKey(row.destination);
  const check = (state.demo ? BUNDLE.evidence : state.evidence)[key];
  const confirmations = state.demo ? state.sampleConfirmations : state.confirmations;
  const saved = row.code && confirmations[JSON.stringify([key, row.code])];
  const listings = check?.listings ?? [];
  const exact = listings.filter(item => nameKey(item.name) === nameKey(saved || row.hotel));
  if (!check) return {status: saved ? "Confirmed name · scan needed" : "Not checked", listing: saved ? {name:saved} : null, listings};
  if (exact.length > 1 || (duplicate && !saved)) return {status: "Review duplicate name", listing: null, listings};
  if (exact.length === 1) return {status: "Listed online", listing: exact[0], score: similarity(nameKey(row.hotel), nameKey(exact[0].name)), saved, listings};
  if (saved) return {status: check.complete ? "Confirmed name · not found" : "Confirmed name · import may be partial", listing:{name:saved}, saved, listings};
  const candidates = listings.map(listing => ({listing, score: similarity(nameKey(row.hotel), nameKey(listing.name))}))
    .filter(item => item.score >= 70).sort((a, b) => b.score - a.score || a.listing.name.localeCompare(b.listing.name));
  return candidates.length
    ? {...candidates[0], status:"Possible match · review", listings}
    : {status:check.complete ? "Not found on imported page" : "Unconfirmed · import may be partial", listing:null, listings};
}

function reportRows() {
  const sales = state.demo ? BUNDLE.sales : state.saved.sales?.rows ?? [];
  const salus = state.demo ? BUNDLE.salus : state.saved.salus?.rows;
  const onValues = state.demo ? ["on sale"] : state.saved.salus?.onSale ?? ["on sale"];
  const offValues = state.demo ? ["off sale", "not on sale"] : state.saved.salus?.offSale ?? ["off sale", "not on sale"];
  const supplierIndex = grouped(salus ?? [], row => codeKey(row.code), true);
  const today = new Date();
  const asOf = state.demo ? Date.UTC(2026, 11, 3) : Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  const threshold = Math.max(1, Math.min(3650, Number($("threshold").value) || 90));
  const rows = [];
  for (const group of grouped(sales, row => codeKey(row.code)).values()) {
    const entries = group.map(row => ({...row, sold: parseSold(row.date)}));
    const latest = entries.reduce((best, row) => (row.sold ?? -Infinity) > (best.sold ?? -Infinity) ? row : best);
    const code = codeKey(latest.code);
    const linked = code ? supplierIndex.get(code) ?? [] : [];
    const saleDestinations = new Map(group.filter(row => nameKey(row.destination)).map(row => [nameKey(row.destination), row.destination]));
    const supplierDestinations = new Map(linked.filter(row => nameKey(row.destination)).map(row => [nameKey(row.destination), row.destination]));
    const destination = supplierDestinations.size === 1 ? [...supplierDestinations.values()][0]
      : saleDestinations.size === 1 ? [...saleDestinations.values()][0] : UNASSIGNED;
    const guess = linked.map(row => nameKey(row.status));
    const salusStatus = !salus ? "Salus not loaded" : !code ? "Missing H code"
      : !linked.length ? "No H code match in Salus" : supplierDestinations.size > 1 ? "Review Salus destinations"
      : guess.some(value => onValues.includes(value)) ? "On sale" : guess.every(value => offValues.includes(value)) ? "Off sale" : "Status unconfirmed";
    const days = latest.sold != null && latest.sold <= asOf ? Math.floor((asOf - latest.sold) / 86400000) : null;
    rows.push({
      code, destination, hotel: latest.hotel || group.find(row => row.hotel)?.hotel || "Unnamed hotel",
      lastSold: latest.sold != null ? new Date(latest.sold).toISOString().slice(0, 10) : "",
      days, recency: days == null ? "Dates to review" : days >= threshold ? "Overdue" : "Sold recently",
      salusStatus,
    });
  }
  const labels = new Map(rows.map(row => [nameKey(row.destination), row.destination]));
  for (const row of rows) row.destination = labels.get(nameKey(row.destination));
  const duplicateKey = row => JSON.stringify([row.destination, nameKey(row.hotel)]);
  const duplicates = grouped(rows, duplicateKey);
  return rows.sort((a, b) => (b.days ?? -1) - (a.days ?? -1)).map(row => ({
    ...row, website: websiteMatch(row, duplicates.get(duplicateKey(row)).length > 1),
  }));
}

function totals(rows) {
  return {
    hotels: rows.length,
    overdue: rows.filter(row => row.recency === "Overdue").length,
    recent: rows.filter(row => row.recency === "Sold recently").length,
    review: rows.filter(row => row.recency === "Dates to review").length,
  };
}

const world = (() => {
  const topology = BUNDLE.topology;
  const {scale, translate} = topology.transform;
  const arcs = topology.arcs.map(arc => {
    let x = 0, y = 0;
    return arc.map(([dx, dy]) => {
      x += dx; y += dy;
      return [x * scale[0] + translate[0], y * scale[1] + translate[1]];
    });
  });
  return topology.objects.countries.geometries.flatMap(shape => {
    const polygons = shape.type === "Polygon" ? [shape.arcs] : shape.arcs;
    return polygons.map(polygon => polygon.map(ring => ring.flatMap((id, index) => {
      const points = id >= 0 ? arcs[id] : arcs[~id].slice().reverse();
      return index ? points.slice(1) : points;
    })));
  });
})();

function drawMap(destinations) {
  const canvas = $("map-drawing");
  const markers = $("markers");
  const {width, height} = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);
  const centre = BUNDLE.places[nameKey(state.focus)] ?? [0, 12];
  const zoom = state.focus ? 3.1 : 1;
  const scale = Math.min(width / 355, height / 156) * zoom;
  const project = ([lon, lat]) => [width / 2 + (lon - centre[0]) * scale, height / 2 - (lat - centre[1]) * scale];
  context.fillStyle = "#e6dbe7";
  context.strokeStyle = "#fff8fd";
  context.lineWidth = .5;
  for (const polygon of world) {
    for (const offset of [-360, 0, 360]) {
      context.beginPath();
      for (const ring of polygon) {
        let previous = ring[0][0] + offset;
        ring.forEach(([rawLon, lat], index) => {
          const lon = rawLon + 360 * Math.round((previous - rawLon) / 360);
          context[index === 0 ? "moveTo" : "lineTo"](...project([lon, lat]));
          previous = lon;
        });
        context.closePath();
      }
      context.fill("evenodd");
      context.stroke();
    }
  }
  markers.replaceChildren();
  for (const [destination, hotels] of destinations) {
    const position = BUNDLE.places[nameKey(destination)];
    if (!position) continue;
    const [longitude, latitude] = position;
    const [x, y] = project([longitude + 360 * Math.round((centre[0] - longitude) / 360), latitude]);
    if (x < 10 || y < 10 || x > width - 10 || y > height - 10) continue;
    const total = totals(hotels);
    const marker = button("", () => selectDestination(destination, true), "marker" + (total.overdue ? " overdue" : ""));
    const size = Math.min(26, 14 + Math.sqrt(total.hotels) * 3);
    Object.assign(marker.style, {left:x + "px", top:y + "px", width:size + "px", height:size + "px"});
    const label = destination + " · " + total.overdue + " overdue · " + total.recent + " recently sold";
    marker.title = label;
    marker.setAttribute("aria-label", label);
    marker.setAttribute("aria-pressed", String(destination === state.focus));
    markers.append(marker);
  }
}

function selectDestination(value, zoom = false) {
  state.destination = value;
  $("website-load-status").textContent = "";
  if (zoom || !value) state.focus = value;
  state.limit = value ? 12 : 100;
  $("layout").value = value ? "cards" : "table";
  render();
}

function websiteField(row) {
  const detail = node("span", row.website.status);
  if (row.website.listing) {
    detail.append(node("br"));
    const name = row.website.listing.name;
    detail.append(row.website.listing.link ? link(name, row.website.listing.link) : node("span", name));
    if (row.website.score != null) detail.append(node("small", " · " + row.website.score + "%"));
  }
  return detail;
}

function reviewControl(row) {
  if (!row.code || (!row.website.listings.length && !row.website.saved)) return null;
  const details = node("details");
  details.append(node("summary", "Review website name"));
  const confirmations = state.demo ? state.sampleConfirmations : state.confirmations;
  const id = JSON.stringify([nameKey(row.destination), row.code]);
  if (row.website.listings.length) {
    const picker = selectOptions([["", "Choose a listing"], ...row.website.listings.map(item => [item.name, item.name])]);
    picker.value = row.website.listing?.name ?? "";
    details.append(labelled("Website hotel name", picker), button("Confirm name", async () => {
      if (!picker.value) return;
      confirmations[id] = picker.value;
      if (!state.demo) await remember("confirmations", confirmations);
      render();
    }));
  }
  if (confirmations[id]) details.append(button("Forget confirmed name", async () => {
    delete confirmations[id];
    if (!state.demo) await remember("confirmations", confirmations);
    render();
  }));
  return details;
}

function card(row) {
  const result = node("article", null, "card");
  if (row.website.listing?.photo) {
    const image = node("img");
    image.src = row.website.listing.photo;
    image.alt = "Directory photo of " + row.website.listing.name;
    image.loading = "lazy";
    image.referrerPolicy = "no-referrer";
    result.append(image);
  }
  result.append(node("h3", row.hotel), node("p", [row.code, row.lastSold && "Last sold " + row.lastSold].filter(Boolean).join(" · "), "muted"));
  for (const [label, status] of [["Sales", row.recency], ["Salus", row.salusStatus], ["Website", row.website.status]]) {
    const line = node("div", null, "status-line");
    const tone = ["On sale", "Sold recently", "Listed online"].includes(status) ? "good"
      : ["Off sale", "Overdue"].includes(status) ? "alert" : status.startsWith("Possible") ? "possible" : "";
    line.append(node("span", label), node("span", status, "tag " + tone));
    result.append(line);
  }
  if (row.website.listing) result.append(node("p", row.website.listing.name, "muted"));
  if (row.website.saved) result.append(node("p", "Confirmed website name", "muted"));
  if (row.website.score != null && row.website.status.startsWith("Possible")) result.append(node("p", row.website.score + "% name similarity", "muted"));
  if (row.website.listing?.link) result.append(link("Open hotel ↗", row.website.listing.link));
  const review = reviewControl(row);
  if (review) result.append(review);
  return result;
}

function hotelTable(rows) {
  const outer = node("div", null, "table-scroll");
  const table = node("table");
  const head = table.createTHead().insertRow();
  for (const label of ["H code", "Hotel", "Destination", "Last sold", "Days since sold", "Sales", "Salus", "Website"]) {
    const column = node("th", label);
    column.scope = "col";
    head.append(column);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const entry = body.insertRow();
    for (const value of [row.code, row.hotel, row.destination, row.lastSold, row.days ?? "", row.recency, row.salusStatus]) entry.insertCell().textContent = value;
    entry.insertCell().append(websiteField(row));
  }
  outer.append(table);
  return outer;
}

let currentRows = [];
let currentDestinations = new Map();
let filtered = [];

function renderReview() {
  const scope = state.destination ? currentDestinations.get(state.destination) ?? [] : currentRows;
  const query = [$("sales-filter").value, $("salus-filter").value];
  filtered = scope.filter(row => (!query[0] || row.recency === query[0]) && (!query[1] || row.salusStatus === query[1]));
  $("review-title").textContent = state.destination ? state.destination + " hotels" : "All sold hotels";
  const total = totals(scope);
  $("recency-summary").textContent = total.overdue + " overdue · " + total.recent + " recently sold · " + total.review + " dates to review";
  const canLoadDirectory = state.destination && state.destination !== UNASSIGNED && !state.demo;
  $("load-directory").disabled = !canLoadDirectory || loadingDestination !== null;
  $("load-directory").title = canLoadDirectory ? "" : "Select a destination from your hotel data first.";
  $("import-capture").hidden = !canLoadDirectory;
  $("result-count").textContent = filtered.length + " of " + scope.length + " hotels shown";
  $("results").replaceChildren();
  const visible = filtered.slice(0, state.limit);
  if (!visible.length) $("results").append(node("p", "No hotels match these filters.", "message"));
  else if ($("layout").value === "table") $("results").append(hotelTable(visible));
  else {
    const grid = node("div", null, "cards");
    for (const row of visible) grid.append(card(row));
    $("results").append(grid);
  }
  $("more-results").hidden = visible.length >= filtered.length;
}

function render() {
  currentRows = reportRows();
  currentDestinations = grouped(currentRows, row => row.destination);
  if (state.destination && !currentDestinations.has(state.destination)) state.destination = ALL;
  if (state.focus && !currentDestinations.has(state.focus)) state.focus = ALL;
  $("source-summary").textContent = state.demo ? "Sample data" : [state.saved.sales?.name, state.saved.salus?.name].filter(Boolean).join(" · ");
  $("save-html").hidden = state.demo || !state.saved.sales;
  $("dashboard").hidden = !currentRows.length;
  $("empty").hidden = !!currentRows.length;
  $("empty").textContent = state.saved.sales && !state.demo
    ? "The saved sales workbook has no hotel rows. Select Refresh data to replace it."
    : "Select Refresh data to load a sales workbook or try Sample data.";
  if (!currentRows.length) {
    $("load-directory").disabled = true;
    $("import-capture").hidden = true;
    return;
  }
  const total = totals(currentRows);
  $("metrics").replaceChildren();
  for (const [label, count] of [["Hotels in sales file", total.hotels], ["Sold recently", total.recent], ["Overdue", total.overdue], ["Dates to review", total.review]]) {
    const metric = node("div", label, "metric");
    metric.append(node("strong", count.toLocaleString("en-GB")));
    $("metrics").append(metric);
  }
  $("destinations").replaceChildren();
  for (const destination of [ALL, ...[...currentDestinations.keys()].sort((a,b) => a.localeCompare(b))]) {
    const tab = button(destination || "All destinations", () => selectDestination(destination));
    tab.setAttribute("aria-pressed", String(destination === state.destination));
    $("destinations").append(tab);
  }
  $("map-heading").textContent = state.focus ? "Map · " + state.focus : "World map";
  $("reset-map").hidden = !state.focus;
  $("map-caption").textContent = state.focus
    ? "Select Reset world view to see every destination marker."
    : "Red markers show destinations with overdue hotels. Use the destination buttons for locations without a marker.";
  drawMap(currentDestinations);
  renderReview();
}

function directoryUrl(destination) {
  const key = nameKey(destination);
  const slug = ["united states", "united states of america", "u s a"].includes(key) ? "usa" : key.replaceAll(" ", "-");
  return OFFICIAL + slug + "-hotels";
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

function parseDirectory(text, base) {
  const template = document.createElement("template");
  template.innerHTML = text;
  return readDirectory(template.content, base);
}

async function captureDirectory() {
  try {
    const url = directoryAddress(location.href);
    const base = url.origin + url.pathname;
    let result = readDirectory(document, base);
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
    if (!result.listings.length) throw Error("The page has no readable listings yet. Wait for the hotel results to appear and try again.");
    const capture = {type:"hotel-health-checker-directory", version:1, source:base, ...result};
    const filename = directoryIdentity(url).replaceAll(" ", "-") || "destination";
    downloadFile(new Blob([JSON.stringify(capture)], {type:"application/json"}), filename + "-hotel-listings.json");
  } catch (error) {
    alert(error.message);
  }
}

function captureBookmarkAddress() {
  const helpers = [nameKey, directoryAddress, directoryIdentity, propertyLink, photoLink, readDirectory, node, downloadFile, captureDirectory];
  const source = "(()=>{const HOSTS=new Set(" + JSON.stringify([...HOSTS]) + ");\n"
    + helpers.map(helper => helper.toString()).join("\n") + "\nvoid captureDirectory();})()";
  return "javascript:" + encodeURIComponent(source);
}

function parseCapture(text, expected) {
  let data;
  try { data = JSON.parse(text); } catch { throw Error("This capture file could not be read."); }
  return validateCapture(data, expected);
}

function validateCapture(data, expected) {
  if (data?.type !== "hotel-health-checker-directory" || data.version !== 1 || !Array.isArray(data.listings)) {
    throw Error("Choose a file from the Capture hotel listings bookmark.");
  }
  const source = directoryAddress(data.source);
  if (directoryIdentity(source) !== directoryIdentity(expected)) {
    throw Error("This file is from a different destination. Select that destination before importing it.");
  }
  const unique = new Map();
  for (const listing of data.listings) {
    const name = listing?.name;
    if (typeof name !== "string" || name.length > 160 || !nameKey(name)) continue;
    unique.set(nameKey(name), {name:name.trim(), link:propertyLink(listing.link, source.href), photo:photoLink(listing.photo, source.href)});
  }
  return {listings:[...unique.values()], complete:data.complete === true && unique.size === data.listings.length};
}

function openCaptureDialog(url, message) {
  $("directory-url").value = url;
  $("directory-link").href = url;
  $("directory-input").value = "";
  $("directory-status").textContent = message;
  const modal = $("web-dialog");
  if (!modal.open) modal.showModal();
}

async function saveDirectory(destination, result) {
  if (!result.listings.length) throw Error("No hotel listings could be read. Load the hotel results on the destination page and try again.");
  state.evidence[nameKey(destination)] = result;
  await remember("evidence", state.evidence);
  render();
  return result.listings.length + " hotel listings imported." + (result.complete ? "" : " Unmatched hotels remain unconfirmed.");
}

async function loadDirectory() {
  const destination = state.destination;
  if (!destination || destination === UNASSIGNED || state.demo || loadingDestination !== null) return;
  const url = directoryUrl(destination);
  const status = $("website-load-status");
  loadingDestination = destination;
  $("load-directory").disabled = true;
  if (!backgroundScan) window.open(url, "_blank", "noopener,noreferrer");
  status.textContent = backgroundScan ? "Reading " + destination + " in the background…"
    : "Opening " + destination + " on Virgin Atlantic Holidays…";
  try {
    const expected = directoryAddress(url);
    let result;
    if (backgroundScan) {
      const response = await fetch("/api/directory", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({url}),
        signal:AbortSignal.timeout(90000),
      });
      const payload = await response.json();
      if (!response.ok) throw Error(payload.error || "The directory could not be read.");
      result = validateCapture(payload, expected);
    } else {
      const response = await fetch(url, {credentials:"omit", signal:AbortSignal.timeout(8000)});
      if (!response.ok) throw Error("Could not read the directory.");
      const source = directoryAddress(response.url);
      if (directoryIdentity(source) !== directoryIdentity(expected)) throw Error("The website opened another destination.");
      const html = await response.text();
      if (html.length > 15 * 1024 * 1024) throw Error("The directory page is too large to read directly.");
      result = parseDirectory(html, source.href);
    }
    const message = await saveDirectory(destination, result);
    if (state.destination === destination && !state.demo) {
      status.textContent = message;
      if (!backgroundScan && !result.complete) openCaptureDialog(url, "The first import may be partial. Capture the loaded page for a fuller list.");
    }
  } catch (error) {
    if (state.destination !== destination || state.demo) return;
    if (backgroundScan) {
      const detail = ["TimeoutError", "TypeError"].includes(error.name)
        ? "Check that the launcher window is still open and try again." : error.message;
      status.textContent = "Background scan could not finish. " + detail;
    } else {
      status.textContent = "Use a capture file to import the listings from the page that opened.";
      openCaptureDialog(url, "The browser could not read the listings directly. Use the capture bookmark or import a saved page.");
    }
  } finally {
    loadingDestination = null;
    $("load-directory").disabled = !state.destination || state.destination === UNASSIGNED || state.demo;
  }
}

function csvCell(value) {
  let text = String(value ?? "");
  if (/^\s*[=+\-@]|^[\t\n\r]/.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}

function download() {
  const headings = ["H code","Hotel","Destination","Last sold","Days since sold","Sales","Salus","Website status","Website name","Similarity %","Hotel page"];
  const rows = filtered.map(row => [row.code, row.hotel, row.destination, row.lastSold, row.days, row.recency, row.salusStatus,
    row.website.status, row.website.listing?.name, row.website.score, row.website.listing?.link]);
  const csv = [headings, ...rows].map(row => row.map(csvCell).join(",")).join("\r\n");
  downloadFile(new Blob(["\ufeff", csv], {type:"text/csv;charset=utf-8"}), "hotel-health-results.csv");
}

function downloadFile(blob, filename) {
  const url = URL.createObjectURL(blob);
  const downloadLink = node("a");
  downloadLink.href = url;
  downloadLink.download = filename;
  downloadLink.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function encodeImage(blob) {
  if (!blob) return Promise.resolve(null);
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

function decodeImage(value) {
  if (value == null) return null;
  const match = /^data:(image\/(?:jpeg|png|webp));base64,([\w+/=]+)$/.exec(value);
  if (!match) throw Error("An embedded image could not be read.");
  const bytes = Uint8Array.from(atob(match[2]), character => character.charCodeAt(0));
  return new Blob([bytes], {type: match[1]});
}

async function saveHtml() {
  if (state.demo || !state.saved.sales) return;
  const control = $("save-html");
  control.disabled = true;
  const snapshot = {
    version: 1, sales: state.saved.sales, salus: state.saved.salus ?? null,
    evidence: {...state.evidence}, confirmations: {...state.confirmations},
    threshold: $("threshold").value,
  };
  try {
    [snapshot.hero, snapshot.logo] = await Promise.all([encodeImage(state.saved.hero), encodeImage(state.saved.logo)]);
    snapshotSlot.textContent = JSON.stringify(snapshot).replaceAll("<", "\\u003c");
    downloadFile(new Blob(["<!doctype html>\n", htmlTemplate.outerHTML], {type:"text/html;charset=utf-8"}), "hotel-health-checker-with-data.html");
  } catch {
    storageNote("The HTML copy could not be saved. Your current data is still available here.");
  } finally {
    snapshotSlot.textContent = "null";
    control.disabled = false;
  }
}

function snapshotData(snapshot) {
  if (snapshot?.version !== 1 || !Array.isArray(snapshot.sales?.rows)
    || (snapshot.salus != null && !Array.isArray(snapshot.salus.rows))) {
    throw Error("This saved data could not be opened.");
  }
  const workbook = (slot, value) => value && {
    name: String(value.name ?? ""),
    rows: value.rows.map(row => Object.fromEntries(Object.keys(sourceFields[slot]).map(field => [field, String(row?.[field] ?? "")]))),
    onSale: Array.isArray(value.onSale) ? value.onSale.filter(item => typeof item === "string") : undefined,
    offSale: Array.isArray(value.offSale) ? value.offSale.filter(item => typeof item === "string") : undefined,
  };
  const evidence = Object.fromEntries(Object.entries(snapshot.evidence ?? {}).filter(([, check]) => Array.isArray(check?.listings))
    .map(([destination, check]) => [nameKey(destination), {
      complete: check.complete === true,
      listings: check.listings.filter(item => typeof item?.name === "string" && nameKey(item.name)).map(item => ({
        name: item.name, link: propertyLink(item.link, OFFICIAL), photo: photoLink(item.photo, OFFICIAL),
      })),
    }]));
  return {
    sales: workbook("sales", snapshot.sales), salus: workbook("salus", snapshot.salus) ?? null,
    hero: decodeImage(snapshot.hero), logo: decodeImage(snapshot.logo),
    evidence,
    confirmations: Object.fromEntries(Object.entries(snapshot.confirmations ?? {}).filter(([, name]) => typeof name === "string")),
    threshold: Math.max(1, Math.min(3650, Number(snapshot.threshold) || 90)),
  };
}

function applySnapshot({sales, salus, hero, logo, evidence, confirmations, threshold}) {
  state.saved = {sales, salus, hero, logo};
  state.evidence = evidence;
  state.confirmations = confirmations;
  $("threshold").value = threshold;
}

function loadSnapshot(snapshot) {
  applySnapshot(snapshotData(snapshot));
  snapshotMode = true;
  $("source-storage-help").textContent = "Upload a replacement and choose Save HTML with data to keep the changes in a new copy.";
  storageNote("This HTML copy contains your saved data. Save a new copy after changing files or confirmations.");
}

let imageUrls = [];
function renderBranding() {
  imageUrls.forEach(URL.revokeObjectURL);
  imageUrls = [];
  const hero = $("hero-photo");
  const logo = $("brand-name");
  hero.hidden = !state.saved.hero;
  if (state.saved.hero) {
    hero.src = URL.createObjectURL(state.saved.hero);
    imageUrls.push(hero.src);
  }
  if (state.saved.logo) {
    const image = node("img");
    image.alt = "Virgin Atlantic Holidays";
    image.src = URL.createObjectURL(state.saved.logo);
    imageUrls.push(image.src);
    logo.replaceChildren(image);
  } else {
    logo.replaceChildren(...htmlTemplate.querySelector("#brand-name").cloneNode(true).childNodes);
  }
}

for (const control of document.querySelectorAll("[data-close]")) control.addEventListener("click", () => control.closest("dialog").close());
$("refresh").addEventListener("click", () => {renderSources(); $("data-dialog").showModal();});
$("sample").addEventListener("click", () => {
  state.demo = true;
  selectDestination(ALL);
  $("data-dialog").close();
});
$("use-saved").addEventListener("click", () => {
  state.demo = false;
  selectDestination(ALL);
  $("data-dialog").close();
});
$("restore-copy").hidden = !backgroundScan;
$("restore-data").addEventListener("click", async () => {
  const control = $("restore-data");
  const status = $("restore-status");
  control.disabled = true;
  try {
    const file = $("restore-file").files[0];
    if (!file) throw Error("Choose an HTML copy saved with Save HTML with data.");
    const template = document.createElement("template");
    template.innerHTML = await file.text();
    const embedded = template.content.querySelector('script#embedded-data[type="application/json"]');
    const data = snapshotData(JSON.parse(embedded?.textContent ?? "null"));
    if (loadingDestination !== null) throw Error("Wait for the background scan to finish before restoring a copy.");
    if (!storage) throw Error("This browser could not open saved storage for the dashboard.");
    await requestStorage("readwrite", store => {
      let request;
      for (const [key, value] of Object.entries(data)) request = store.put(value, key);
      return request;
    });
    applySnapshot(data);
    state.demo = false;
    renderBranding();
    selectDestination(ALL);
    renderSources();
    $("restore-file").value = "";
    status.textContent = "Data restored and saved in this browser.";
  } catch (error) {
    status.textContent = error instanceof SyntaxError ? "This saved data could not be read." : error.message;
  } finally {
    control.disabled = false;
  }
});
$("import-capture").addEventListener("click", () => {
  if (state.demo || !state.destination || state.destination === UNASSIGNED) return;
  $("data-dialog").close();
  openCaptureDialog(directoryUrl(state.destination), "Choose the JSON file saved by Capture VAH listings, or import a saved web page.");
});
$("branding").addEventListener("click", () => $("brand-dialog").showModal());
$("reset-map").addEventListener("click", () => {state.focus = ALL; render();});
$("threshold").addEventListener("change", () => {
  if (storage && !state.demo) void remember("threshold", $("threshold").value);
  render();
});
for (const id of ["sales-filter", "salus-filter", "layout"]) $(id).addEventListener("change", () => {
  state.limit = $("layout").value === "table" ? 100 : 12;
  renderReview();
});
$("more-results").addEventListener("click", () => {state.limit += $("layout").value === "table" ? 100 : 12; renderReview();});
$("export").addEventListener("click", download);
$("save-html").addEventListener("click", saveHtml);
$("load-directory").addEventListener("click", loadDirectory);
$("capture-bookmark").href = captureBookmarkAddress();
$("capture-bookmark").addEventListener("click", event => {
  event.preventDefault();
  $("capture-setup-status").textContent = "Drag this link to your Favorites bar, then select the bookmark on the destination page.";
});
$("copy-capture").addEventListener("click", async () => {
  const address = $("capture-bookmark").getAttribute("href");
  try {
    await navigator.clipboard.writeText(address);
    $("capture-setup-status").textContent = "Copied. Paste the address into a new browser bookmark called Capture hotel listings.";
  } catch {
    $("capture-address-label").hidden = false;
    $("capture-address").value = address;
    $("capture-address").select();
    $("capture-setup-status").textContent = "Press Ctrl+C and paste the selected address into a new browser bookmark.";
  }
});
$("directory-url").addEventListener("change", () => {
  try {
    $("directory-link").href = directoryAddress($("directory-url").value).href;
  } catch { /* Keep the previous official link. */ }
});
$("save-directory").addEventListener("click", async () => {
  const status = $("directory-status");
  try {
    const file = $("directory-input").files[0];
    if (!file || file.size > 15 * 1024 * 1024) throw Error("Choose a capture file or saved HTML page under 15 MB.");
    const destination = state.destination;
    const url = directoryAddress($("directory-url").value);
    const text = await file.text();
    const result = /\.json$/i.test(file.name) ? parseCapture(text, url) : parseDirectory(text, url.href);
    status.textContent = await saveDirectory(destination, result);
    $("website-load-status").textContent = status.textContent;
  } catch (error) {
    status.textContent = error.message;
  }
});
$("save-brand").addEventListener("click", async () => {
  const inputs = [["hero", $("hero-input").files[0]], ["logo", $("logo-input").files[0]]].filter(([, file]) => !!file);
  const status = $("brand-status");
  if (!inputs.length) {
    status.textContent = "Choose a hero image or logo to save.";
    return;
  }
  for (const [, file] of inputs) {
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 5 * 1024 * 1024) {
      status.textContent = "Choose JPG, PNG or WebP images under 5 MB.";
      return;
    }
    try {
      const image = await createImageBitmap(file);
      image.close();
    } catch {
      status.textContent = "The selected image could not be opened.";
      return;
    }
  }
  const saved = await Promise.all(inputs.map(async ([slot, file]) => {
    state.saved[slot] = file;
    return remember(slot, file);
  }));
  renderBranding();
  status.textContent = snapshotMode ? "Branding applied. Save a new HTML copy to keep it."
    : saved.every(Boolean) ? "Branding saved in this browser." : "Branding applied for this session.";
});
new ResizeObserver(() => drawMap(currentDestinations)).observe($("map-drawing"));

async function start() {
  try {
    const snapshot = JSON.parse($("embedded-data").textContent);
    if (snapshot !== null) {
      loadSnapshot(snapshot);
    } else {
      storage = await database();
      const keys = ["sales", "salus", "hero", "logo", "evidence", "confirmations", "threshold"];
      const values = await Promise.all(keys.map(key => requestStorage("readonly", store => store.get(key))));
      keys.forEach((key, index) => {
        if (values[index] == null) return;
        if (key === "threshold") $("threshold").value = values[index];
        else if (key === "evidence" || key === "confirmations") state[key] = values[index];
        else state.saved[key] = values[index];
      });
    }
  } catch {
    storage = null;
    $("source-storage-help").textContent = "Use Save HTML with data to keep uploaded files when you close the page.";
    storageNote($("embedded-data").textContent === "null"
      ? "This browser does not allow permanent storage for the page. Use Save HTML with data to keep your changes."
      : "The saved data in this HTML copy could not be read. Use Refresh data to load a replacement.");
  }
  $("layout").value = "table";
  state.limit = 100;
  renderBranding();
  render();
}

start();
