#!/usr/bin/env python3
"""街パック生成ツール（設計書 v2 §7 ステップ1 / §9 P4）。

OpenStreetMap から対象エリアの道路・POI を取得し、匿名化した街パックを
areas/<area_id>/ に生成する。

データ取得について: 設計書は Overpass API を想定しているが、本実行環境では
Overpass の全エンドポイント（本家・ミラー）への接続がタイムアウトするため、
同一データの別経路である OSM API 0.6 の map 呼び出し（bbox 取得）を使う。
取得後の処理は同一で、エリア定義→パック生成という入出力は変わらない。

工程（P4 必須）:
  1. 歩行不可リンクの除外（高速道路・access=private・foot=no 等）
  2. home_node を含む最大連結成分だけを残す（孤立島の除去）
  3. POI のスナップは残ったノードに対してのみ行う
  4. POI の name は一切読まない（種別タグと座標のみを保存）

座標は全て [lon, lat]（GeoJSON 準拠、§9 P3）。
標準ライブラリのみ。
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

OSM_API = "https://api.openstreetmap.org/api/0.6/map"
USER_AGENT = "ambient-walker-build/0.1 (personal project)"

# 歩行不可とみなす highway 値
EXCLUDED_HIGHWAY = {"motorway", "motorway_link", "construction"}
# 歩行不可とみなすタグ値
BAD_ACCESS = {"private", "no"}
BAD_FOOT = {"no", "private", "use_sidepath"}


# POI 種別への写像。ここに無い種別は落とす（辞書を閉じるため）。
# engine/verbalize.py の KIND_LABELS とキーを一致させること。
def poi_kind(tags):
    amenity = tags.get("amenity")
    shop = tags.get("shop")
    leisure = tags.get("leisure")
    tourism = tags.get("tourism")
    if tags.get("railway") == "station":
        return "station"
    if tags.get("natural") == "beach":
        return "beach"
    if leisure == "park":
        return "park"
    if amenity == "bench":
        return "bench"
    if amenity == "cafe":
        return "cafe"
    if amenity == "restaurant":
        return "restaurant"
    if amenity == "fast_food":
        return "fast_food"
    if amenity == "vending_machine":
        return "vending_machine"
    if amenity == "library":
        return "library"
    if amenity == "post_office":
        return "post_office"
    if amenity == "pharmacy":
        return "pharmacy"
    if amenity == "place_of_worship":
        religion = tags.get("religion")
        if religion == "shinto":
            return "shrine"
        if religion == "buddhist":
            return "temple"
        return None  # 判別できない宗教施設は落とす
    if tourism == "viewpoint":
        return "viewpoint"
    if shop == "bakery":
        return "bakery"
    if shop == "books":
        return "bookstore"
    if shop == "convenience":
        return "convenience_store"
    if shop == "supermarket":
        return "supermarket"
    if shop:
        return "shop"
    return None


def haversine_m(lon1, lat1, lon2, lat2):
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def fetch_osm_elements(bbox):
    """OSM API 0.6 map 呼び出しで bbox 内の要素を取得し、正規化して返す。

    戻り値: (node_elements, way_elements)
      node_elements: [{"id", "lat", "lon", "tags"}]
      way_elements:  [{"id", "nodes": [id...], "geometry": [{"lon","lat"}...], "tags"}]
    """
    url = (f"{OSM_API}?bbox={bbox[0]:.6f},{bbox[1]:.6f},"
           f"{bbox[2]:.6f},{bbox[3]:.6f}")
    last_err = None
    for attempt in range(3):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                xml_text = resp.read().decode("utf-8")
            break
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = e
            print(f"  OSM API 失敗（試行{attempt + 1}）: {e}", file=sys.stderr)
            time.sleep(5)
    else:
        raise SystemExit(f"OSM API から取得できませんでした: {last_err}")

    root = ET.fromstring(xml_text)
    coords = {}
    node_elements = []
    for el in root.iter("node"):
        nid = int(el.get("id"))
        lat, lon = float(el.get("lat")), float(el.get("lon"))
        coords[nid] = (lon, lat)
        tags = {t.get("k"): t.get("v") for t in el.iter("tag")}
        node_elements.append({"id": nid, "lat": lat, "lon": lon, "tags": tags})
    way_elements = []
    for el in root.iter("way"):
        tags = {t.get("k"): t.get("v") for t in el.iter("tag")}
        node_ids = [int(nd.get("ref")) for nd in el.iter("nd")]
        geometry = [{"lon": coords[n][0], "lat": coords[n][1]}
                    for n in node_ids if n in coords]
        if len(geometry) != len(node_ids):
            continue  # 座標が欠けた way は使わない
        way_elements.append({"id": int(el.get("id")), "nodes": node_ids,
                             "geometry": geometry, "tags": tags})
    return node_elements, way_elements


def is_walkable_way(tags):
    hw = tags.get("highway")
    if not hw or hw in EXCLUDED_HIGHWAY:
        return False
    if tags.get("access") in BAD_ACCESS:
        return False
    if tags.get("foot") in BAD_FOOT:
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description="街パック生成")
    ap.add_argument("--area-id", required=True)
    ap.add_argument("--center", required=True,
                    help="[lon,lat] 形式。例: 139.1320,35.1410")
    ap.add_argument("--radius", type=int, default=1600)
    ap.add_argument("--display-name", default="")
    ap.add_argument("--out", default=None,
                    help="出力先ルート（既定: リポジトリ直下の areas/）")
    args = ap.parse_args()

    lon_s, lat_s = args.center.split(",")
    center_lon, center_lat = float(lon_s), float(lat_s)
    radius = args.radius

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_root = args.out or os.path.join(repo_root, "areas")
    pack_dir = os.path.join(out_root, args.area_id)
    os.makedirs(pack_dir, exist_ok=True)

    # --- bbox（中心±半径の正方形。map_meta の正本でもある） ---
    dlat = radius / 111320.0
    dlon = radius / (111320.0 * math.cos(math.radians(center_lat)))
    bbox = [center_lon - dlon, center_lat - dlat,
            center_lon + dlon, center_lat + dlat]

    def within_radius(lon, lat, margin=0):
        return haversine_m(center_lon, center_lat, lon, lat) <= radius + margin

    print(f"OSM API へ問い合わせ中（中心 {center_lon},{center_lat} 半径 {radius}m）...")
    node_elements, way_elements = fetch_osm_elements(bbox)
    print(f"  要素数: ノード {len(node_elements)} / way {len(way_elements)}")

    # --- 道路グラフ構築（半径内のノードのみ） ---
    nodes = {}   # osm node id (int) -> [lon, lat]
    edges = {}   # osm node id -> {neighbor id: dist_m}
    def add_edge(a, b, d):
        for u, v in ((a, b), (b, a)):
            slot = edges.setdefault(u, {})
            if v not in slot or d < slot[v]:
                slot[v] = d

    n_ways_total = 0
    n_ways_kept = 0
    for el in way_elements:
        tags = el["tags"]
        if "highway" not in tags:
            continue
        n_ways_total += 1
        if not is_walkable_way(tags):
            continue
        geom = el["geometry"]
        node_ids = el["nodes"]
        if len(geom) < 2:
            continue
        kept_idx = [i for i, g in enumerate(geom)
                    if within_radius(g["lon"], g["lat"])]
        if not kept_idx:
            continue
        n_ways_kept += 1
        for i in kept_idx:
            nodes[node_ids[i]] = [geom[i]["lon"], geom[i]["lat"]]
        for i in range(len(geom) - 1):
            if i not in kept_idx or (i + 1) not in kept_idx:
                continue
            a, b = node_ids[i], node_ids[i + 1]
            ga, gb = geom[i], geom[i + 1]
            d = haversine_m(ga["lon"], ga["lat"], gb["lon"], gb["lat"])
            if d > 0:
                add_edge(a, b, d)
    print(f"  道路 way: 全 {n_ways_total} / 歩行可 {n_ways_kept}、ノード {len(nodes)}")

    # --- 最大連結成分だけを残し、その中で中心最寄りを home_node とする ---
    seen = set()
    components = []
    for start in list(edges.keys()):
        if start in seen:
            continue
        comp = set()
        stack = [start]
        seen.add(start)
        while stack:
            u = stack.pop()
            comp.add(u)
            for v in edges.get(u, {}):
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        components.append(comp)
    if not components:
        raise SystemExit("歩行可能グラフが空です")
    main_comp = max(components, key=len)
    home_node = min(main_comp,
                    key=lambda n: haversine_m(center_lon, center_lat,
                                              nodes[n][0], nodes[n][1]))
    print(f"  連結成分: {len(components)} 個、最大成分ノード数 {len(main_comp)}"
          f"（全ノードの {100.0 * len(main_comp) / max(1, len(nodes)):.1f}%）")
    nodes = {n: c for n, c in nodes.items() if n in main_comp}
    edges = {u: {v: d for v, d in nbrs.items() if v in main_comp}
             for u, nbrs in edges.items() if u in main_comp}

    # --- POI 抽出（name は読まない）→ 残ったノードへスナップ ---
    node_list = list(nodes.items())
    def nearest_node(lon, lat):
        best, best_d = None, None
        for nid, (nlon, nlat) in node_list:
            d = haversine_m(lon, lat, nlon, nlat)
            if best_d is None or d < best_d:
                best, best_d = nid, d
        return best

    poi_candidates = []  # (poi_id, lon, lat, kind)
    for el in node_elements:
        kind = poi_kind(el["tags"])
        if kind is None:
            continue
        if not within_radius(el["lon"], el["lat"]):
            continue
        poi_candidates.append((f"n{el['id']}", el["lon"], el["lat"], kind))
    for el in way_elements:
        tags = el["tags"]
        if "highway" in tags:
            continue  # 道路 way は POI にしない
        kind = poi_kind(tags)
        if kind is None:
            continue
        geom = el["geometry"]
        if not geom:
            continue
        plon = sum(g["lon"] for g in geom) / len(geom)
        plat = sum(g["lat"] for g in geom) / len(geom)
        if not within_radius(plon, plat):
            continue
        poi_candidates.append((f"w{el['id']}", plon, plat, kind))

    pois = []
    seen_poi_keys = set()
    for poi_id, plon, plat, kind in poi_candidates:
        snap = nearest_node(plon, plat)
        if snap is None:
            continue
        key = (snap, kind)
        if key in seen_poi_keys:
            continue
        seen_poi_keys.add(key)
        pois.append({"id": poi_id, "node_id": str(snap),
                     "coord": [round(plon, 6), round(plat, 6)], "kind": kind})
    pois.sort(key=lambda p: p["id"])
    print(f"  POI: {len(pois)} 件")

    # --- map_meta ---
    svg_w = svg_h = 1200
    map_meta = {
        "area_id": args.area_id,
        "bbox": [round(v, 6) for v in bbox],
        "projection": "linear_cos",
        "svg": {"width": svg_w, "height": svg_h},
        "center": [center_lon, center_lat],
    }

    # 投影（linear_cos）: x = W/2 + (lon-c_lon)*cos(c_lat)*scale
    #                     y = H/2 - (lat-c_lat)*scale
    cos_lat = math.cos(math.radians(center_lat))
    scale = min(svg_w / ((bbox[2] - bbox[0]) * cos_lat),
                svg_h / (bbox[3] - bbox[1]))
    def project(lon, lat):
        x = svg_w / 2 + (lon - center_lon) * cos_lat * scale
        y = svg_h / 2 - (lat - center_lat) * scale
        return x, y

    # --- roads.svg ---
    seg = []
    drawn = set()
    for u, nbrs in edges.items():
        for v in nbrs:
            key = (min(u, v), max(u, v))
            if key in drawn:
                continue
            drawn.add(key)
            x1, y1 = project(*nodes[u])
            x2, y2 = project(*nodes[v])
            seg.append(f"M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}">\n'
        f'<path d="{"".join(seg)}" stroke="#888" stroke-width="1.5" fill="none"/>\n'
        f'</svg>\n'
    )

    # --- 出力 ---
    graph = {
        "nodes": {str(n): [round(c[0], 6), round(c[1], 6)]
                  for n, c in sorted(nodes.items())},
        "edges": {str(u): [[v, round(d, 1)] for v, d in sorted(nbrs.items())]
                  for u, nbrs in sorted(edges.items())},
    }
    area = {
        "area_id": args.area_id,
        "display_name": args.display_name or args.area_id,
        "center": [center_lon, center_lat],
        "radius_m": radius,
        "home_node": str(home_node),
        "timezone": "Asia/Tokyo",
    }
    with open(os.path.join(pack_dir, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False)
    with open(os.path.join(pack_dir, "poi.json"), "w", encoding="utf-8") as f:
        json.dump({"pois": pois}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(pack_dir, "map_meta.json"), "w", encoding="utf-8") as f:
        json.dump(map_meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(pack_dir, "area.json"), "w", encoding="utf-8") as f:
        json.dump(area, f, ensure_ascii=False, indent=1)
    with open(os.path.join(pack_dir, "roads.svg"), "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"パックを生成しました: {pack_dir}")
    print(f"  ノード {len(nodes)} / エッジ {sum(len(v) for v in edges.values()) // 2}"
          f" / POI {len(pois)} / home_node {home_node}")


if __name__ == "__main__":
    main()
