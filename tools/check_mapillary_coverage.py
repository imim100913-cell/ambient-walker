#!/usr/bin/env python3
"""Check Mapillary real-photo coverage along the Atami test-run route.

Gate 1 of design-v2.md (ambient-walker): after the Atami area pack, verify
on a real route whether Mapillary images can be picked up without gaps,
and how old / which direction they are. Uses the Image Radius Search
endpoint (API v4, added 2026-04-02):

  GET https://graph.mapillary.com/images
      ?access_token=MLY|...&lat=<lat>&lng=<lng>&radius=50&limit=1
      &fields=id,geometry,captured_at,compass_angle,is_pano,sequence_id

"Best" = combination of proximity, recency, 360 preference. Radius max
is 50 m; bbox search is NOT used (bbox must be < 0.01 deg square).

Usage:
  MAPILLARY_TOKEN='MLY|...' python3 check_mapillary_coverage.py [--dry-run]
  MAPILLARY_TOKEN='MLY|...' python3 check_mapillary_coverage.py [--out PATH]

- Token is read only from the MAPILLARY_TOKEN environment variable.
  It is never printed (only the first 8 chars in a masked form) and never
  written to any output file.
- --dry-run lists how many route points would be sampled, no API calls.
- Output: JSON report (default
  runs/atami-test1/mapillary-coverage.json) + one-line summary on stdout.
- Search-API rate limit is 10,000/min per app; sampling ~every 150 m
  along the day's routes stays far below it.
"""
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
LOG = BASE / "runs" / "atami-test1" / "logs" / "2026-11-28.jsonl"
DEFAULT_OUT = BASE / "runs" / "atami-test1" / "mapillary-coverage.json"
API = "https://graph.mapillary.com/images"
SAMPLE_EVERY_M = 150
RADIUS_M = 50


def haversine_m(a, b):
    # a, b are [lon, lat] in degrees
    r = 6371000.0
    dlat = math.radians(b[1] - a[1])
    dlon = math.radians(b[0] - a[0])
    la1 = math.radians(a[1])
    la2 = math.radians(b[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlon / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def load_route_points():
    """Collect sampled [lon, lat] points along every 'depart' leg's route."""
    legs = []  # (leg_index, from, to, [sampled points])
    with open(LOG, encoding="utf-8") as f:
        events = [json.loads(line) for line in f if line.strip()]
    leg_no = 0
    for ev in events:
        route = ev.get("route")
        if ev.get("type") != "depart" or not route:
            continue
        leg_no += 1
        sampled = [route[0]]
        acc = 0.0
        for prev, cur in zip(route, route[1:]):
            acc += haversine_m(prev, cur)
            if acc >= SAMPLE_EVERY_M:
                sampled.append(cur)
                acc = 0.0
        if sampled[-1] != route[-1]:
            sampled.append(route[-1])
        legs.append({"leg": leg_no, "from": ev.get("from"), "to": ev.get("to"),
                     "distance_m": ev.get("distance_m"), "points": sampled})
    return legs


def query(token, lon, lat):
    params = {
        "access_token": token,
        "lat": lat,
        "lng": lon,
        "radius": RADIUS_M,
        "limit": 1,
        "fields": "id,geometry,captured_at,compass_angle,is_pano,sequence_id",
    }
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "ambient-walker-coverage-check/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def main():
    dry_run = "--dry-run" in sys.argv
    out = DEFAULT_OUT
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1])
    token = os.environ.get("MAPILLARY_TOKEN", "").strip()
    if not dry_run and not token:
        print("MAPILLARY_TOKEN is not set. Export it first:\n"
              "  export MAPILLARY_TOKEN='MLY|...'\n"
              "Get a client token (read scope only) at "
              "https://www.mapillary.com/dashboard/developers "
              "-> Register an application -> copy the Client Token.",
              file=sys.stderr)
        return 2
    if not LOG.exists():
        print(f"Route log not found: {LOG}", file=sys.stderr)
        return 2

    legs = load_route_points()
    total_points = sum(len(l["points"]) for l in legs)
    if dry_run:
        print(f"Dry run: {len(legs)} legs, {total_points} sampled points "
              f"(every ~{SAMPLE_EVERY_M} m, radius {RADIUS_M} m). No API calls made.")
        for leg in legs:
            print(f"  leg {leg['leg']}: {leg['from']} -> {leg['to']}: "
                  f"{len(leg['points'])} points")
        return 0

    print(f"Token: {token[:8]}... (masked, {len(token)} chars)")
    results = []
    for leg in legs:
        for lon, lat in leg["points"]:
            try:
                data = query(token, lon, lat)
            except Exception as e:  # noqa: BLE001 - report per-point, keep going
                results.append({"leg": leg["leg"], "lon": lon, "lat": lat,
                                "covered": None, "error": str(e)})
                continue
            items = data.get("data", [])
            if items:
                img = items[0]
                geom = img.get("geometry", {}).get("coordinates", [None, None])
                dist = haversine_m([lon, lat], geom) if geom[0] is not None else None
                results.append({
                    "leg": leg["leg"], "lon": lon, "lat": lat, "covered": True,
                    "image_id": img.get("id"),
                    "distance_m": round(dist, 1) if dist is not None else None,
                    "captured_at": img.get("captured_at"),
                    "captured_at_iso": (datetime.fromtimestamp(img["captured_at"] / 1000,
                                       tz=timezone.utc).isoformat()
                                        if img.get("captured_at") else None),
                    "compass_angle": img.get("compass_angle"),
                    "is_pano": img.get("is_pano"),
                    "sequence_id": img.get("sequence_id"),
                })
            else:
                results.append({"leg": leg["leg"], "lon": lon, "lat": lat,
                                "covered": False})
            time.sleep(0.05)

    covered = [r for r in results if r.get("covered") is True]
    uncovered = [r for r in results if r.get("covered") is False]
    errors = [r for r in results if r.get("covered") is None]
    caps = [r["captured_at"] for r in covered if r.get("captured_at")]
    # Longest run of consecutive uncovered sampled points (approx gap length)
    longest_gap = cur = 0
    for r in results:
        cur = cur + 1 if r.get("covered") is False else 0
        longest_gap = max(longest_gap, cur)
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "area": "atami",
        "log": str(LOG),
        "sample_every_m": SAMPLE_EVERY_M,
        "radius_m": RADIUS_M,
        "legs": len(legs),
        "points": len(results),
        "covered": len(covered),
        "uncovered": len(uncovered),
        "errors": len(errors),
        "coverage_pct": round(100 * len(covered) / len(results), 1) if results else None,
        "oldest_capture": (datetime.fromtimestamp(min(caps) / 1000, tz=timezone.utc).isoformat()
                           if caps else None),
        "newest_capture": (datetime.fromtimestamp(max(caps) / 1000, tz=timezone.utc).isoformat()
                           if caps else None),
        "pano_share_pct": (round(100 * sum(1 for r in covered if r.get("is_pano"))
                                 / len(covered), 1) if covered else None),
        "longest_uncovered_run_points": longest_gap,
        "longest_uncovered_run_m": longest_gap * SAMPLE_EVERY_M,
        "per_leg": [
            {"leg": leg["leg"], "from": leg["from"], "to": leg["to"],
             "points": len(leg["points"]),
             "covered": sum(1 for r in results
                            if r["leg"] == leg["leg"] and r.get("covered") is True)}
            for leg in legs
        ],
        "results": results,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"Coverage: {report['covered']}/{report['points']} points "
          f"({report['coverage_pct']}%), uncovered {report['uncovered']}, "
          f"errors {report['errors']}.")
    print(f"Captures: {report['oldest_capture']} .. {report['newest_capture']}; "
          f"pano {report['pano_share_pct']}%; "
          f"longest uncovered run ~{report['longest_uncovered_run_m']} m.")
    print(f"Report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
