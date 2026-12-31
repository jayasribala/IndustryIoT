"use strict";
const $ = (selector) => document.querySelector(selector);

// Build elements with text nodes only, so typed values are never read as HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== ""));
  return node;
}

async function post(path, data) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body;
}

function notice(text, bad = false) {
  const box = $("#notice");
  box.textContent = text;
  box.className = bad ? "bad" : "";
  box.hidden = false;
}

async function act(path, data, message) {
  try {
    const result = await post(path, data);
    notice(message(result));
    await refresh();
    return result;
  } catch (error) {
    notice(error.message, true);
    return null;
  }
}

const button = (text, onclick) => el("button", { type: "button", onclick }, text);

// Rebuild a panel only when its contents change, so buttons do not move under the mouse.
function show(selector, key, build) {
  const node = $(selector);
  const next = JSON.stringify(key);
  if (node.dataset.key === next) return;
  node.dataset.key = next;
  node.replaceChildren(...build());
}

function table(headings, rows) {
  if (!rows.length) return el("p", { class: "hint" }, "Nothing here.");
  return el("table", {},
    el("tr", {}, ...headings.map((h) => el("th", {}, h))),
    ...rows.map((cells) => el("tr", {}, ...cells.map((c) => el("td", {}, c ?? "-")))));
}

function sparkline(values, low, high) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 120 40");
  const min = Math.min(low, ...values), span = Math.max(high, ...values) - min || 1;
  const y = (v) => 38 - ((v - min) / span) * 36;
  const shape = (name, attrs) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    svg.append(node);
  };
  shape("rect", { x: 0, y: y(high), width: 120, height: y(low) - y(high), class: "band" });
  shape("polyline", { points: values.map((v, i) => `${(i * 120) / 59},${y(v)}`).join(" ") });
  return svg;
}

const roomTitle = (r) => r.kind === "garbage" ? "Garbage room"
  : `${r.room_id} · ${r.kind === "good" ? "Good" : "Moderate"} · ${r.products}`;

function roomCard(room, failed) {
  const now = room.now;
  return el("div", { class: room.alert ? "card alarm" : "card" },
    el("h2", {}, roomTitle(room)),
    el("p", { class: "big" }, now ? `${now.temp_c.toFixed(1)} °C` : "no data"),
    el("p", {}, now ? `${now.rh.toFixed(0)}% humidity · door ${now.door_open ? "open" : "closed"}` : ""),
    el("p", { class: "hint" }, `Set ${room.setpoint_c} °C · safe ${room.temp_min_c} to ${room.temp_max_c} °C`),
    sparkline(room.history, room.temp_min_c, room.temp_max_c),
    el("p", {}, `${room.stock_kg} kg · ${room.energy_24h} kWh in 24 h · ` +
      (room.kwh_per_tonne === null ? "empty" : `${room.kwh_per_tonne} kWh per tonne`)),
    button(failed ? "Repair cooling" : "Fail cooling", () =>
      act("/api/fault", { room_id: room.room_id, on: !failed },
        () => `${room.room_id}: cooling ${failed ? "repaired" : "failed (simulated)"}`)));
}

function options(select, values) {
  if (select.options.length === values.length) return;
  select.replaceChildren(...values.map((v) => el("option", {}, v)));
}

function render(state) {
  const { rooms, batches, alerts, notices, faults } = state;
  productNames = state.products.map((p) => p.name);
  document.querySelectorAll(".products").forEach((s) => options(s, productNames));

  const messages = [...notices, ...alerts.map((a) => a.message)];
  show("#alerts", messages, () => messages.map((m) => el("p", { class: "alert" }, `⚠ ${m}`)));
  $("#rooms").replaceChildren(...rooms.filter((r) => r.kind !== "garbage")
    .map((r) => roomCard(r, faults.includes(r.room_id))));

  const waiting = batches.filter((b) => !b.room_id && !b.dispatched_at)
    .sort((a, b) => a.batch_id.localeCompare(b.batch_id));
  latest = state;
  const temps = rooms.map((r) => r.setpoint_c);
  show("#waiting", [waiting.map((b) => [b.batch_id, b.grade, b.days_left]), temps], () => [table(
    ["Batch", "Product", "Grade", "kg", "Days left", "Room", ""],
    waiting.map(waitingRow))]);
  if ($("#district").options.length < 2) {
    $("#district").replaceChildren(el("option", { value: "" }, "Choose a district"),
      ...state.districts.map((d) => el("option", {}, d)));
  }

  const inStock = batches.filter((b) => b.room_id && b.room_id !== "GARBAGE" && !b.dispatched_at)
    .sort((a, b) => (a.grade !== "moderate") - (b.grade !== "moderate")
      || a.expires_on.localeCompare(b.expires_on) || a.batch_id.localeCompare(b.batch_id));
  const garbage = batches.filter((b) => b.room_id === "GARBAGE" && !b.disposed_at);
  const roomKey = [inStock.map((b) => [b.batch_id, b.quantity_kg, b.days_left, b.room_id]), temps, rooms.map((r) => r.alert)];
  for (const kind of ["good", "moderate"]) {
    show(`#${kind}-rooms`, roomKey, () => rooms.filter((r) => r.kind === kind).map((r) => {
      const held = inStock.filter((b) => b.room_id === r.room_id);
      const total = Math.round(held.reduce((sum, b) => sum + b.quantity_kg, 0) * 100) / 100;
      return el("div", { class: r.alert ? "card alarm" : "card" },
        el("h2", {}, `Room ${r.room_id} · ${r.products}`),
        el("p", { class: "hint" }, `${r.temp_min_c} to ${r.temp_max_c} °C · ${held.length} pack(s) · ${total} kg`),
        table(["Batch", "Product", "kg", "Expiry", "Days left"],
          held.map((b) => [b.batch_id, b.product, b.quantity_kg, b.expires_on, b.days_left])));
    }));
  }
  show("#garbage-room", garbage.map((b) => b.batch_id), () => [
    table(["Batch", "Product", "kg", "Why"], garbage.map((b) => [b.batch_id, b.product, b.quantity_kg, b.discard_reason])),
    garbage.length ? button("Mark as taken away", () =>
      act("/api/garbage", {}, (x) => `${x.count} item(s) removed from the garbage room`)) : ""]);
  stockList = inStock;
  showPick();
  fillRoomForms();

  const days = {};
  for (const b of batches) {
    const key = `${b.received_at.slice(0, 10)} ${b.product}`;
    days[key] ??= { good: 0, moderate: 0, bad: 0, goodExpiry: null, moderateExpiry: null };
    days[key][b.received_grade] += b.quantity_kg;
    if (b.received_grade !== "bad") days[key][`${b.received_grade}Expiry`] = b.expires_on;
  }
  const kg = (n) => Math.round(n * 10) / 10;
  show("#received", days, () => [table(
    ["Date", "Product", "Good kg", "Good expiry", "Moderate kg", "Moderate expiry", "Bad kg", "Total kg"],
    Object.entries(days).sort().reverse().map(([key, d]) => [...key.split(" "), kg(d.good), d.goodExpiry,
      kg(d.moderate), d.moderateExpiry, kg(d.bad), kg(d.good + d.moderate + d.bad)]))]);

  show("#batches", batches, () => [table(
    ["Batch", "Product", "kg", "Grade", "Expiry", "Room", "Destination", "ETA (UTC)"],
    batches.map((b) => [b.batch_id, b.product, b.quantity_kg, b.grade, b.expires_on,
      b.room_id, b.destination, b.eta && b.eta.slice(0, 16).replace("T", " ")]))]);
}

async function refresh() {
  try {
    const state = await (await fetch("/api/state")).json();
    // The screens are read from disk each time, but the server only changes on restart.
    if (!state.notices) {
      notice("The app was updated. Press Ctrl+C where it is running and start it again.", true);
      $("#live").textContent = "restart needed";
      return;
    }
    render(state);
    $("#live").textContent = "● live";
  } catch {
    $("#live").textContent = "offline";
  }
}

// Module 1: receive, grade and pack.
const form1 = () => $("#receive-form");

// A picture on a canvas, at most `size` pixels on its longer side.
async function toCanvas(blob, size) {
  const image = await createImageBitmap(blob);
  const scale = Math.min(1, size / Math.max(image.width, image.height));
  const canvas = el("canvas", { width: Math.round(image.width * scale), height: Math.round(image.height * scale) });
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas;
}

// The camera runs only while a screen that uses it is open.
let stream = null;
const activeVideo = () => $("main section:not([hidden]) video");

async function startCamera() {
  const video = activeVideo();
  const status = video.parentElement.querySelector(".camera-status");
  status.textContent = "Starting the camera…";
  try {
    const opened = stream || await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, facingMode: "environment" } });
    if (video !== activeVideo() || (stream && stream !== opened)) return opened.getTracks().forEach((t) => t.stop());
    stream = opened;
    video.srcObject = stream;
    status.textContent = "Camera is on.";
  } catch (error) {
    status.textContent = `No camera available (${error.name}). Connect one and allow access, or choose an image.`;
  }
}

function stopCamera() {
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
}

function capture() {
  const video = activeVideo();
  if (!stream || !video?.videoWidth) return null;
  const canvas = el("canvas", { width: video.videoWidth, height: video.videoHeight });
  canvas.getContext("2d").drawImage(video, 0, 0);
  return canvas;
}

let review = null; // shares waiting for a person to confirm

function fillSplit(share) {
  const form = form1();
  const total = Number(form.total.value);
  const sum = share.good + share.moderate + share.bad;
  if (total > 0) {
    form.moderate.value = ((total * share.moderate) / sum).toFixed(1);
    form.bad.value = ((total * share.bad) / sum).toFixed(1);
    form.good.value = Math.max(0, total - form.moderate.value - form.bad.value).toFixed(1);
  }
  const grades = ["good", "moderate", "bad"];
  $("#split").replaceChildren(
    el("div", { class: "bar" }, ...grades.map((g) => el("span", { class: g, style: `flex:${share[g] / sum}` }))),
    el("p", {}, grades.map((g) => `${g} ${Math.round((100 * share[g]) / sum)}%`).join(" · ")));
}

function say(text, bad = false) {
  $("#vision").textContent = text;
  $("#vision").className = bad ? "bad" : "";
}

function clearReview() {
  review = null;
  const form = form1();
  form.good.value = form.moderate.value = form.bad.value = 0;
  $("#split").replaceChildren();
  $("#compare").hidden = true;
  $("#retake").hidden = true;
  $("#receive-button").textContent = buttonText();
  say("");
}

function askToConfirm(message, share) {
  review = share;
  $("#retake").hidden = false;
  $("#receive-button").textContent = "Confirm and record";
  say(message, true);
}

// Take a picture and grade it. Returns true only when it is safe to record without asking.
async function captureAndGrade(product) {
  const fromFile = source() === "image";
  let shot = null;
  try {
    shot = fromFile ? await toCanvas(form1().image.files[0], 1280) : capture();
  } catch {
    shot = null;
  }
  if (!shot) {
    say(`${fromFile ? "Choose a picture file first" : "The camera is not ready"}, or type the three quantities and press the button again.`, true);
    review = {};
    $("#receive-button").textContent = "Confirm and record";
    $("#retake").hidden = false;
    return false;
  }
  const small = await toCanvas(shot, 1024);
  const image = small.toDataURL("image/jpeg", 0.85);
  $("#checked").replaceChildren(el("figure", {}, el("img", { src: image, alt: "captured" }), el("figcaption", {}, fromFile ? "Chosen image" : "Captured")));
  $("#compare").hidden = false;
  say("Grading the picture…");
  let why;
  try {
    const result = await post("/api/analyze", { images: [image] });
    const share = { good: result.good_percent, moderate: result.moderate_percent, bad: result.bad_percent };
    fillSplit(share);
    if (result.product === product && result.confidence === "high") {
      say(`Claude: ${product}, high confidence. ${result.notes}`);
      return true;
    }
    askToConfirm(`Claude saw ${result.product} (${result.confidence} confidence). ${result.notes} Check the product and figures, then confirm.`, share);
    return false;
  } catch (error) {
    why = error.message;
  }
  askToConfirm(`Claude vision not used: ${why}. Look at the picture, type the three quantities and confirm.`, {});
  return false;
}

form1().total.oninput = () => review?.good !== undefined && fillSplit(review);
form1().product.onchange = () => {
  clearReview();
  pollMachine();
};
$("#retake").onclick = clearReview;

// Three sources: the camera, a chosen image, or a sorting machine.
const source = () => form1().elements.source.value;
const buttonText = () => ({ camera: "Capture and grade", image: "Grade this image", machine: "Record machine result" })[source()];
let machine = null; // newest unrecorded result for the chosen product
let shownResult = null;

// Put the machine's weights in the boxes. Only a new result changes them.
function showMachineWeights() {
  const form = form1();
  if ((machine?.id ?? null) === shownResult) return;
  shownResult = machine?.id ?? null;
  for (const g of ["good", "moderate", "bad"]) form[g].value = machine ? machine[g] : 0;
  if (machine) form.total.value = Math.round((machine.good + machine.moderate + machine.bad) * 100) / 100;
}

async function pollMachine() {
  if ($("#receive").hidden || source() !== "machine") return;
  const product = form1().product.value;
  const response = await fetch(`/api/sorter?product=${encodeURIComponent(product)}`);
  machine = (await response.json()).result;
  $("#machine-status").textContent = machine
    ? `Machine result for ${product}: ${machine.good} kg good, ${machine.moderate} kg moderate, ${machine.bad} kg bad.`
    : `Waiting for the sorting machine to send ${product}.`;
  showMachineWeights();
}
setInterval(pollMachine, 2000);

function useSource() {
  clearReview();
  shownResult = null;
  const chosen = source();
  for (const g of ["good", "moderate", "bad"]) form1()[g].readOnly = chosen === "machine";
  document.querySelectorAll("[data-source]").forEach((d) => (d.hidden = d.dataset.source !== chosen));
  form1().total.required = chosen !== "machine"; // the machine does its own weighing
  if (chosen === "camera") startCamera();
  else stopCamera();
  pollMachine();
}
$("#source").onchange = useSource;
form1().image.onchange = clearReview;

$("#simulate").onclick = async () => {
  const total = Number(form1().total.value) || 500;
  const bad = Math.round(total * (0.05 + Math.random() * 0.1));
  const moderate = Math.round(total * (0.1 + Math.random() * 0.15));
  await act("/api/sorter", { product: form1().product.value, good: total - moderate - bad, moderate, bad },
    () => "Simulated sorting run sent");
  pollMachine();
};
const now = new Date();
const today = new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
form1().received_on.value = form1().received_on.max = today;

function onSubmit(selector, handler) {
  const form = $(selector);
  form.onsubmit = (event) => {
    event.preventDefault();
    handler(form, Object.fromEntries(new FormData(form)));
  };
}

onSubmit("#receive-form", async (form) => {
  const product = form.product.value, date = form.received_on.value, total = Number(form.total.value);
  const controls = [form.product, form.received_on, form.total, $("#source"), $("#receive-button"), $("#retake")];
  controls.forEach((c) => (c.disabled = true));
  try {
    if (source() === "machine") {
      await pollMachine();
      if (!machine) return notice(`No data from the sorting machine for ${product} yet.`, true);
      const found = machine;
      const sent = await act("/api/receive", { product, received_on: date, sorter_id: found.id },
        () => `Recorded from the machine: ${found.good} good, ${found.moderate} moderate, ${found.bad} bad`);
      if (sent) recorded(sent, product, date);
      return pollMachine();
    }
    if (!review && !(await captureAndGrade(product))) return;
    const kg = { good: Number(form.good.value), moderate: Number(form.moderate.value), bad: Number(form.bad.value) };
    if (Math.abs(kg.good + kg.moderate + kg.bad - total) > 0.15)
      return notice("Good, moderate and bad must add up to the total quantity.", true);
    const result = await act("/api/receive", { product, received_on: date, kg },
      () => `Received ${total} kg ${product}: ${kg.good} good, ${kg.moderate} moderate, ${kg.bad} bad`);
    if (result) recorded(result, product, date);
  } finally {
    controls.forEach((c) => (c.disabled = false));
  }
});

function recorded(result, product, date) {
  review = null;
  form1().total.value = form1().image.value = "";
  form1().good.value = form1().moderate.value = form1().bad.value = 0;
  $("#retake").hidden = true;
  $("#receive-button").textContent = buttonText();
  const label = $("#label");
  label.hidden = false;
  label.replaceChildren(el("h2", {}, `Labels: ${product}, received ${date}`),
    el("div", { class: "thumbs" }, ...result.batches.map((b) => {
      const binned = b.room_id === "GARBAGE";
      return el("figure", {},
        binned ? el("p", { class: "bad" }, b.grade === "bad" ? "Bad: to garbage room" : "Expired: to garbage room")
          : el("img", { src: `/api/qr?batch=${encodeURIComponent(b.batch_id)}`, alt: `QR code ${b.batch_id}` }),
        el("figcaption", {}, `${b.batch_id} · ${b.grade} · ${b.kg} kg`),
        binned ? null : el("figcaption", {}, el("strong", {}, `Waiting for a room · use within ${b.days_left} days`)),
        binned ? null : el("figcaption", {}, `Expiry ${b.expires_on}`));
    })),
    button("Print labels", () => window.print()));
}

// Module 2: rooms are chosen and their temperatures set by hand.
let latest = null; // the last state from the server

// The rooms this pack can go to: same quality, with a note on each temperature.
function roomChoices(batch) {
  const product = latest.products.find((p) => p.name === batch.product);
  const suggested = latest.allocation.find((a) => a.product === batch.product && a.grade === batch.grade)?.room_id;
  return latest.rooms.filter((r) => r.kind === batch.grade && r.room_id !== batch.room_id).map((r) => {
    const suits = r.setpoint_c >= product.temp_min_c && r.setpoint_c <= product.temp_max_c;
    const note = !suits ? "temperature does not suit" : r.room_id === suggested ? "suggested" : "temperature suits";
    return el("option", { value: r.room_id }, `${r.room_id} · ${r.setpoint_c} °C · ${note}`);
  });
}

const firstOption = (text) => el("option", { value: "" }, text);

// Replace a list's options only when they change, and keep what was picked.
function setChoices(selector, choices) {
  const node = $(selector), picked = node.value;
  show(selector, choices.map((o) => [o.value, o.textContent]), () => choices);
  if (choices.some((o) => o.value === picked)) node.value = picked;
}

function fillRoomForms() {
  setChoices("#move-batch", [firstOption("Choose a pack"), ...stockList.map((b) =>
    el("option", { value: b.batch_id }, `${b.product} · ${b.quantity_kg} kg · ${b.room_id} · ${b.batch_id}`))]);
  const batch = stockList.find((b) => b.batch_id === $("#move-batch").value);
  setChoices("#move-room", [firstOption("Choose a room"), ...(batch ? roomChoices(batch) : [])]);
  const rooms = latest.rooms.filter((r) => r.kind !== "garbage");
  setChoices("#temp-room", [firstOption("Choose a room"),
    ...rooms.map((r) => el("option", { value: r.room_id }, `${r.room_id} · ${r.products}`))]);
  const room = rooms.find((r) => r.room_id === $("#temp-room").value);
  $("#temp-now").textContent = room
    ? `Now set to ${room.setpoint_c} °C${room.now ? `, reading ${room.now.temp_c.toFixed(1)} °C` : ""}.` : "";
}
$("#move-batch").onchange = $("#temp-room").onchange = fillRoomForms;

function waitingRow(batch) {
  const select = el("select", { "aria-label": `Room for ${batch.batch_id}` },
    firstOption("Choose a room"), ...roomChoices(batch));
  return [batch.batch_id, batch.product, batch.grade, batch.quantity_kg, batch.days_left, select,
    button("Allot", () => select.value
      ? act("/api/allot", { batch_id: batch.batch_id, room_id: select.value },
        (r) => `${batch.batch_id} is in room ${r.room_id}`)
      : notice("Choose a room first.", true))];
}

onSubmit("#move-form", async (form, data) => {
  if (await act("/api/allot", data, (r) => `${data.batch_id} moved to room ${r.room_id}`)) form.reset();
});

onSubmit("#temp-form", async (form, data) => {
  if (await act("/api/temperature", data, (r) => `${data.room_id} is now set to ${r.temp_c} °C`))
    form.temp_c.value = "";
});

// Module 3: an order can hold several vegetables.
let stockList = [];
let productNames = [];
const lineRows = () => [...document.querySelectorAll("#lines .line")];

function addLine() {
  const select = el("select", { class: "products", "aria-label": "Vegetable" });
  options(select, productNames);
  const row = el("div", { class: "line" }, select,
    el("input", { type: "number", min: "0.1", step: "0.1", required: "", placeholder: "kg", "aria-label": "Quantity in kg" }),
    button("Remove", () => {
      if (lineRows().length > 1) row.remove();
      showPick();
    }));
  $("#lines").append(row);
}
const orderLines = () => lineRows().map((row) =>
  ({ product: row.querySelector("select").value, kg: Number(row.querySelector("input").value) }));

// Show what the order would take before it is sent.
function showPick() {
  const wanted = {};
  for (const line of orderLines()) wanted[line.product] = (wanted[line.product] || 0) + line.kg;
  $("#pick").replaceChildren(...Object.entries(wanted).filter(([product]) => product).map(([product, kg]) => {
    const stock = stockList.filter((b) => b.product === product);
    const available = Math.round(stock.reduce((sum, b) => sum + b.quantity_kg, 0) * 100) / 100;
    let left = kg;
    const parts = [];
    for (const b of stock) {
      if (left <= 0) break;
      const take = Math.min(left, b.quantity_kg);
      parts.push(`${Math.round(take * 100) / 100} kg of ${b.batch_id} (${b.grade}, ${b.room_id}, expiry ${b.expires_on})`);
      left -= take;
    }
    return el("p", {}, `${product}: ${available} kg in date.` +
      (parts.length ? ` Will take ${parts.join("; ")}.` : "") + (left > 0.001 ? " Not enough stock." : ""));
  }));
}
$("#dispatch-form").oninput = showPick;
$("#add-line").onclick = () => {
  addLine();
  showPick();
};
addLine();

onSubmit("#dispatch-form", async (form, data) => {
  const result = await act("/api/dispatch", { ...data, lines: orderLines() }, (r) =>
    `Sent to ${data.district}: ${r.sent.map((s) => `${s.kg} kg ${s.product} (${s.batch_id})`).join(", ")}`);
  if (result) {
    lineRows().slice(1).forEach((row) => row.remove());
    lineRows()[0].querySelector("input").value = "";
    form.place.value = "";
  }
  showPick();
});

onSubmit("#chat-form", async (form, data) => {
  const messages = $("#messages");
  messages.append(el("p", { class: "you" }, data.question));
  form.reset();
  try {
    messages.append(el("p", {}, (await post("/api/chat", data)).answer));
  } catch (error) {
    messages.append(el("p", { class: "bad" }, error.message));
  }
  messages.scrollTop = messages.scrollHeight;
});

function openTab(name) {
  document.querySelectorAll("main section").forEach((s) => (s.hidden = s.id !== name));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  $("#notice").hidden = true;
  stopCamera();
  if (name === "receive" && source() === "camera") startCamera();
}
document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));

openTab("dashboard");
refresh();
setInterval(refresh, 2000);
