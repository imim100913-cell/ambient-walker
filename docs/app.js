import { loadMapPack, mountMap, traceLog, prepareLiveMap, liveMapFrame, replayMapFrame, showMapFrame } from "./walk-map.js";
import { showWalkVideo } from "./walk-video.js";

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

const fixtureRuns = {
  atami: { firstDay: "2026-11-28", lastDay: "2026-11-28", path: "./fixtures/" },
  "manazuru-test": { firstDay: "2026-11-28", lastDay: "2026-11-30", path: "./fixtures/manazuru-test/" },
};
const query = new URLSearchParams(window.location.search);
const useFixture = query.get("source") === "fixture";
const liveDataBase = new URL("https://raw.githubusercontent.com/imim100913-cell/ambient-walker/data/");
let fixtureArea = Object.hasOwn(fixtureRuns, query.get("area")) ? query.get("area") : "atami";

const dateInput = document.getElementById("walk-date");
const modeButton = document.getElementById("toggle-replay");
const playbackControls = document.getElementById("playback");
const playButton = document.getElementById("play");
const speed = document.getElementById("speed");
const seek = document.getElementById("seek");
const clock = document.getElementById("replay-clock");
const eventList = document.getElementById("events");
const mapPanel = document.getElementById("map-panel");
const mapMessage = document.getElementById("map-message");
const message = document.getElementById("message");

let view;
let snapshot = null;
let entries = null;
let pack = null;
let timeline = null;
let liveMap = null;
let playback = null;
let frameId = null;
let shownCount = -1;
let loadVersion = 0;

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

function today() {
  return useFixture ? fixtureRuns[fixtureArea].lastDay : dayKey(new Date());
}

function liveTime() {
  if (useFixture && snapshot) {
    return snapshot.updatedAt.getTime() + Math.max(0, Date.now() - snapshot.fetchedAt);
  }
  return Date.now();
}

async function fetchData(base, path, requestedAt) {
  const url = new URL(path, base);
  url.searchParams.set("t", String(requestedAt));
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return response;
}

function formatReading(value, unit) {
  return Number.isFinite(value) ? `${value} ${unit}` : "—";
}

async function loadSnapshot(base, requestedAt) {
  const response = await fetchData(base, "state.json", requestedAt);
  const { area_id, walker, updated_at, simulated_until, weather_now, last_gap } = await response.json();
  const updatedAt = parseTimestamp(updated_at);
  if (!walker || !Object.hasOwn(statusLabels, walker.status)) {
    throw new Error("Invalid walker status");
  }
  const confirmedAt = simulated_until ? parseTimestamp(simulated_until).getTime() : updatedAt.getTime();
  let leg = null;
  if (walker.status === "moving" && walker.leg) {
    try {
      const start = parseTimestamp(walker.leg.depart_at).getTime();
      const end = parseTimestamp(walker.leg.arrive_at).getTime();
      const gapEnd = last_gap?.to ? parseTimestamp(last_gap.to).getTime() : -Infinity;
      if (start <= confirmedAt && start < end && start > gapEnd) {
        leg = { start, end, route: walker.leg.route };
      }
    } catch {
      // レグの日時が不正な場合は、確定位置だけを使う。
    }
  }
  return { areaId: area_id, walker, updatedAt, confirmedAt, weather: weather_now, leg, fetchedAt: requestedAt };
}

function showSnapshot() {
  const section = document.getElementById("snapshot");
  section.hidden = !snapshot || view.replay;
  if (section.hidden) {
    return;
  }
  const { walker, updatedAt, weather } = snapshot;

  document.getElementById("walker-status").textContent = statusLabels[walker.status];
  document.getElementById("place-label").textContent = walker.status === "moving"
    ? "最後にいた場所の種別" : "現在地の種別";
  document.getElementById("place").textContent = walker.place_label || "—";
  document.getElementById("temperature").textContent = formatReading(weather?.temp_c, "℃");
  document.getElementById("precipitation").textContent = formatReading(weather?.precip_mm, "mm");

  const time = document.getElementById("updated-at");
  time.dateTime = updatedAt.toISOString();
  time.textContent = `${dayKey(updatedAt)} ${clockFormat.format(updatedAt)} JST`;
}

function logItem(event, isLatest) {
  const timestamp = new Date(event.at);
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

async function loadLog(base, day, requestedAt) {
  const response = await fetchData(base, `logs/${day}.jsonl`, requestedAt);
  const jsonl = await response.text();
  return jsonl.split(/\r?\n/).filter((line) => line.trim()).map((line) => {
    const event = JSON.parse(line);
    if (typeof event.text !== "string") {
      throw new Error("Invalid log text");
    }
    return { ...event, at: parseTimestamp(event.ts).getTime() };
  });
}

function showLog(count) {
  const section = document.getElementById("daily-log");
  section.hidden = entries === null;
  if (section.hidden || shownCount === count) {
    return;
  }
  shownCount = count;
  document.getElementById("log-heading").textContent = view.replay ? "再生ログ" : "当日のログ";
  const date = document.getElementById("log-date");
  date.dateTime = view.day;
  date.textContent = `${view.day} JST`;
  const atLatest = eventList.scrollHeight - eventList.clientHeight - eventList.scrollTop < 4;
  eventList.replaceChildren(...entries.slice(0, count).map((event, index) => logItem(event, index === count - 1)));
  document.getElementById("empty-log").hidden = count > 0;
  if (view.replay || atLatest) {
    eventList.scrollTop = eventList.scrollHeight;
  }
}

function cancelFrame() {
  if (frameId !== null) {
    cancelAnimationFrame(frameId);
    frameId = null;
  }
}

function animateLive() {
  const time = liveTime();
  showMapFrame(liveMapFrame(liveMap, time));
  frameId = liveMap.leg && time < liveMap.leg.end ? requestAnimationFrame(animateLive) : null;
}

function showReplay() {
  const { time, start, end } = playback;
  const nextEvent = entries.findIndex((event) => event.at > time);
  const count = nextEvent === -1 ? entries.length : nextEvent;
  showLog(count);
  clock.dateTime = new Date(time).toISOString();
  clock.textContent = clockFormat.format(time);
  seek.value = end > start ? Math.round((time - start) / (end - start) * Number(seek.max)) : 0;
  seek.setAttribute("aria-valuetext", clock.textContent);
  if (timeline && pack) {
    const home = pack.project(pack.nodes[pack.area.home_node]);
    showMapFrame(replayMapFrame(timeline, time, home));
  }
}

function stopPlayback() {
  cancelFrame();
  playback.lastFrame = null;
  playback.playing = false;
  playButton.textContent = "再生";
}

function tickReplay(frameTime) {
  if (playback.lastFrame !== null) {
    const elapsed = (frameTime - playback.lastFrame) * Number(speed.value);
    playback.time = Math.min(playback.end, playback.time + elapsed);
  }
  playback.lastFrame = frameTime;
  showReplay();
  if (playback.time < playback.end) {
    frameId = requestAnimationFrame(tickReplay);
  } else {
    frameId = null;
    stopPlayback();
  }
}

function showSelectedLog() {
  modeButton.textContent = view.replay ? "現在の表示" : "この日を再生";
  modeButton.hidden = !view.replay && !entries?.length;
  if (view.replay && entries?.length) {
    const start = entries[0].at;
    const end = entries.at(-1).at;
    playback = { start, end, time: start, lastFrame: null, playing: false };
    playButton.disabled = seek.disabled = start === end;
    playButton.textContent = "再生";
    playbackControls.hidden = false;
    showReplay();
  } else {
    playbackControls.hidden = true;
    showLog(entries?.length ?? 0);
  }
}

async function loadDashboard() {
  const version = ++loadVersion;
  const requestedAt = Date.now();
  const base = useFixture ? new URL(fixtureRuns[fixtureArea].path, document.baseURI) : liveDataBase;
  const [stateResult, logResult] = await Promise.allSettled([
    view.replay && snapshot ? Promise.resolve(snapshot) : loadSnapshot(base, requestedAt),
    loadLog(base, view.day, requestedAt),
  ]);
  if (version !== loadVersion) {
    return;
  }
  if (stateResult.status === "fulfilled") {
    snapshot = stateResult.value;
  }
  if (logResult.status === "fulfilled") {
    // 別々に取得した当日ログが state の確定時刻より先に進んでいる場合は、揃うまで待つ。
    const historicalDay = view.replay && view.day < today();
    const confirmedAt = historicalDay ? Infinity : (snapshot?.confirmedAt ?? Infinity);
    const cutoff = Math.min(confirmedAt, liveTime());
    entries = logResult.value.filter((event) => event.at <= cutoff);
    shownCount = -1;
  }
  message.hidden = stateResult.status === "fulfilled" && logResult.status === "fulfilled";
  message.textContent = "データを取得できませんでした";
  showSnapshot();
  showSelectedLog();

  if (snapshot && pack?.area.area_id !== snapshot.areaId) {
    pack = null;
    mapPanel.hidden = true;
    mapMessage.hidden = true;
    cancelFrame();
    try {
      const nextPack = await loadMapPack(snapshot.areaId);
      if (version !== loadVersion) {
        return;
      }
      mountMap(nextPack);
      pack = nextPack;
      mapPanel.hidden = false;
    } catch {
      if (version === loadVersion) {
        mapMessage.hidden = false;
      }
    }
  }
  if (pack) {
    timeline = traceLog(entries ?? [], pack.project);
    if (view.replay) {
      if (playback) {
        showReplay();
      }
    } else {
      cancelFrame();
      liveMap = prepareLiveMap(snapshot, timeline, pack);
      animateLive();
    }
  }
  showWalkVideo(useFixture ? fixtureArea : snapshot?.areaId, pack?.project);
}

function selectDay(day, replay) {
  cancelFrame();
  view = { day, replay };
  entries = null;
  timeline = null;
  playback = null;
  shownCount = -1;
  dateInput.value = day;
  eventList.replaceChildren();
  showMapFrame();
  showSnapshot();
  showSelectedLog();
  message.textContent = "データを読み込んでいます";
  message.hidden = false;
  loadDashboard();
}

function setDateLimits() {
  dateInput.min = useFixture ? fixtureRuns[fixtureArea].firstDay : "";
  dateInput.max = today();
}

dateInput.addEventListener("change", () => {
  setDateLimits();
  if (!dateInput.value || !dateInput.checkValidity()) {
    dateInput.value = view.day;
    return;
  }
  selectDay(dateInput.value, dateInput.value !== today());
});

modeButton.addEventListener("click", () => {
  setDateLimits();
  selectDay(view.replay ? today() : view.day, !view.replay);
});

playButton.addEventListener("click", () => {
  if (playback.playing) {
    stopPlayback();
    return;
  }
  if (playback.time >= playback.end) {
    playback.time = playback.start;
    showReplay();
  }
  playback.playing = true;
  playButton.textContent = "一時停止";
  frameId = requestAnimationFrame(tickReplay);
});

seek.addEventListener("input", () => {
  playback.time = playback.start + (playback.end - playback.start) * Number(seek.value) / Number(seek.max);
  playback.lastFrame = null;
  showReplay();
});

const areaSelect = document.getElementById("fixture-area");
areaSelect.value = fixtureArea;
areaSelect.addEventListener("change", () => {
  fixtureArea = areaSelect.value;
  const url = new URL(window.location.href);
  url.searchParams.set("area", fixtureArea);
  history.replaceState(null, "", url);
  snapshot = null;
  pack = null;
  mapPanel.hidden = mapMessage.hidden = true;
  showWalkVideo(fixtureArea);
  setDateLimits();
  selectDay(today(), false);
});

document.getElementById("roads").addEventListener("error", () => {
  mapMessage.hidden = false;
});

document.getElementById("fixture-label").hidden = !useFixture;
document.getElementById("fixture-area-label").hidden = !useFixture;
showWalkVideo(useFixture ? fixtureArea : undefined);
setDateLimits();
selectDay(today(), false);

if (!useFixture) {
  setInterval(() => {
    setDateLimits();
    if (!view.replay) {
      const day = today();
      if (day !== view.day) {
        selectDay(day, false);
      } else {
        loadDashboard();
      }
    }
  }, 3 * 60 * 1000);
}
