#!/usr/bin/env python3
"""歩行エンジンのエントリポイント（設計書 §5-1 / §7 ステップ1）。

使い方（ステップ1の加速シミュレーション）:
  python3 engine/walker.py --area areas/manazuru-test \
      --simulate 2026-11-28 --days 3 --tick 1min --out runs/test1

- 追いつきループ条件は `next_boundary <= now and steps < 200`（§9 P4）。
- --tick はシミュレーション時計の刻み指定。境界イベント駆動のため
  結果は tick に依らないが、指定は受け付ける（設計書 §7 の CLI 互換）。
- 時刻・乱数に壁時計を使わないため、同じ入力からは必ず同じログが出る
  （verify_log.py の決定性チェック e の前提）。
- 終了コード規律（§9 P1）: 正常終了=0、致命的エラー=非0。
標準ライブラリのみ。
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from graph import Graph
from sim import Sim
from verbalize import verbalize
from weather import FixtureWeather

MAX_STEPS = 200


def load_pack(area_dir):
    with open(os.path.join(area_dir, "area.json"), encoding="utf-8") as f:
        area = json.load(f)
    graph = Graph(os.path.join(area_dir, "graph.json"))
    with open(os.path.join(area_dir, "poi.json"), encoding="utf-8") as f:
        pois = json.load(f)["pois"]
    return area, graph, pois


def run_until(sim, now, emit):
    """sim を now まで追いつかせる。emit(event) で各イベントを受け取る。"""
    steps = 0
    while steps < MAX_STEPS:
        boundary = sim.next_boundary()
        if boundary is None or boundary > now:
            break
        ev = sim.advance()
        if ev is not None:
            ev["text"] = verbalize(ev)
            emit(ev)
        steps += 1
    boundary = sim.next_boundary()
    if steps >= MAX_STEPS and boundary is not None and boundary <= now:
        ev = sim.make_gap(now)
        ev["text"] = verbalize(ev)
        emit(ev)
    sim.state["simulated_until"] = now.isoformat(timespec="seconds")
    sim.state["updated_at"] = now.isoformat(timespec="seconds")
    sim.state["weather_now"] = sim.weather.snapshot(now)


def simulate(area_dir, start_date, days, out_dir):
    area, graph, pois = load_pack(area_dir)
    weather = FixtureWeather()
    os.makedirs(os.path.join(out_dir, "logs"), exist_ok=True)
    state_path = os.path.join(out_dir, "state.json")

    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
        if state["area_id"] != area["area_id"]:
            raise SystemExit("state の area_id がパックと一致しません")
    else:
        state = Sim.new_state(area, start_date)
    sim = Sim(area, graph, pois, weather, state)

    open_files = {}
    def emit(ev):
        day = ev["ts"][:10]
        path = os.path.join(out_dir, "logs", f"{day}.jsonl")
        if day not in open_files:
            open_files[day] = open(path, "a", encoding="utf-8")
        open_files[day].write(json.dumps(ev, ensure_ascii=False) + "\n")

    first = datetime.fromisoformat(f"{start_date}T00:00:00")
    for i in range(days):
        day_end = first + timedelta(days=i, hours=23, minutes=59, seconds=59)
        run_until(sim, day_end, emit)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(sim.state, f, ensure_ascii=False, indent=1)
    for fh in open_files.values():
        fh.close()
    print(f"シミュレーション完了: {start_date} から {days} 日分 -> {out_dir}")


def main():
    ap = argparse.ArgumentParser(description="歩行エンジン")
    ap.add_argument("--area", required=True, help="街パックのディレクトリ")
    ap.add_argument("--simulate", required=True, help="開始日 YYYY-MM-DD")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--tick", default="1min",
                    help="シミュレーション時計の刻み（境界駆動のため結果は不変）")
    ap.add_argument("--out", required=True, help="出力先（state.json と logs/）")
    args = ap.parse_args()
    simulate(args.area, args.simulate, args.days, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
