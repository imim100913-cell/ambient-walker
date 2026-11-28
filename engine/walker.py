#!/usr/bin/env python3
"""歩行エンジンのエントリポイント（設計書 §3-3 / §5-1 / §9 P1・P4）。

使い方:
  # 実時間モード（walker.yml 定期実行。既定エリアは state.area_id または areas/atami）
  python3 engine/walker.py --state live/state.json --out live/

  # 加速シミュレーション（ステップ1・verify_log.py 互換）
  python3 engine/walker.py --area areas/manazuru-test \
      --simulate 2026-11-28 --days 3 --tick 1min --out runs/test1

- 追いつきループ条件は `while next_boundary <= now and steps < 200`（§9 P4）。
- 外部API（Open-Meteo）の障害時はフォールバックで処理を継続し終了コード 0、
  state 破損やスキーマ不一致などの致命的エラーのみ非0を返す（§9 P1）。
- state.json は書き込み前にスキーマ検証し、検証NGなら既存 state を上書きしない（§4-1 / §5-1）。
標準ライブラリのみ。
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(ENGINE_DIR)
DEFAULT_AREA_ID = "atami"

sys.path.insert(0, ENGINE_DIR)

from graph import Graph, haversine_m  # noqa: E402
from sim import Sim  # noqa: E402
from verbalize import HOME_LABEL, KIND_LABELS, verbalize  # noqa: E402
from weather import FixtureWeather, OpenMeteoWeather  # noqa: E402

MAX_STEPS = 200
VALID_STATUSES = ("moving", "staying", "home", "sleeping")
LABEL_TO_KIND = {v: k for k, v in KIND_LABELS.items()}
LABEL_TO_KIND[HOME_LABEL] = "home"


class EngineError(Exception):
    """致命的エンジンエラー（終了コード非0の対象）。"""


def resolve_area_dir(area_arg):
    if area_arg is None:
        return os.path.join(REPO_ROOT, "areas", DEFAULT_AREA_ID)
    if os.path.isdir(area_arg):
        return area_arg
    candidate = os.path.join(REPO_ROOT, "areas", area_arg)
    if os.path.isdir(candidate):
        return candidate
    raise EngineError(f"街パックが見つかりません: {area_arg}")


def load_pack(area_dir):
    try:
        with open(os.path.join(area_dir, "area.json"), encoding="utf-8") as f:
            area = json.load(f)
        graph = Graph(os.path.join(area_dir, "graph.json"))
        with open(os.path.join(area_dir, "poi.json"), encoding="utf-8") as f:
            pois = json.load(f)["pois"]
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise EngineError(f"街パックの読み込みに失敗しました ({area_dir}): {exc}") from exc
    return area, graph, pois


def _ensure_tz(dt, tz):
    if tz is None:
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _norm_iso(value, tz, field_name):
    if not isinstance(value, str) or not value:
        raise EngineError(f"{field_name} が不正な日時文字列です")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise EngineError(f"{field_name} のISO日時解釈に失敗しました: {value}") from exc
    return _ensure_tz(dt, tz).isoformat(timespec="seconds")


def _nearest_node_id(graph, coord):
    best_id = None
    best_d = float("inf")
    for nid, ncoord in graph.nodes.items():
        d = haversine_m(coord, ncoord)
        if d < best_d:
            best_d = d
            best_id = nid
    return best_id


def normalize_input_state(state, area, graph, tz=None):
    """読み込んだ state.json を検証し、欠落している内部補助キーを正規化する。"""
    if not isinstance(state, dict):
        raise EngineError("state.json のトップレベルがオブジェクトではありません")
    if state.get("schema") != 1:
        raise EngineError(f"未対応の state schema です: {state.get('schema')}")
    if state.get("area_id") != area["area_id"]:
        raise EngineError(
            f"state の area_id ({state.get('area_id')}) が街パック ({area['area_id']}) と一致しません"
        )

    state["simulated_until"] = _norm_iso(
        state.get("simulated_until"), tz, "simulated_until"
    )
    sim_until_dt = datetime.fromisoformat(state["simulated_until"])

    if state.get("updated_at"):
        state["updated_at"] = _norm_iso(state["updated_at"], tz, "updated_at")
    else:
        state["updated_at"] = state["simulated_until"]

    rng = state.get("rng")
    if rng is None:
        rng = {"day": sim_until_dt.date().isoformat(), "seq": 0}
        state["rng"] = rng
    if (not isinstance(rng, dict)
            or not isinstance(rng.get("day"), str)
            or not isinstance(rng.get("seq"), int)
            or isinstance(rng.get("seq"), bool)
            or rng["seq"] < 0):
        raise EngineError("state.rng が不正です")

    if not isinstance(state.get("day"), str) or not state.get("day"):
        state["day"] = rng["day"]
    state["outings_today"] = int(state.get("outings_today", 0))
    if not isinstance(state.get("visited_today"), list):
        state["visited_today"] = []

    w = state.get("walker")
    if not isinstance(w, dict):
        raise EngineError("state.walker が不正です")
    status = w.get("status")
    if status not in VALID_STATUSES:
        raise EngineError(f"state.walker.status が不正です: {status}")

    home_node = str(area["home_node"])
    w["node_id"] = str(w.get("node_id", home_node))
    if w["node_id"] not in graph.nodes:
        raise EngineError(f"state.walker.node_id がグラフに存在しません: {w['node_id']}")

    if not isinstance(w.get("place_label"), str) or not w["place_label"]:
        w["place_label"] = HOME_LABEL if w["node_id"] == home_node else "ベンチ"
    if not isinstance(w.get("place_kind"), str) or not w["place_kind"]:
        default_kind = "home" if w["node_id"] == home_node else "bench"
        w["place_kind"] = LABEL_TO_KIND.get(w["place_label"], default_kind)
    w.setdefault("home_next", None)

    if status == "moving":
        leg = w.get("leg")
        if not isinstance(leg, dict):
            raise EngineError("status=moving ですが walker.leg が存在しません")
        leg["depart_at"] = _norm_iso(leg.get("depart_at"), tz, "walker.leg.depart_at")
        leg["arrive_at"] = _norm_iso(leg.get("arrive_at"), tz, "walker.leg.arrive_at")
        route = leg.get("route")
        if not isinstance(route, list) or len(route) < 1:
            raise EngineError("walker.leg.route が不正です")
        if "to_kind" not in leg or not leg["to_kind"]:
            leg["to_kind"] = LABEL_TO_KIND.get(leg.get("to_label"), "bench")
        if "to_node" not in leg or leg["to_node"] is None:
            leg["to_node"] = _nearest_node_id(graph, route[-1])
        else:
            leg["to_node"] = str(leg["to_node"])
        if leg["to_node"] not in graph.nodes:
            raise EngineError(f"walker.leg.to_node がグラフに存在しません: {leg['to_node']}")
        leg["distance_m"] = float(leg["distance_m"])
    elif w.get("leg") is not None:
        raise EngineError("status!=moving ですが walker.leg が残っています")
    else:
        w["leg"] = None

    if w.get("stay_until") is not None:
        if status != "staying":
            raise EngineError("status!=staying ですが walker.stay_until が残っています")
        w["stay_until"] = _norm_iso(w["stay_until"], tz, "walker.stay_until")
    else:
        w["stay_until"] = None

    if w.get("boundary_at") is not None:
        w["boundary_at"] = _norm_iso(w["boundary_at"], tz, "walker.boundary_at")
    else:
        sim_tmp = Sim.__new__(Sim)
        sim_tmp.area = area
        sim_tmp.state = state
        sim_tmp.home_node = home_node
        if status == "moving":
            w["boundary_at"] = w["leg"]["arrive_at"]
        elif status == "staying" and w["stay_until"] is not None:
            w["boundary_at"] = w["stay_until"]
        elif status == "staying":
            w["boundary_at"] = (
                sim_until_dt + timedelta(minutes=sim_tmp._randint(10, 30))
            ).isoformat(timespec="seconds")
        elif status == "sleeping":
            if sim_until_dt.hour < 6:
                wake_base = sim_until_dt.replace(
                    hour=6, minute=5, second=0, microsecond=0
                )
            else:
                tomorrow = (sim_until_dt + timedelta(days=1)).date().isoformat()
                wake_base = datetime.fromisoformat(f"{tomorrow}T06:05:00")
                if tz is not None:
                    wake_base = wake_base.replace(tzinfo=tz)
            w["boundary_at"] = (
                wake_base + timedelta(minutes=sim_tmp._randint(0, 50))
            ).isoformat(timespec="seconds")
        elif status == "home":
            sim_tmp._enter_home(sim_until_dt)

    w["stay_until"] = w["boundary_at"] if status == "staying" else None

    if isinstance(state.get("weather_now"), dict) and state["weather_now"].get("at"):
        state["weather_now"]["at"] = _norm_iso(
            state["weather_now"]["at"], tz, "weather_now.at"
        )

    totals = state.get("totals")
    if totals is None:
        totals = {"distance_m_today": 0.0, "distance_m_all": 0.0}
        state["totals"] = totals
    if not isinstance(totals, dict):
        raise EngineError("state.totals が不正です")
    try:
        totals["distance_m_today"] = float(totals["distance_m_today"])
        totals["distance_m_all"] = float(totals["distance_m_all"])
    except (KeyError, TypeError, ValueError) as exc:
        raise EngineError("state.totals の距離値が不正です") from exc

    state.setdefault("weather_now", None)
    state.setdefault("last_gap", None)
    return state


def validate_state(state, area, graph):
    """書き出し前の state.json スキーマ・不変条件検証（§4-1 / §5-1）。"""
    if not isinstance(state, dict) or state.get("schema") != 1:
        raise EngineError("検証失敗: schema が 1 ではありません")
    if state.get("area_id") != area["area_id"]:
        raise EngineError("検証失敗: area_id が街パックと一致しません")
    for k in ("simulated_until", "updated_at"):
        if not isinstance(state.get(k), str):
            raise EngineError(f"検証失敗: {k} が文字列ではありません")
        try:
            datetime.fromisoformat(state[k])
        except ValueError as exc:
            raise EngineError(f"検証失敗: {k} が不正なISO日時です") from exc

    rng = state.get("rng")
    if (not isinstance(rng, dict)
            or not isinstance(rng.get("day"), str)
            or not isinstance(rng.get("seq"), int)
            or isinstance(rng.get("seq"), bool)
            or rng["seq"] < 0):
        raise EngineError("検証失敗: rng が不正です")

    w = state.get("walker")
    if not isinstance(w, dict) or w.get("status") not in VALID_STATUSES:
        raise EngineError("検証失敗: walker.status が不正です")
    if str(w.get("node_id")) not in graph.nodes:
        raise EngineError("検証失敗: walker.node_id がグラフ外です")
    if not isinstance(w.get("place_label"), str) or not w["place_label"]:
        raise EngineError("検証失敗: walker.place_label が空です")
    if not isinstance(w.get("boundary_at"), str):
        raise EngineError("検証失敗: walker.boundary_at が未設定です")
    try:
        datetime.fromisoformat(w["boundary_at"])
    except ValueError as exc:
        raise EngineError("検証失敗: walker.boundary_at が不正なISO日時です") from exc

    status = w["status"]
    if status == "moving":
        leg = w.get("leg")
        if not isinstance(leg, dict):
            raise EngineError("検証失敗: moving 時に leg がありません")
        for lk in ("depart_at", "arrive_at"):
            datetime.fromisoformat(leg[lk])
        route = leg.get("route")
        if not isinstance(route, list) or not (1 <= len(route) <= 100):
            raise EngineError("検証失敗: leg.route の点数が不正です")
    elif w.get("leg") is not None:
        raise EngineError("検証失敗: 非 moving 時に leg が残っています")

    if status == "staying":
        if not isinstance(w.get("stay_until"), str):
            raise EngineError("検証失敗: staying 時に stay_until がありません")
        datetime.fromisoformat(w["stay_until"])
    elif w.get("stay_until") is not None:
        raise EngineError("検証失敗: 非 staying 時に stay_until が残っています")

    totals = state.get("totals")
    if not isinstance(totals, dict):
        raise EngineError("検証失敗: totals がありません")
    for tk in ("distance_m_today", "distance_m_all"):
        val = totals.get(tk)
        if not isinstance(val, (int, float)) or val < 0:
            raise EngineError(f"検証失敗: totals.{tk} が不正です")

    wn = state.get("weather_now")
    if wn is not None:
        if not isinstance(wn, dict) or not isinstance(wn.get("at"), str):
            raise EngineError("検証失敗: weather_now が不正です")
        for wk in ("temp_c", "code", "precip_mm", "wind_kmh"):
            if not isinstance(wn.get(wk), (int, float)):
                raise EngineError(f"検証失敗: weather_now.{wk} が数値ではありません")

    if "last_gap" not in state:
        raise EngineError("検証失敗: last_gap キーがありません")


def write_state_atomic(state_path, state, indent=2):
    parent = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".state.", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=indent)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, state_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def append_events(out_dir, events):
    """イベントがあるときだけ logs/YYYY-MM-DD.jsonl に追記する（§9 P1）。"""
    if not events:
        return
    logs_dir = os.path.join(out_dir, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    open_files = {}
    try:
        for ev in events:
            day = ev["ts"][:10]
            if day not in open_files:
                path = os.path.join(logs_dir, f"{day}.jsonl")
                open_files[day] = open(path, "a", encoding="utf-8")
            open_files[day].write(json.dumps(ev, ensure_ascii=False) + "\n")
    finally:
        for fh in open_files.values():
            fh.close()


def run_until(sim, now, emit, max_steps=MAX_STEPS):
    """sim を now まで追いつかせる。emit(event) で各イベントを受け取る。

    終了条件は `while next_boundary <= now and steps < 200`（§9 P4）。
    未来の境界イベント（next_boundary > now）は先出ししない。
    """
    steps = 0
    next_boundary = sim.next_boundary()
    while next_boundary is not None and next_boundary <= now and steps < max_steps:
        ev = sim.advance()
        if ev is not None:
            ev["text"] = verbalize(ev)
            emit(ev)
        steps += 1
        next_boundary = sim.next_boundary()
    if steps >= max_steps and next_boundary is not None and next_boundary <= now:
        ev = sim.make_gap(now)
        ev["text"] = verbalize(ev)
        emit(ev)
    prev_until = datetime.fromisoformat(sim.state["simulated_until"])
    until_dt = now if now >= prev_until else prev_until
    if sim.state["walker"]["status"] != "moving":
        sim._rollover_if_needed(until_dt)
    sim.state["simulated_until"] = until_dt.isoformat(timespec="seconds")
    sim.state["updated_at"] = now.isoformat(timespec="seconds")
    sim.state["weather_now"] = sim.weather.snapshot(now)


def simulate(area_dir, start_date, days, out_dir, state_path=None,
             max_steps=MAX_STEPS):
    area, graph, pois = load_pack(area_dir)
    weather = FixtureWeather()
    os.makedirs(os.path.join(out_dir, "logs"), exist_ok=True)
    if state_path is None:
        state_path = os.path.join(out_dir, "state.json")

    if os.path.exists(state_path):
        try:
            with open(state_path, encoding="utf-8") as f:
                raw_state = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            raise EngineError(f"state.json の読み込みに失敗しました: {exc}") from exc
        state = normalize_input_state(raw_state, area, graph, tz=None)
    else:
        state = Sim.new_state(area, start_date, tz=None)
    sim = Sim(area, graph, pois, weather, state)

    first = datetime.fromisoformat(f"{start_date}T00:00:00")
    for i in range(days):
        day_events = []
        day_end = first + timedelta(days=i, hours=23, minutes=59, seconds=59)
        run_until(sim, day_end, day_events.append, max_steps=max_steps)
        validate_state(sim.state, area, graph)
        append_events(out_dir, day_events)
        write_state_atomic(state_path, sim.state, indent=1)
    print(f"シミュレーション完了: {start_date} から {days} 日分 -> {out_dir}")


def run_realtime(area_arg, state_path, out_dir, now_override=None,
                 max_steps=MAX_STEPS, weather_url=None):
    if state_path is None:
        state_path = os.path.join(out_dir, "state.json")

    raw_state = None
    state_existed = os.path.exists(state_path)
    if state_existed:
        try:
            with open(state_path, encoding="utf-8") as f:
                raw_state = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            raise EngineError(f"state.json の読み込みに失敗しました: {exc}") from exc
        if not isinstance(raw_state, dict) or raw_state.get("schema") != 1:
            raise EngineError("state.json の schema が不正です")
        if not isinstance(raw_state.get("area_id"), str) or not raw_state["area_id"]:
            raise EngineError("state.json の area_id が不正です")

    if area_arg is not None:
        area_dir = resolve_area_dir(area_arg)
    elif raw_state is not None:
        area_dir = resolve_area_dir(raw_state["area_id"])
    else:
        area_dir = resolve_area_dir(DEFAULT_AREA_ID)

    area, graph, pois = load_pack(area_dir)
    tz_name = area.get("timezone", "Asia/Tokyo")
    try:
        tz = ZoneInfo(tz_name)
    except Exception as exc:
        raise EngineError(f"不正なタイムゾーン指定です: {tz_name}") from exc

    if now_override is not None:
        try:
            parsed_now = datetime.fromisoformat(now_override)
        except ValueError as exc:
            raise EngineError(f"--now のISO日時が不正です: {now_override}") from exc
        now = _ensure_tz(parsed_now, tz).replace(microsecond=0)
    else:
        now = datetime.now(tz).replace(microsecond=0)

    if raw_state is not None:
        state = normalize_input_state(raw_state, area, graph, tz=tz)
        prev_until = datetime.fromisoformat(state["simulated_until"])
        if now <= prev_until:
            validate_state(state, area, graph)
            print(
                f"追いつき不要: now={now.isoformat(timespec='seconds')} "
                f"<= simulated_until={state['simulated_until']}"
            )
            return
    else:
        state = Sim.new_state(area, now.date().isoformat(), tz=tz)

    lon, lat = area["center"]
    weather = OpenMeteoWeather(
        lat=lat,
        lon=lon,
        timezone=tz_name,
        previous_weather=state.get("weather_now"),
        past_days=3,
        base_url=weather_url,
    )
    sim = Sim(area, graph, pois, weather, state)

    emitted = []
    run_until(sim, now, emitted.append, max_steps=max_steps)
    validate_state(sim.state, area, graph)
    append_events(out_dir, emitted)
    write_state_atomic(state_path, sim.state, indent=2)
    print(
        f"追いつき完了: area={area['area_id']} "
        f"simulated_until={sim.state['simulated_until']} "
        f"events={len(emitted)} status={sim.state['walker']['status']} "
        f"weather_fallback={weather.degraded}"
    )


def main():
    ap = argparse.ArgumentParser(description="歩行エンジン")
    ap.add_argument("--area", default=None,
                    help="街パックのディレクトリ（既定: state.area_id または areas/atami）")
    ap.add_argument("--state", default=None,
                    help="state.json のパス（省略時は <out>/state.json）")
    ap.add_argument("--out", required=True,
                    help="出力先ディレクトリ（state.json と logs/）")
    ap.add_argument("--simulate", default=None,
                    help="加速シミュレーション開始日 YYYY-MM-DD（省略時は実時間モード）")
    ap.add_argument("--days", type=int, default=1,
                    help="加速シミュレーション日数（--simulate 時のみ有効）")
    ap.add_argument("--tick", default="1min",
                    help="シミュレーション時計の刻み（境界駆動のため結果は不変）")
    ap.add_argument("--now", default=None,
                    help="実時間モードの現在時刻を上書き（ISO8601、検証用）")
    ap.add_argument("--max-steps", type=int, default=MAX_STEPS,
                    help=f"1サイクルあたりの最大追いつき境界数（既定: {MAX_STEPS}）")
    ap.add_argument("--weather-url", default=None,
                    help="Open-Meteo エンドポイントURLの上書き（検証用）")
    args = ap.parse_args()

    try:
        if args.max_steps < 1:
            raise EngineError("--max-steps は 1 以上を指定してください")
        if args.simulate is not None:
            if args.days < 1:
                raise EngineError("--days は 1 以上を指定してください")
            area_dir = resolve_area_dir(args.area)
            simulate(
                area_dir,
                args.simulate,
                args.days,
                args.out,
                state_path=args.state,
                max_steps=args.max_steps,
            )
        else:
            run_realtime(
                args.area,
                args.state,
                args.out,
                now_override=args.now,
                max_steps=args.max_steps,
                weather_url=args.weather_url,
            )
    except EngineError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[ERROR] 予期しない致命的エラー ({type(exc).__name__}): {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
