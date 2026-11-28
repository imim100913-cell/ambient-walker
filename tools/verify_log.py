#!/usr/bin/env python3
"""ログ不変条件チェッカー（設計書 §7 ステップ1 / §9 P4）。

チェック項目:
  a. 時刻の単調性: 全イベントの ts が増加列
  b. 速度の整合: 全レグで 距離÷所要時間 が 3.5〜4.5 km/h の範囲内
  c. 位置の連続性: 各 depart の出発地が直前 arrive/home の到着地と一致
  d. 匿名化（構造チェック）: poi.json に name キーが存在しないこと、
     ログの place 表記が種別辞書（engine/verbalize.py）由来のみであること
  e. 決定性: 同じ日付範囲を2回実行し、ログのハッシュが完全一致

使い方:
  python3 tools/verify_log.py --area areas/manazuru-test \
      --run-dir runs/test1 --dates 2026-11-28,2026-11-29,2026-11-30
標準ライブラリのみ。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "engine"))
from verbalize import KIND_LABELS, HOME_LABEL  # noqa: E402


def load_events(run_dir, dates):
    events = []
    for day in dates:
        path = os.path.join(run_dir, "logs", f"{day}.jsonl")
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
    return events


def check_a(events):
    prev = None
    for ev in events:
        ts = datetime.fromisoformat(ev["ts"])
        if prev is not None and not ts > prev:
            return False, f"ts が増加列でない: {prev} -> {ts}"
        prev = ts
    return True, f"{len(events)} イベント単調増加"


def check_b(events):
    pending = None
    n = 0
    for ev in events:
        if ev["type"] == "depart":
            pending = ev
        elif ev["type"] in ("arrive", "home") and pending is not None:
            dur_s = (datetime.fromisoformat(ev["ts"])
                     - datetime.fromisoformat(pending["ts"])).total_seconds()
            if dur_s <= 0:
                return False, f"所要時間が正でない: {pending['ts']}"
            speed = pending["distance_m"] / dur_s * 3.6
            if not (3.5 - 1e-9 <= speed <= 4.5 + 1e-9):
                return False, (f"速度 {speed:.3f} km/h が範囲外 "
                               f"({pending['ts']} {pending['from']}->{pending['to']})")
            n += 1
            pending = None
    return True, f"{n} レグ全て 3.5〜4.5 km/h"


def check_c(events):
    current = None
    for ev in events:
        t = ev["type"]
        if t == "wake":
            current = HOME_LABEL
        elif t == "depart":
            if current is not None and ev["from"] != current:
                return False, (f"出発地不一致: {ev['ts']} depart.from={ev['from']} "
                               f"!= 現在地 {current}")
            current = None  # 移動中
        elif t == "arrive":
            current = ev["place"]
        elif t == "home":
            current = HOME_LABEL
    return True, "全 depart の出発地が直前の到着地と一致"


def _has_name_key(obj):
    if isinstance(obj, dict):
        if "name" in obj:
            return True
        return any(_has_name_key(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_name_key(v) for v in obj)
    return False


def check_d(area_dir, events):
    with open(os.path.join(area_dir, "poi.json"), encoding="utf-8") as f:
        poi_data = json.load(f)
    if _has_name_key(poi_data):
        return False, "poi.json に name キーが存在する"
    kinds = {p["kind"] for p in poi_data["pois"]}
    unknown = kinds - set(KIND_LABELS)
    if unknown:
        return False, f"poi.json に辞書外の kind: {sorted(unknown)}"
    allowed = set(KIND_LABELS.values()) | {HOME_LABEL}
    for ev in events:
        for field in ("from", "to", "place"):
            if field in ev and ev[field] not in allowed:
                return False, f"辞書外の place 表記: {ev[field]} ({ev['ts']})"
    return True, f"name キーなし、place は辞書由来のみ（POI {len(poi_data['pois'])} 件）"


def _run_walker(area_dir, dates, out_dir):
    cmd = [sys.executable, os.path.join(REPO_ROOT, "engine", "walker.py"),
           "--area", area_dir, "--simulate", dates[0],
           "--days", str(len(dates)), "--tick", "1min", "--out", out_dir]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def _hash_logs(run_dir, dates):
    h = {}
    for day in dates:
        path = os.path.join(run_dir, "logs", f"{day}.jsonl")
        with open(path, "rb") as f:
            h[day] = hashlib.sha256(f.read()).hexdigest()
    return h


def check_e(area_dir, dates):
    with tempfile.TemporaryDirectory() as td:
        d1 = os.path.join(td, "run1")
        d2 = os.path.join(td, "run2")
        _run_walker(area_dir, dates, d1)
        _run_walker(area_dir, dates, d2)
        h1 = _hash_logs(d1, dates)
        h2 = _hash_logs(d2, dates)
    if h1 != h2:
        diff = [d for d in dates if h1[d] != h2[d]]
        return False, f"ハッシュ不一致の日: {diff}"
    return True, "2回実行で全日ハッシュ一致"


def main():
    ap = argparse.ArgumentParser(description="ログ不変条件チェック")
    ap.add_argument("--area", required=True)
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--dates", required=True, help="カンマ区切り YYYY-MM-DD,...")
    args = ap.parse_args()
    dates = [d.strip() for d in args.dates.split(",") if d.strip()]

    events = load_events(args.run_dir, dates)
    results = [
        ("a. 時刻の単調性", check_a(events)),
        ("b. 速度の整合", check_b(events)),
        ("c. 位置の連続性", check_c(events)),
        ("d. 匿名化（構造）", check_d(args.area, events)),
        ("e. 決定性", check_e(args.area, dates)),
    ]
    all_ok = True
    for name, (ok, detail) in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        all_ok = all_ok and ok
    print("結果:", "全て合格" if all_ok else "不合格あり")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
