"""状態遷移と行動決定ルール（設計書 §5）。

- 追いつきループの境界条件は `next_boundary <= now`（§9 P4、未来の先出し禁止）。
- 乱数は「日付＋連番」シードで決定的（§5-1）。draw のたびに
  Random(f"{area_id}:{day}:{seq}") を作り、seq を進める。
- 移動所要時間は 距離÷速度。速度はレグごとに 3.5〜4.5 km/h から引き、
  秒単位の丸めで実効速度が範囲を出ないようクランプする（verify_log b 対策）。
- 行動の判断は全てコード側のルール。LLM は判断しない（§5-2）。
"""
import math
import random
from datetime import datetime, timedelta

from graph import resample_route
from verbalize import label_for

# 種別ごとの「らしい時間帯」(open_hour, close_hour)。opening_hours は使わない（§5-2）
KIND_HOURS = {
    "cafe": (7, 20), "restaurant": (10, 21), "fast_food": (8, 22),
    "bakery": (7, 18), "bookstore": (9, 20), "convenience_store": (0, 24),
    "supermarket": (8, 21), "vending_machine": (0, 24), "bench": (6, 19),
    "park": (6, 19), "shrine": (6, 18), "temple": (6, 18),
    "library": (9, 18), "post_office": (9, 17), "pharmacy": (8, 20),
    "station": (5, 24), "viewpoint": (6, 19), "harbor": (6, 20),
    "beach": (6, 19), "shop": (9, 19),
}
# 滞在時間（分）の範囲
STAY_MINUTES = {
    "cafe": (35, 75), "restaurant": (40, 70), "fast_food": (25, 45),
    "bakery": (5, 15), "bookstore": (20, 50), "convenience_store": (5, 12),
    "supermarket": (15, 35), "vending_machine": (2, 5), "bench": (10, 35),
    "park": (25, 80), "shrine": (10, 25), "temple": (10, 25),
    "library": (30, 90), "post_office": (5, 15), "pharmacy": (5, 15),
    "station": (5, 15), "viewpoint": (10, 25), "harbor": (10, 30),
    "beach": (15, 40), "shop": (10, 30),
}
OUTDOOR_KINDS = {"bench", "park", "viewpoint", "beach", "harbor", "vending_machine"}
INDOOR_KINDS = {"cafe", "restaurant", "fast_food", "bookstore", "library",
                "shop", "convenience_store", "supermarket", "post_office",
                "pharmacy", "station"}


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _parse(s):
    return datetime.fromisoformat(s)


class Sim:
    def __init__(self, area, graph, pois, weather, state):
        self.area = area
        self.graph = graph
        self.pois = pois
        self.weather = weather
        self.state = state
        self.home_node = str(area["home_node"])

    # ---------- 初期状態 ----------
    @classmethod
    def new_state(cls, area, start_date, tz=None):
        base_dt = datetime.fromisoformat(f"{start_date}T00:00:00")
        if tz is not None:
            base_dt = base_dt.replace(tzinfo=tz)
        init_ts = _iso(base_dt)
        st = {
            "schema": 1,
            "area_id": area["area_id"],
            "updated_at": init_ts,
            "simulated_until": init_ts,
            "rng": {"day": start_date, "seq": 0},
            "day": start_date,
            "outings_today": 0,
            "visited_today": [],
            "walker": {
                "status": "sleeping",
                "node_id": str(area["home_node"]),
                "place_label": label_for("home"),
                "place_kind": "home",
                "boundary_at": None,
                "stay_until": None,
                "home_next": None,
                "leg": None,
            },
            "weather_now": None,
            "totals": {"distance_m_today": 0.0, "distance_m_all": 0.0},
            "last_gap": None,
        }
        sim = cls.__new__(cls)
        sim.area = area
        sim.state = st
        wake = base_dt.replace(hour=6, minute=5, second=0) + timedelta(
            minutes=sim._randint(0, 50))
        st["walker"]["boundary_at"] = _iso(wake)
        return st

    # ---------- 決定的乱数 ----------
    def _draw(self):
        rng = self.state["rng"]
        r = random.Random(f"{self.area['area_id']}:{rng['day']}:{rng['seq']}")
        rng["seq"] += 1
        return r

    def _random(self):
        return self._draw().random()

    def _uniform(self, a, b):
        return a + (b - a) * self._random()

    def _randint(self, a, b):
        return self._draw().randint(a, b)

    # ---------- 境界 ----------
    def next_boundary(self):
        b = self.state["walker"]["boundary_at"]
        return _parse(b) if b else None

    def _rollover_if_needed(self, boundary_dt):
        day = boundary_dt.date().isoformat()
        if day != self.state["day"]:
            self.state["day"] = day
            self.state["rng"]["day"] = day
            self.state["outings_today"] = 0
            self.state["visited_today"] = []
            self.state["totals"]["distance_m_today"] = 0.0

    # ---------- メイン遷移 ----------
    def advance(self):
        """次の境界を発火させ、イベント dict（text なし）を返す。"""
        w = self.state["walker"]
        now = _parse(w["boundary_at"])
        self._rollover_if_needed(now)
        status = w["status"]
        if status == "sleeping":
            ev = self._fire_wake(now)
        elif status == "home":
            if w["home_next"] == "sleep":
                ev = self._fire_sleep(now)
            else:
                ev = self._fire_home_depart(now)
        elif status == "staying":
            ev = self._fire_stay_end(now)
        elif status == "moving":
            ev = self._fire_arrive(now)
        else:
            raise ValueError(f"unknown status: {status}")
        w["stay_until"] = w["boundary_at"] if w["status"] == "staying" else None
        self.state["simulated_until"] = _iso(now)
        return ev

    def _fire_wake(self, now):
        w = self.state["walker"]
        w["status"] = "home"
        w["home_next"] = "depart"
        w["stay_until"] = None
        w["boundary_at"] = _iso(now + timedelta(minutes=self._randint(20, 70)))
        return {"ts": _iso(now), "type": "wake"}

    def _fire_sleep(self, now):
        w = self.state["walker"]
        w["status"] = "sleeping"
        w["home_next"] = None
        w["stay_until"] = None
        tomorrow = (now + timedelta(days=1)).date().isoformat()
        wake_base = datetime.fromisoformat(f"{tomorrow}T06:05:00")
        if now.tzinfo is not None:
            wake_base = wake_base.replace(tzinfo=now.tzinfo)
        wake = wake_base + timedelta(minutes=self._randint(0, 50))
        w["boundary_at"] = _iso(wake)
        return {"ts": _iso(now), "type": "sleep"}

    def _sleep_boundary(self, now):
        base = now.replace(hour=22, minute=35, second=0, microsecond=0)
        cand = base + timedelta(minutes=self._randint(0, 45))
        if cand <= now:
            cand = now + timedelta(minutes=self._randint(10, 30))
        return cand

    def _enter_home(self, now):
        """帰宅後の次境界を決める。"""
        w = self.state["walker"]
        if now.hour >= 20:
            w["home_next"] = "sleep"
            w["boundary_at"] = _iso(self._sleep_boundary(now))
            return
        idle_end = now + timedelta(minutes=self._randint(30, 120))
        if idle_end.hour >= 20 or (idle_end.hour == 19 and idle_end.minute >= 45):
            w["home_next"] = "sleep"
            w["boundary_at"] = _iso(self._sleep_boundary(now))
        else:
            w["home_next"] = "depart"
            w["boundary_at"] = _iso(idle_end)

    def _fire_home_depart(self, now):
        if now.hour >= 20:
            return self._fire_sleep(now)
        leg = self._plan_outing(now)
        if leg is None:
            return self._fire_sleep(now)
        return leg

    def _fire_stay_end(self, now):
        if self._decide_go_home(now):
            return self._plan_leg_home(now)
        leg = self._plan_outing(now)
        if leg is None:
            return self._plan_leg_home(now)
        return leg

    def _fire_arrive(self, now):
        w = self.state["walker"]
        leg = w["leg"]
        w["node_id"] = leg["to_node"]
        w["leg"] = None
        if leg["to_kind"] == "home":
            w["place_label"] = label_for("home")
            w["place_kind"] = "home"
            w["status"] = "home"
            w["stay_until"] = None
            self._enter_home(now)
            return {"ts": _iso(now), "type": "home", "place": label_for("home")}
        kind = leg["to_kind"]
        w["place_label"] = leg["to_label"]
        w["place_kind"] = kind
        w["status"] = "staying"
        lo, hi = STAY_MINUTES.get(kind, (10, 30))
        stay = self._uniform(lo, hi)
        wt = self.weather.weather_at(now)
        if wt["precip_mm"] > 0 and kind in INDOOR_KINDS:
            stay *= 1.3  # 雨の日は屋内で長く（§5-2）
        w["boundary_at"] = _iso(now + timedelta(minutes=stay))
        w["stay_until"] = w["boundary_at"]
        return {"ts": _iso(now), "type": "arrive", "place": leg["to_label"]}

    # ---------- 行動決定 ----------
    def _decide_go_home(self, now):
        if now.hour >= 20 or self.state["outings_today"] >= 6:
            return True
        p = 0.22 + 0.09 * max(0, self.state["outings_today"] - 2)
        if now.hour >= 16:
            p += 0.15
        if now.hour >= 18:
            p += 0.30
        return self._random() < p

    def _plan_outing(self, now):
        w = self.state["walker"]
        wt = self.weather.weather_at(now)
        raining = wt["precip_mm"] > 0
        clear = wt["code"] <= 1
        dist, parent = self.graph.dijkstra_all(w["node_id"])
        candidates = []
        for poi in self.pois:
            if poi["node_id"] == w["node_id"]:
                continue
            d = dist.get(poi["node_id"])
            if d is None or d < 30 or d > 1750:
                continue
            kind = poi["kind"]
            open_h, close_h = KIND_HOURS.get(kind, (6, 22))
            eta = now + timedelta(seconds=d / 1.1)
            if not (open_h <= eta.hour < close_h):
                continue
            if raining and d > 900:
                continue
            weight = 1.0
            if raining:
                weight *= 3.0 if kind in INDOOR_KINDS else 0.15
            if clear:
                weight *= 1.0 + d / 2500.0  # 快晴は遠出寄り（§5-2）
            h = now.hour
            if kind in ("restaurant", "fast_food") and (11 <= h < 13 or 17 <= h < 20):
                weight *= 2.2
            if kind == "cafe" and 6 <= h < 10:
                weight *= 1.8
            if kind == "bakery" and 6 <= h < 10:
                weight *= 1.6
            if kind == "vending_machine":
                weight *= 0.5
            if poi["id"] in self.state["visited_today"]:
                weight *= 0.3
            candidates.append((poi, d, weight))
        if not candidates:
            return None
        total_w = sum(c[2] for c in candidates)
        pick = self._random() * total_w
        chosen = candidates[-1]
        acc = 0.0
        for c in candidates:
            acc += c[2]
            if pick <= acc:
                chosen = c
                break
        poi, d, _ = chosen
        path = self.graph.path_to(parent, poi["node_id"])
        self.state["outings_today"] += 1
        self.state["visited_today"].append(poi["id"])
        return self._make_leg(now, poi["node_id"], poi["kind"],
                              label_for(poi["kind"]), d, path)

    def _plan_leg_home(self, now):
        w = self.state["walker"]
        if str(w["node_id"]) == self.home_node:
            w["place_label"] = label_for("home")
            w["place_kind"] = "home"
            w["status"] = "home"
            w["stay_until"] = None
            w["leg"] = None
            self._enter_home(now)
            return {"ts": _iso(now), "type": "home", "place": label_for("home")}
        dist, parent = self.graph.dijkstra_all(w["node_id"])
        d = dist.get(self.home_node)
        if d is None:
            return None
        path = self.graph.path_to(parent, self.home_node)
        return self._make_leg(now, self.home_node, "home",
                              label_for("home"), d, path)

    def _make_leg(self, now, to_node, to_kind, to_label, dist_m, path):
        w = self.state["walker"]
        speed_kmh = self._uniform(3.5, 4.5)
        v = speed_kmh / 3.6
        lo = dist_m / (4.5 / 3.6)
        hi = dist_m / (3.5 / 3.6)
        dur_s = int(round(dist_m / v))
        dur_s = max(dur_s, math.ceil(lo))
        dur_s = min(dur_s, math.floor(hi))
        dur_s = max(dur_s, 1)
        arrive = now + timedelta(seconds=dur_s)
        coords = self.graph.route_coords(path)
        route = resample_route(coords, max_points=100)
        leg = {
            "from_label": w["place_label"],
            "to_label": to_label,
            "to_kind": to_kind,
            "to_node": to_node,
            "depart_at": _iso(now),
            "arrive_at": _iso(arrive),
            "distance_m": round(dist_m, 1),
            "route": route,
            "speed_kmh": round(speed_kmh, 3),
        }
        w["leg"] = leg
        w["status"] = "moving"
        w["stay_until"] = None
        w["boundary_at"] = _iso(arrive)
        self.state["totals"]["distance_m_today"] += leg["distance_m"]
        self.state["totals"]["distance_m_all"] += leg["distance_m"]
        return {
            "ts": _iso(now), "type": "depart",
            "from": leg["from_label"], "to": to_label,
            "distance_m": leg["distance_m"],
            "weather": self.weather.weather_at(now),
            "route": route,
        }

    def make_gap(self, now):
        """追いつき上限到達時の gap イベント（空白を捏造しない、§5-1）。

        現在位置は最後に確定した場所のまま維持し、未完了の移動レグがあれば破棄して、
        次回は現在時刻以降から再開できるよう boundary_at を整合させる。
        """
        from_ts = self.state["simulated_until"]
        w = self.state["walker"]
        if w.get("leg") is not None:
            unwalked = float(w["leg"].get("distance_m", 0.0))
            self.state["totals"]["distance_m_today"] = max(
                0.0, self.state["totals"]["distance_m_today"] - unwalked
            )
            self.state["totals"]["distance_m_all"] = max(
                0.0, self.state["totals"]["distance_m_all"] - unwalked
            )
            w["leg"] = None
        self._rollover_if_needed(now)
        if w.get("place_kind") == "home" or str(w["node_id"]) == self.home_node:
            w["node_id"] = self.home_node
            w["place_kind"] = "home"
            w["place_label"] = label_for("home")
            if now.hour < 6:
                w["status"] = "sleeping"
                w["home_next"] = None
                wake_base = now.replace(hour=6, minute=5, second=0, microsecond=0)
                w["boundary_at"] = _iso(
                    wake_base + timedelta(minutes=self._randint(0, 50))
                )
            elif now.hour >= 23:
                w["status"] = "sleeping"
                w["home_next"] = None
                tomorrow = (now + timedelta(days=1)).date().isoformat()
                wake_base = datetime.fromisoformat(f"{tomorrow}T06:05:00")
                if now.tzinfo is not None:
                    wake_base = wake_base.replace(tzinfo=now.tzinfo)
                w["boundary_at"] = _iso(
                    wake_base + timedelta(minutes=self._randint(0, 50))
                )
            else:
                w["status"] = "home"
                self._enter_home(now)
        else:
            w["status"] = "staying"
            w["home_next"] = None
            if now.hour < 6:
                resume_base = now.replace(hour=6, minute=5, second=0, microsecond=0)
                w["boundary_at"] = _iso(
                    resume_base + timedelta(minutes=self._randint(0, 20))
                )
            elif now.hour >= 20:
                cand = now + timedelta(minutes=self._randint(5, 15))
                day_cap = now.replace(hour=23, minute=59, second=0, microsecond=0)
                if cand > day_cap:
                    cand = day_cap if day_cap > now else now + timedelta(seconds=60)
                w["boundary_at"] = _iso(cand)
            else:
                lo, hi = STAY_MINUTES.get(w["place_kind"], (10, 30))
                stay = self._uniform(lo, hi)
                w["boundary_at"] = _iso(now + timedelta(minutes=stay))
        w["stay_until"] = w["boundary_at"] if w["status"] == "staying" else None
        self.state["simulated_until"] = _iso(now)
        ev = {"ts": _iso(now), "type": "gap", "from_ts": from_ts}
        self.state["last_gap"] = {"from": from_ts, "to": _iso(now)}
        return ev
