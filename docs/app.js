"use strict";

const timeZone = "Asia/Tokyo";
const dayFormat = new Intl.DateTimeFormat("ja-JP", {
  timeZone,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
const clockFormat = new Intl.DateTimeFormat("ja-JP", {
  timeZone,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const statusLabels = {
  moving: "移動中",
  staying: "滞在中",
  home: "在宅中",
  sleeping: "就寝中",
};

const useFixture = new URLSearchParams(window.location.search).get("source") === "fixture";
const dataBase = useFixture
  ? new URL("./fixtures/", document.baseURI)
  : new URL("https://raw.githubusercontent.com/imim100913-cell/ambient-walker/data/");
const requestedAt = new Date();
const logDay = useFixture ? "2026-11-28" : dayKey(requestedAt);

function dayKey(date) {
  const parts = Object.fromEntries(dayFormat.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}

function parseTimestamp(value) {
  if (typeof value !== "string") {
    throw new Error("Missing timestamp");
  }
  // 既存エンジンのオフセットなしの日時は街パックと同じ日本時間。
  const hasOffset = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value);
  const date = new Date(hasOffset ? value : `${value}+09:00`);
  if (Number.isNaN(date.getTime())) {
    throw new Error("Invalid timestamp");
  }
  return date;
}

async function fetchData(path) {
  const url = new URL(path, dataBase);
  url.searchParams.set("t", String(requestedAt.getTime()));
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return response;
}

function formatReading(value, unit) {
  return Number.isFinite(value) ? `${value} ${unit}` : "—";
}

async function loadSnapshot() {
  const response = await fetchData("state.json");
  const { walker, updated_at, weather_now } = await response.json();
  const updatedAt = parseTimestamp(updated_at);
  if (!walker || !Object.hasOwn(statusLabels, walker.status)) {
    throw new Error("Invalid walker status");
  }

  document.getElementById("walker-status").textContent = statusLabels[walker.status];
  if (walker.status === "moving") {
    document.getElementById("place-label").textContent = "最後にいた場所の種別";
  }
  document.getElementById("place").textContent = walker.place_label || "—";
  document.getElementById("temperature").textContent = formatReading(weather_now?.temp_c, "℃");
  document.getElementById("precipitation").textContent = formatReading(weather_now?.precip_mm, "mm");

  const time = document.getElementById("updated-at");
  time.dateTime = updatedAt.toISOString();
  time.textContent = `${dayKey(updatedAt)} ${clockFormat.format(updatedAt)} JST`;
  document.getElementById("snapshot").hidden = false;
}

function logItem(event, isLatest) {
  const timestamp = parseTimestamp(event.ts);
  const time = document.createElement("time");
  time.dateTime = timestamp.toISOString();
  time.textContent = clockFormat.format(timestamp);

  const description = document.createElement("span");
  description.className = "event-description";
  const prefix = `${time.textContent} `;
  description.textContent = event.text.startsWith(prefix) ? event.text.slice(prefix.length) : event.text;

  const item = document.createElement("li");
  item.append(time, " ", description);
  if (isLatest) {
    const label = document.createElement("span");
    label.className = "latest";
    label.textContent = "最新";
    item.append(" ", label);
  }
  return item;
}

async function loadLog() {
  const response = await fetchData(`logs/${logDay}.jsonl`);
  const jsonl = await response.text();
  const entries = jsonl.split(/\r?\n/).filter((line) => line.trim()).map((line) => JSON.parse(line));
  const items = entries.map((event, index) => logItem(event, index === entries.length - 1));

  const date = document.getElementById("log-date");
  date.dateTime = logDay;
  date.textContent = `${logDay} JST`;
  document.getElementById("events").replaceChildren(...items);
  document.getElementById("empty-log").hidden = items.length > 0;
  document.getElementById("daily-log").hidden = false;
}

async function loadDashboard() {
  document.getElementById("fixture-label").hidden = !useFixture;
  const results = await Promise.allSettled([loadSnapshot(), loadLog()]);
  const message = document.getElementById("message");
  if (results.some(({ status }) => status === "rejected")) {
    message.textContent = "データを取得できませんでした";
  } else {
    message.hidden = true;
  }
}

loadDashboard();
