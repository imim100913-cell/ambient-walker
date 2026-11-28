"""徒歩グラフの読み込みと最短路（標準ライブラリのみ、設計書 §2-3 / §5）。

座標は全て [lon, lat]（§9 P3）。
最短路は heapq のダイクストラ。目的地候補の評価には単一始点の
全ノード距離（dijkstra_all）を使い、選ばれた1件だけ経路を復元する。
"""
import heapq
import json
import math


def haversine_m(a, b):
    """[lon, lat] 同士の距離（m）。"""
    r = 6371000.0
    p1 = math.radians(a[1])
    p2 = math.radians(b[1])
    dp = math.radians(b[1] - a[1])
    dl = math.radians(b[0] - a[0])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


class Graph:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.nodes = {str(k): v for k, v in data["nodes"].items()}
        self.adj = {}
        for u, nbrs in data["edges"].items():
            self.adj[str(u)] = [(str(v), float(d)) for v, d in nbrs]

    def dijkstra_all(self, source):
        """source から全ノードへの (距離 dict, 親 dict) を返す。"""
        dist = {source: 0.0}
        parent = {source: None}
        pq = [(0.0, source)]
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, float("inf")):
                continue
            for v, w in self.adj.get(u, []):
                nd = d + w
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    parent[v] = u
                    heapq.heappush(pq, (nd, v))
        return dist, parent

    def path_to(self, parent, target):
        """親 dict から target までのノード列を復元する。"""
        path = []
        cur = target
        while cur is not None:
            path.append(cur)
            cur = parent.get(cur)
        path.reverse()
        return path

    def route_coords(self, node_path):
        return [self.nodes[n] for n in node_path]


def resample_route(coords, max_points=100):
    """経路座標列を累積距離基準で等間隔リサンプルする（§9 P2/P4）。

    先頭と末尾は必ず含む。点数は max_points 以下。
    """
    if len(coords) <= 2:
        return [list(c) for c in coords]
    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + haversine_m(coords[i - 1], coords[i]))
    total = cum[-1]
    if total <= 0:
        return [list(coords[0]), list(coords[-1])]
    n = min(max_points, max(2, int(total // 25) + 1))
    step = total / (n - 1)
    out = []
    j = 0
    for k in range(n):
        target = step * k
        while j < len(cum) - 2 and cum[j + 1] < target:
            j += 1
        seg_len = cum[j + 1] - cum[j]
        frac = 0.0 if seg_len <= 0 else (target - cum[j]) / seg_len
        lon = coords[j][0] + (coords[j + 1][0] - coords[j][0]) * frac
        lat = coords[j][1] + (coords[j + 1][1] - coords[j][1]) * frac
        out.append([round(lon, 6), round(lat, 6)])
    out[0] = list(coords[0])
    out[-1] = list(coords[-1])
    return out
