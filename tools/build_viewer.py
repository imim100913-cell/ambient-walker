#!/usr/bin/env python3
"""ステップ1実験用ビューア生成: 既存の街パック＋シミュレーションログから
地図＋軌跡＋現在位置補間のリプレイ画面（単一HTML）を書き出す。
使い方: python3 tools/build_viewer.py [run_dir] [area_id]
"""
import json, math, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN_DIR = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "runs" / "test1"
AREA_ID = sys.argv[2] if len(sys.argv) > 2 else "manazuru-test"
AREA = ROOT / "areas" / AREA_ID

meta = json.loads((AREA / "map_meta.json").read_text())
pois = json.loads((AREA / "poi.json").read_text())["pois"]
bbox = meta["bbox"]; W = meta["svg"]["width"]; H = meta["svg"]["height"]
center_lon, center_lat = meta["center"]
cos_lat = math.cos(math.radians(center_lat))
scale = min(W / ((bbox[2] - bbox[0]) * cos_lat), H / (bbox[3] - bbox[1]))

def project(lon, lat):
    x = W / 2 + (lon - center_lon) * cos_lat * scale
    y = H / 2 - (lat - center_lat) * scale
    return [round(x, 1), round(y, 1)]

# roads.svg の path 群を取り出し、スタイル属性を剥がしてこちらで付け直す
svg_raw = (AREA / "roads.svg").read_text()
paths = re.findall(r"<path[^>]*/>", svg_raw)
paths = [re.sub(r'\s(stroke|fill|stroke-width|opacity)="[^"]*"', "", p) for p in paths]
roads_inner = "\n".join(paths)
poi_pts = [{"xy": project(p["coord"][0], p["coord"][1]), "kind": p["kind"]} for p in pois]

def parse_ts(ts):
    h, m, s = ts[11:19].split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)

days = []
total_events = 0
total_legs = 0
for log_path in sorted((RUN_DIR / "logs").glob("*.jsonl")):
    events = []
    legs = []
    pending = None  # depart 待ち行列（次の arrive/home で閉じる）
    dist_total = 0.0
    for line in log_path.read_text().splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        ev = {"s": parse_ts(e["ts"]), "hm": e["ts"][11:16], "type": e["type"], "text": e["text"]}
        if e["type"] == "depart":
            ev["weather"] = e.get("weather")
            pending = {"start": ev["s"], "route": [project(lon, lat) for lon, lat in e["route"]],
                       "dist": e["distance_m"]}
            dist_total += e["distance_m"]
        elif e["type"] in ("arrive", "home") and pending is not None:
            pending["end"] = ev["s"]
            legs.append(pending)
            pending = None
        events.append(ev)
    total_events += len(events)
    total_legs += len(legs)
    days.append({"date": log_path.stem, "events": events, "legs": legs,
                 "dist_m": round(dist_total), "start": events[0]["s"], "end": events[-1]["s"]})

assert total_legs == 47 and total_events == 100, (total_legs, total_events)
data_json = json.dumps({"days": days, "pois": poi_pts}, ensure_ascii=False)

HTML = r"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>散歩ビューア（実験）</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #f4f2ec; color: #26282c; font-family: -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif; }
  .wrap { max-width: 1060px; margin: 0 auto; padding: 14px; }
  header { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
  h1 { font-size: 16px; font-weight: 600; margin: 0; }
  .sub { font-size: 12px; color: #7a7d82; }
  .tabs { display: flex; gap: 6px; margin-left: auto; }
  .tabs button, .controls button, .controls select { font-size: 13px; padding: 5px 12px; border: 1px solid #cfccc2; background: #fff; border-radius: 999px; color: #26282c; }
  .tabs button.on { background: #26282c; color: #fff; border-color: #26282c; }
  .main { display: flex; gap: 14px; margin-top: 12px; flex-wrap: wrap; }
  .mapbox { flex: 1 1 520px; background: #fbfaf7; border: 1px solid #e2dfd5; border-radius: 10px; overflow: hidden; }
  svg { display: block; width: 100%; height: auto; }
  .side { flex: 1 1 260px; display: flex; flex-direction: column; gap: 10px; min-width: 250px; }
  .card { background: #fff; border: 1px solid #e2dfd5; border-radius: 10px; padding: 12px 14px; }
  .clock { font-size: 30px; font-weight: 600; letter-spacing: .02em; }
  .status { font-size: 13px; color: #55585e; margin-top: 2px; }
  .latest { font-size: 14px; margin-top: 8px; line-height: 1.5; }
  .controls { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .controls input[type=range] { flex: 1; min-width: 120px; }
  .log { overflow-y: auto; max-height: 430px; font-size: 12.5px; line-height: 1.45; }
  .log div { padding: 3px 2px; border-bottom: 1px solid #f0eee7; color: #55585e; }
  .log div.now { color: #26282c; font-weight: 600; }
  .credit { font-size: 11px; color: #9a9da2; margin-top: 10px; }
  @keyframes pulse { 0% { r: 9; opacity: .35; } 100% { r: 20; opacity: 0; } }
  .pulse { animation: pulse 2.2s ease-out infinite; }
</style></head>
<body><div class="wrap">
  <header>
    <h1>散歩ビューア（実験リプレイ）</h1>
    <span class="sub">真鶴テストエリア／ステップ1のデータで再生</span>
    <div class="tabs" id="tabs"></div>
  </header>
  <div class="main">
    <div class="mapbox">
      <svg viewBox="0 0 1200 1200" id="map">
        <g stroke="#cfccc2" stroke-width="2" fill="none" stroke-linecap="round">__ROADS__</g>
        <g id="pois"></g>
        <g id="traj" fill="none" stroke="#b4552d" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" opacity="0.85"></g>
        <circle id="halo" r="9" fill="#26282c" opacity="0.3" class="pulse" cx="-50" cy="-50"></circle>
        <circle id="dot" r="7" fill="#26282c" stroke="#fff" stroke-width="2.5" cx="-50" cy="-50"></circle>
      </svg>
    </div>
    <div class="side">
      <div class="card">
        <div class="clock" id="clock">--:--</div>
        <div class="status" id="status">—</div>
        <div class="latest" id="latest">再生を押すと、その日の散歩が流れます。</div>
      </div>
      <div class="card controls">
        <button id="play">▶ 再生</button>
        <select id="speed">
          <option value="288">1日 = 1分</option>
          <option value="96" selected>1日 = 3分</option>
          <option value="28.8">1日 = 10分</option>
        </select>
        <input type="range" id="seek" min="0" max="1000" value="0">
      </div>
      <div class="card log" id="log"></div>
    </div>
  </div>
  <div class="credit">© OpenStreetMap contributors（ODbL）／実験用ビューア：状態はシミュレーションの再生です</div>
</div>
<script>
const DATA = __DATA__;
const tabsEl = document.getElementById('tabs');
const traj = document.getElementById('traj');
const dot = document.getElementById('dot'), halo = document.getElementById('halo');
const clockEl = document.getElementById('clock'), statusEl = document.getElementById('status');
const latestEl = document.getElementById('latest'), logEl = document.getElementById('log');
const playBtn = document.getElementById('play'), seekEl = document.getElementById('seek');
let dayIdx = 0, simS = 0, playing = false, lastTs = null, shownEvents = -1;

DATA.pois.forEach(p => {
  const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
  c.setAttribute('cx', p.xy[0]); c.setAttribute('cy', p.xy[1]); c.setAttribute('r', 4);
  c.setAttribute('fill', '#a8a49a'); document.getElementById('pois').appendChild(c);
});
DATA.days.forEach((d, i) => {
  const b = document.createElement('button');
  b.textContent = d.date.slice(5).replace('-', '/');
  if (i === 0) b.className = 'on';
  b.onclick = () => selectDay(i);
  tabsEl.appendChild(b);
});

function legPos(route, frac) {
  const cum = [0];
  for (let i = 1; i < route.length; i++) {
    const dx = route[i][0] - route[i-1][0], dy = route[i][1] - route[i-1][1];
    cum.push(cum[i-1] + Math.hypot(dx, dy));
  }
  const target = cum[cum.length - 1] * Math.min(Math.max(frac, 0), 1);
  let i = 1; while (i < cum.length - 1 && cum[i] < target) i++;
  const seg = cum[i] - cum[i-1] || 1, f = (target - cum[i-1]) / seg;
  return [route[i-1][0] + (route[i][0] - route[i-1][0]) * f,
          route[i-1][1] + (route[i][1] - route[i-1][1]) * f, route.slice(0, i).concat([[route[i-1][0] + (route[i][0] - route[i-1][0]) * f, route[i-1][1] + (route[i][1] - route[i-1][1]) * f]])];
}
function fmt(s) { const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0'); }

function render() {
  const d = DATA.days[dayIdx];
  let pos = null, moving = false, partial = null, doneDist = 0;
  traj.innerHTML = '';
  for (const leg of d.legs) {
    if (simS >= leg.end) {
      const pl = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
      pl.setAttribute('points', leg.route.map(p => p.join(',')).join(' '));
      traj.appendChild(pl);
      pos = leg.route[leg.route.length - 1]; doneDist += leg.dist;
    } else if (simS >= leg.start) {
      const frac = (simS - leg.start) / (leg.end - leg.start);
      const r = legPos(leg.route, frac);
      pos = [r[0], r[1]]; partial = r[2]; moving = true; doneDist += leg.dist * frac;
      const pl = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
      pl.setAttribute('points', partial.map(p => p.join(',')).join(' '));
      traj.appendChild(pl);
      break;
    } else break;
  }
  if (!pos && d.legs.length) pos = d.legs[0].route[0];
  if (pos) { dot.setAttribute('cx', pos[0]); dot.setAttribute('cy', pos[1]); halo.setAttribute('cx', pos[0]); halo.setAttribute('cy', pos[1]); }
  let lastEv = null, count = 0;
  for (const ev of d.events) { if (ev.s <= simS) { lastEv = ev; count++; } else break; }
  clockEl.textContent = fmt(simS);
  const distKm = (doneDist / 1000).toFixed(1);
  statusEl.textContent = (moving ? '移動中' : (lastEv ? ({ wake: '自宅', arrive: '滞在中', home: '自宅', sleep: '就寝' }[lastEv.type] || '') : '')) + ' ・ 今日 ' + distKm + ' km';
  if (lastEv) latestEl.textContent = lastEv.text;
  if (count !== shownEvents) {
    shownEvents = count;
    logEl.innerHTML = d.events.slice(0, count).map((ev, i) => '<div class="' + (i === count - 1 ? 'now' : '') + '">' + ev.text + '</div>').join('');
    logEl.scrollTop = logEl.scrollHeight;
  }
  seekEl.value = Math.round((simS - d.start) / (d.end - d.start) * 1000);
}
function selectDay(i) {
  dayIdx = i; simS = DATA.days[i].start; shownEvents = -1;
  [...tabsEl.children].forEach((b, j) => b.className = j === i ? 'on' : '');
  render();
}
function tick(ts) {
  if (!playing) return;
  if (lastTs === null) lastTs = ts;
  const d = DATA.days[dayIdx];
  simS += (ts - lastTs) / 1000 * parseFloat(document.getElementById('speed').value);
  lastTs = ts;
  if (simS >= d.end) { simS = d.end; playing = false; playBtn.textContent = '▶ 再生'; }
  render();
  if (playing) requestAnimationFrame(tick);
}
playBtn.onclick = () => {
  const d = DATA.days[dayIdx];
  if (!playing && simS >= d.end) { simS = d.start; shownEvents = -1; }
  playing = !playing; lastTs = null;
  playBtn.textContent = playing ? '⏸ 一時停止' : '▶ 再生';
  if (playing) requestAnimationFrame(tick);
};
seekEl.oninput = () => {
  const d = DATA.days[dayIdx];
  simS = d.start + (d.end - d.start) * seekEl.value / 1000;
  shownEvents = -1; render();
};
selectDay(0);
</script></body></html>
"""

out = HTML.replace("__ROADS__", roads_inner).replace("__DATA__", data_json)
out_path = RUN_DIR / "viewer.html"
out_path.write_text(out)
print(f"wrote {out_path} ({len(out)} bytes), days={len(days)}, legs={total_legs}, events={total_events}")
