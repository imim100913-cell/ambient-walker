#!/usr/bin/env python3
"""歩行エンジンのエントリポイント（設計書 §5-1 / §7 ステップ1）。

使い方（ステップ1の加速シミュレーション）:
  python3 engine/walker.py --area areas/manazuru-test \
      --simulate 2026-11-28 --days 3 --tick 1min --out runs/test1

使い方（実時計の追いつき実行 / walker.yml）:
  python3 engine/walker.py --state live/state.json --out live/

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
from zoneinfo import ZoneInfo

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(ENGINE_DIR)
sys.path.insert(0, ENGINE_DIR)

from graph import Graph
from sim import Sim
from verbalize import verbalize
from weather import FixtureWeather

MAX_STEPS = 200
DEFAULT_AREA_ID = "atami"
VALID_STATUSES = ("moving", "staying", "home", "sleeping")


def load_pack(area_dir):
    with open(os.path.join(area_dir, "area.json"), encoding="utf-8") as f:
        area = json.load(f)
    graph = Graph(os.path.join(area_dir, "graph.json"))
    with open(os.path.join(area_dir, "poi.json"), encoding="utf-8") as f:
        pois = json.load(f)["pois"]
    return area, graph, pois


def validate_state(state):
    """state.json の最小スキーマ検証（設計書 §4-1 / §5-1）。"""
    if not isinstance(state, dict) or state.get("schema") != 1:
        raise ValueError("schema != 1")
    if not isinstance(state.get("area_id"), str) or not state["area_id"]:
        raise ValueError("area_id が不正です")
    for ts_key in ("updated_at", "simulated_until"):
        if not isinstance(state.get(ts_key), str):
            raise ValueError(f"{ts_key} が文字列ではありません")
        datetime.fromisoformat(state[ts_key])
    rng = state.get("rng")
    if (not isinstance(rng, dict)
            or not isinstance(rng.get("day"), str)
            or not isinstance(rng.get("seq"), int)
            or isinstance(rng.get("seq"), bool)
            or rng["seq"] < 0):
        raise ValueError("rng が不正です")
    w = state.get("walker")
    if not isinstance(w, dict) or w.get("status") not in VALID_STATUSES:
        raise ValueError("walker.status が不正です")
    if w.get("node_id") is None or not isinstance(w.get("place_label"), str):
        raise ValueError("walker.node_id / place_label が不正です")
    if w["status"] == "moving":
        if not isinstance(w.get("leg"), dict):
            raise ValueError("status=moving なのに leg がありません")
    elif w.get("leg") is not None:
        raise ValueError("status!=moving なのに leg が残っています")
    if w["status"] == "staying":
        if not isinstance(w.get("stay_until"), str):
            raise ValueError("status=staying なのに stay_until がありません")
        datetime.fromisoformat(w["stay_until"])
    elif w.get("stay_until") is not None:
        raise ValueError("status!=staying なのに stay_until が残っています")
    totals = state.get("totals")
    if (not isinstance(totals, dict)
            or not isinstance(totals.get("distance_m_today"), (int, float))
            or not isinstance(totals.get("distance_m_all"), (int, float))):
        raise ValueError("totals が不正です")
    if "last_gap" not in state:
        raise ValueError("last_gap キーがありません")


def _normalize_state_tz(state, tz):
    """既存の state に naive 時刻が含まれる場合、エリアの tz を付与する。"""
    def fix(ts):
        if ts is None:
            return None
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.isoformat(timespec="seconds")

    state["updated_at"] = fix(state["updated_at"])
    state["simulated_until"] = fix(state["simulated_until"])
    w = state["walker"]
    w["boundary_at"] = fix(w.get("boundary_at"))
    if "stay_until" not in w:
        w["stay_until"] = w["boundary_at"] if w["status"] == "staying" else None
    else:
        w["stay_until"] = fix(w.get("stay_until"))
    if isinstance(w.get("leg"), dict):
        w["leg"]["depart_at"] = fix(w["leg"].get("depart_at"))
        w["leg"]["arrive_at"] = fix(w["leg"].get("arrive_at"))
    if isinstance(state.get("weather_now"), dict) and state["weather_now"].get("at"):
        state["weather_now"]["at"] = fix(state["weather_now"]["at"])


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


def run_live(state_path, out_dir, area_dir=None, now_override=None):
    """チェックポイント state.json から現在時刻まで追いつき実行する。"""
    state = None
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
        if isinstance(state, dict) and isinstance(state.get("walker"), dict):
            w = state["walker"]
            if "stay_until" not in w:
                w["stay_until"] = (w.get("boundary_at")
                                   if w.get("status") == "staying" else None)
        validate_state(state)

    if area_dir is None:
        area_id = state["area_id"] if state is not None else DEFAULT_AREA_ID
        area_dir = os.path.join(REPO_ROOT, "areas", area_id)
    area, graph, pois = load_pack(area_dir)
    if state is not None and state["area_id"] != area["area_id"]:
        raise ValueError("state の area_id がパックと一致しません")

    tz = ZoneInfo(area.get("timezone", "Asia/Tokyo"))
    if now_override:
        now = datetime.fromisoformat(now_override)
        if now.tzinfo is None:
            now = now.replace(tzinfo=tz)
        now = now.replace(microsecond=0)
    else:
        now = datetime.now(tz).replace(microsecond=0)

    if state is None:
        state = Sim.new_state(area, now.date().isoformat(), tz=tz)
    else:
        _normalize_state_tz(state, tz)

    prev_until = datetime.fromisoformat(state["simulated_until"])
    if now <= prev_until:
        print(f"追いつき不要: now={now.isoformat(timespec='seconds')} "
              f"<= simulated_until={state['simulated_until']}")
        return 0

    weather = FixtureWeather()
    sim = Sim(area, graph, pois, weather, state)
    events_buf = []
    run_until(sim, now, events_buf.append)
    validate_state(sim.state)

    if events_buf:
        logs_dir = os.path.join(out_dir, "logs")
        os.makedirs(logs_dir, exist_ok=True)
        by_day = {}
        for ev in events_buf:
            by_day.setdefault(ev["ts"][:10], []).append(ev)
        for day, evs in by_day.items():
            log_path = os.path.join(logs_dir, f"{day}.jsonl")
            with open(log_path, "a", encoding="utf-8") as fh:
                for ev in evs:
                    fh.write(json.dumps(ev, ensure_ascii=False) + "\n")

    abs_state_path = os.path.abspath(state_path)
    os.makedirs(os.path.dirname(abs_state_path), exist_ok=True)
    tmp_path = f"{abs_state_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(sim.state, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp_path, abs_state_path)
    print(f"追いつき完了: simulated_until={sim.state['simulated_until']} "
          f"events={len(events_buf)} status={sim.state['walker']['status']}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="歩行エンジン")
    ap.add_argument("--area", default=None, help="街パックのディレクトリ")
    ap.add_argument("--state", default=None, help="state.json のパス（実時計追いつき用）")
    ap.add_argument("--simulate", default=None, help="開始日 YYYY-MM-DD（加速モード）")
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--tick", default="1min",
                    help="シミュレーション時計の刻み（境界駆動のため結果は不変）")
    ap.add_argument("--now", default=None,
                    help="実時計モードの現在時刻上書き（ISO8601、検証用）")
    ap.add_argument("--out", required=True, help="出力先（state.json と logs/）")
    args = ap.parse_args()

    try:
        if args.simulate is not None:
            area_dir = args.area or os.path.join(REPO_ROOT, "areas", DEFAULT_AREA_ID)
            simulate(area_dir, args.simulate, args.days, args.out)
            return 0
        state_path = args.state or os.path.join(args.out, "state.json")
        return run_live(state_path, args.out, area_dir=args.area,
                        now_override=args.now)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
