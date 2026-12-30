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

function roomCard(room, failed) {
  const now = room.now;
  return el("div", { class: room.alert ? "card alarm" : "card" },
    el("h2", {}, `${room.room_id} · ${room.product}`),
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
  const { rooms, batches, alerts, proposals, faults } = state;
  document.querySelectorAll(".products").forEach((s) => options(s, state.products.map((p) => p.name)));
  if (!$("#model-product").textContent) showModels();
  document.querySelectorAll(".room-ids").forEach((s) => options(s, rooms.map((r) => r.room_id)));

  show("#alerts", alerts, () => alerts.map((a) => el("p", { class: "alert" }, `⚠ ${a.message}`)));
  show("#proposals", proposals, () => proposals.map((p) => el("div", { class: "card" },
    el("p", {}, `Approval needed: set ${p.room_id} to ${p.setpoint_c} °C and ${p.setpoint_rh}% (${p.reason})`),
    button("Approve", () => act("/api/proposal", { id: p.id, approve: true }, () => `${p.room_id} setpoint changed`)),
    button("Reject", () => act("/api/proposal", { id: p.id, approve: false }, () => "Proposal rejected")))));
  $("#rooms").replaceChildren(...rooms.map((r) => roomCard(r, faults.includes(r.room_id))));

  batchList = batches;
  showSensors();
  const waiting = batches.filter((b) => b.grade !== "bad" && !b.package_status);
  show("#waiting", waiting, () => waiting.map((b) => el("option", { value: b.batch_id })));
  show("#waiting-list", waiting, () => [table(["Batch", "Product", "Shock g", "Tilt °", "Max °C", ""],
    waiting.map((b) => [b.batch_id, b.product, b.max_shock_g, b.max_tilt_deg, b.max_temp_c,
      button("Select", () => { form2().batch_id.value = b.batch_id; resetCheck(); showSensors(); })]))]);

  const damaged = batches.filter((b) => b.package_status === "damaged");
  show("#damaged-list", damaged, () => [table(["Batch", "Product", "Why", "Action"],
    damaged.map((b) => [b.batch_id, b.product, b.reason, b.action === "reject" ? "rejected" : el("span", {},
      button("Repack", () => act("/api/damaged", { batch_id: b.batch_id, action: "repack" }, () => `${b.batch_id} repacked, check it again`)),
      button("Reject", () => act("/api/damaged", { batch_id: b.batch_id, action: "reject" }, () => `${b.batch_id} rejected`)))]))]);

  const inStock = batches.filter((b) => b.room_id && !b.dispatched_at)
    .sort((a, b) => a.use_by.localeCompare(b.use_by) || a.batch_id.localeCompare(b.batch_id));
  const ready = (r) => r.setpoint_c >= r.temp_min_c && r.setpoint_c <= r.temp_max_c;
  show("#stock", [inStock.map((b) => [b.batch_id, b.quantity_kg, b.days_left]), rooms.map((r) => [r.product, r.setpoint_c, r.alert])], () =>
    rooms.map((r) => el("div", { class: r.alert ? "card alarm" : "card" },
      el("h2", {}, `${r.room_id} · ${r.product}`),
      el("p", { class: "hint" }, ready(r) ? `Set ${r.setpoint_c} °C` : "Waiting for setpoint approval"),
      table(["Batch", "Grade", "kg", "Days left"], inStock.filter((b) => b.room_id === r.room_id).map((b) =>
        [b.batch_id, b.grade, b.quantity_kg, b.days_left < 0 ? el("span", { class: "bad" }, "expired") : b.days_left])))));

  const toStore = batches.filter((b) => b.package_status === "good" && !b.room_id && !b.dispatched_at);
  show("#to-store", toStore, () => [table(["Batch", "Product", "kg", "Why"], toStore.map((b) =>
    [b.batch_id, b.product, b.quantity_kg,
      rooms.some((r) => r.product === b.product) ? "approve the room setpoint" : "give an empty room to this product"]))]);
  stockList = inStock;
  showPick();

  const days = {};
  for (const b of batches) {
    const key = `${b.received_at.slice(0, 10)} ${b.product}`;
    days[key] ??= { good: 0, moderate: 0, bad: 0 };
    days[key][b.grade] += b.quantity_kg;
  }
  const kg = (n) => Math.round(n * 10) / 10;
  show("#received", days, () => [table(["Date", "Product", "Good kg", "Moderate kg", "Bad kg", "Total kg"],
    Object.entries(days).sort().reverse().map(([key, d]) => [...key.split(" "), kg(d.good), kg(d.moderate), kg(d.bad), kg(d.good + d.moderate + d.bad)]))]);

  show("#batches", batches, () => [table(["Batch", "Product", "kg", "Grade", "Package", "Room", "Destination", "ETA (UTC)"],
    batches.map((b) => [b.batch_id, b.product, b.quantity_kg, b.grade, b.package_status, b.room_id,
      b.destination, b.eta && b.eta.slice(0, 16).replace("T", " ")]))]);
}

async function refresh() {
  try {
    const state = await (await fetch("/api/state")).json();
    // The screens are read from disk each time, but the server only changes on restart.
    if (state.batches.length && !("use_by" in state.batches[0])) {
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

// Module 1: compare delivery photos with the model images of good produce.
const form1 = () => $("#receive-form");
const modelUrl = (product, name) => `/api/model/image?product=${encodeURIComponent(product)}&name=${encodeURIComponent(name)}`;
let modelNames = [];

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

function hsv(r, g, b) {
  const max = Math.max(r, g, b), d = max - Math.min(r, g, b);
  let h = 0;
  if (d) h = max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, max ? d / max : 0, max / 255];
}

const isBackground = (s, v) => v > 0.72 && s < 0.18;

function eachPixel(canvas, visit) {
  const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  for (let i = 0; i < data.data.length; i += 4) {
    const [h, s, v] = hsv(data.data[i], data.data[i + 1], data.data[i + 2]);
    if (!isBackground(s, v)) visit(h, s, v, i, data.data);
  }
  return data;
}

// The colours of good produce: which hues occur, and how dull or dark each one gets.
async function learnGood(product) {
  const bins = Array.from({ length: 24 }, () => ({ s: [], v: [] }));
  let total = 0;
  for (const name of modelNames) {
    const canvas = await toCanvas(await (await fetch(modelUrl(product, name))).blob(), 200);
    eachPixel(canvas, (h, s, v) => {
      const bin = bins[Math.floor(h / 15) % 24];
      bin.s.push(s);
      bin.v.push(v);
      total++;
    });
  }
  if (!total) return null;
  const low = (list) => list.sort((a, b) => a - b)[Math.floor(list.length * 0.05)];
  // A hue needs a real presence in the model images to count as good.
  return bins.map((b) => b.v.length / total >= 0.004 ? { minS: low(b.s) * 0.7, minV: low(b.v) * 0.8 } : null);
}

function gradePixel(good, h, s, v) {
  const bin = good[Math.floor(h / 15) % 24];
  if (bin && s >= bin.minS && v >= bin.minV) return "good";
  if (v < 0.4 || (h >= 10 && h < 50 && v < 0.55)) return "bad";
  return "moderate";
}

const PAINT = { good: [46, 160, 67], moderate: [240, 150, 20], bad: [120, 10, 20] };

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

// Colour comparison with the model images, used when the vision API is not available.
async function colourCheck(shot, product) {
  const good = await learnGood(product);
  if (!good) return null;
  const canvas = await toCanvas(shot, 300);
  const share = { good: 0, moderate: 0, bad: 0 };
  const data = eachPixel(canvas, (h, s, v, i, pixels) => {
    const grade = gradePixel(good, h, s, v);
    share[grade]++;
    pixels.set(PAINT[grade], i);
  });
  canvas.getContext("2d").putImageData(data, 0, 0);
  $("#checked").append(el("figure", {}, canvas, el("figcaption", {}, "Judged")));
  return share.good + share.moderate + share.bad ? share : null;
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
  const share = await colourCheck(small, product);
  if (share) {
    fillSplit(share);
    askToConfirm(`Claude vision not used: ${why}. These figures are a colour estimate, so check them and confirm.`, share);
  } else {
    askToConfirm(`Claude vision not used: ${why}. There are no model images of ${product} either, so type the three quantities and confirm.`, {});
  }
  return false;
}

async function showModels() {
  const product = form1().product.value;
  if (!product) return;
  $("#model-product").textContent = product;
  modelNames = (await (await fetch(`/api/models?product=${encodeURIComponent(product)}`)).json()).names;
  $("#models").replaceChildren(...(modelNames.length ? modelNames.map((name) => el("figure", {},
    el("img", { src: modelUrl(product, name), alt: `good ${product}` }),
    button("Remove", async () => {
      if (await act("/api/model/remove", { product, name }, () => "Model image removed")) showModels();
    }))) : [el("p", { class: "hint" }, `No pictures of good ${product} yet.`)]));
}

$("#model-add").onchange = async (event) => {
  const product = form1().product.value;
  for (const file of event.target.files) {
    try {
      const image = (await toCanvas(file, 400)).toDataURL("image/jpeg", 0.85);
      if (!(await act("/api/model/add", { product, image }, () => "Model image added"))) break;
    } catch {
      notice(`${file.name} could not be read as a picture.`, true);
    }
  }
  event.target.value = "";
  await showModels();
};

form1().total.oninput = () => review?.good !== undefined && fillSplit(review);
form1().product.onchange = async () => {
  clearReview();
  await showModels();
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
  label.replaceChildren(el("h2", {}, "Labels"), el("div", { class: "thumbs" }, ...result.batches.map((b) =>
    el("figure", {},
      b.grade === "bad" ? el("p", { class: "bad" }, "Rejected, not packed")
        : el("img", { src: `/api/qr?batch=${encodeURIComponent(b.batch_id)}`, alt: `QR code ${b.batch_id}` }),
      el("figcaption", {}, `${b.batch_id} · ${date} · ${product} · ${b.grade} · ${b.kg} kg`)))),
    button("Print labels", () => window.print()));
}

// Module 2: the tracker sensors and a picture. Either one can mark a package damaged.
const form2 = () => $("#check-form");
const checkSource = () => form2().elements.check_source.value;
let batchList = [];
let toConfirm = null; // batch waiting for a person's answer

const waitingBatch = () => batchList.find((b) => b.batch_id === form2().batch_id.value.trim() && b.grade !== "bad" && !b.package_status);

function showSensors() {
  const b = waitingBatch();
  show("#sensors", b ? [b.batch_id, b.sensor_faults, b.max_shock_g] : null, () => !b ? [] : [
    el("p", {}, `Tracker: shock ${b.max_shock_g ?? "-"} g · tilt ${b.max_tilt_deg ?? "-"}° · highest ${b.max_temp_c ?? "-"} °C`),
    el("p", { class: b.sensor_faults.length ? "bad" : "good" },
      b.sensor_faults.length ? `Sensors say damaged: ${b.sensor_faults.join("; ")}` : "Sensors are within limits.")]);
}

function resetCheck() {
  toConfirm = null;
  form2().photo.value = "";
  $("#condition").hidden = $("#check-shot").hidden = true;
  $("#check-result").textContent = "";
  $("#check-button").textContent = "Check package";
}

function askCondition(batchId, message) {
  toConfirm = batchId;
  $("#condition").hidden = false;
  $("#check-result").textContent = message;
  $("#check-result").className = "bad";
  $("#check-button").textContent = "Confirm verdict";
}

async function giveVerdict(batchId, photo) {
  const result = await act("/api/check", { batch_id: batchId, photo }, (r) =>
    `${batchId}: ${r.verdict.toUpperCase()}${r.reason ? ` (${r.reason})` : ""}${r.room_id ? `, stored in ${r.room_id}` : ""}`);
  if (!result) return;
  resetCheck();
  form2().batch_id.value = form2().image.value = "";
  showSensors();
}

onSubmit("#check-form", async (form) => {
  const batch = waitingBatch();
  if (!batch) return notice("Choose a batch that is waiting for its check.", true);
  const id = batch.batch_id;
  if (batch.sensor_faults.length) return giveVerdict(id, form.photo.value || "not checked");
  if (toConfirm === id) {
    return form.photo.value ? giveVerdict(id, form.photo.value) : notice("Choose good or damaged.", true);
  }
  const submit = $("#check-button");
  submit.disabled = true;
  try {
    let shot = null;
    try {
      shot = checkSource() === "image" ? await toCanvas(form.image.files[0], 1280) : capture();
    } catch { shot = null; }
    if (!shot) return askCondition(id, "No picture was taken. Look at the package yourself and say what you see.");
    const image = (await toCanvas(shot, 1024)).toDataURL("image/jpeg", 0.85);
    $("#check-shot").src = image;
    $("#check-shot").hidden = false;
    $("#check-result").textContent = "Checking the picture…";
    let answer;
    try {
      answer = await post("/api/analyze-package", { image });
    } catch (error) {
      return askCondition(id, `Claude vision not used: ${error.message}. Look at the picture and say what you see.`);
    }
    if (answer.confidence === "high" && answer.condition !== "unclear") return await giveVerdict(id, answer.condition);
    askCondition(id, `Claude is not sure (${answer.condition}, ${answer.confidence}). ${answer.notes} Please decide.`);
  } finally {
    submit.disabled = false;
  }
});

form2().batch_id.oninput = () => { resetCheck(); showSensors(); };
form2().image.onchange = resetCheck;
$("#check-source").onchange = () => {
  resetCheck();
  document.querySelectorAll("[data-check]").forEach((d) => (d.hidden = d.dataset.check !== checkSource()));
  stopCamera();
  if (checkSource() === "camera") startCamera();
};

// Show what a dispatch would take before it is sent.
let stockList = [];
function showPick() {
  const form = $("#dispatch-form");
  const stock = stockList.filter((b) => b.product === form.product.value && new Date(b.use_by) > new Date());
  const available = Math.round(stock.reduce((sum, b) => sum + b.quantity_kg, 0) * 100) / 100;
  let left = Number(form.kg.value);
  const parts = [];
  for (const b of stock) {
    if (left <= 0) break;
    const take = Math.min(left, b.quantity_kg);
    parts.push(`${Math.round(take * 100) / 100} kg of ${b.batch_id} (${b.grade}, ${b.room_id}, ${b.days_left} days left)`);
    left -= take;
  }
  $("#pick").textContent = `${available} kg in date.` +
    (parts.length ? ` Will take ${parts.join("; ")}.` : "") + (left > 0.001 ? " Not enough stock." : "");
}
$("#dispatch-form").oninput = showPick;

onSubmit("#dispatch-form", async (form, data) => {
  const result = await act("/api/dispatch", data, (r) =>
    `Sent to ${data.destination}: ${r.sent.map((s) => `${s.kg} kg (${s.batch_id})`).join(", ")}`);
  if (result) form.kg.value = "";
  showPick();
});

onSubmit("#assign-form", (form, data) =>
  act("/api/assign", data, () => `${data.room_id} assigned. Approve its new setpoint on the dashboard.`));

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
  if ((name === "receive" && source() === "camera") || (name === "check" && checkSource() === "camera")) startCamera();
}
document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => openTab(b.dataset.tab)));

openTab("dashboard");
refresh();
setInterval(refresh, 2000);
