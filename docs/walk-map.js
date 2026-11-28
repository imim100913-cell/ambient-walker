const svgNamespace = "http://www.w3.org/2000/svg";
const poiLabels = {
  cafe: "喫茶店",
  restaurant: "食堂",
  fast_food: "ファストフード店",
  bakery: "パン屋",
  bookstore: "本屋",
  convenience_store: "コンビニ",
  supermarket: "スーパー",
  vending_machine: "自販機",
  bench: "ベンチ",
  park: "公園",
  shrine: "神社",
  temple: "寺",
  library: "図書館",
  post_office: "郵便局",
  pharmacy: "薬局",
  station: "駅",
  viewpoint: "展望スポット",
  harbor: "港",
  beach: "海岸",
  shop: "小さな店",
};

function makeProjection(meta) {
  if (meta.projection !== "linear_cos") {
    throw new Error("Unsupported map projection");
  }
  const { width, height } = meta.svg;
  const [west, south, east, north] = meta.bbox;
  const [centerLon, centerLat] = meta.center;
  // tools/build_viewer.py と同じ縮尺、原点、丸めを重ね描きに使う。
  const cosine = Math.cos(centerLat * Math.PI / 180);
  const scale = Math.min(width / ((east - west) * cosine), height / (north - south));
  if (!Number.isFinite(scale) || scale <= 0) {
    throw new Error("Invalid map scale");
  }
  return (coordinate) => {
    if (!Array.isArray(coordinate) || coordinate.length !== 2 || !coordinate.every(Number.isFinite)) {
      return null;
    }
    const [lon, lat] = coordinate;
    return [
      Math.round((width / 2 + (lon - centerLon) * cosine * scale) * 10) / 10,
      Math.round((height / 2 - (lat - centerLat) * scale) * 10) / 10,
    ];
  };
}

export async function loadMapPack(areaId) {
  if (typeof areaId !== "string" || !/^[a-z0-9][a-z0-9-]*$/.test(areaId)) {
    throw new Error("Invalid area ID");
  }
  const base = new URL(`./areas/${areaId}/`, import.meta.url);
  async function read(name) {
    const response = await fetch(new URL(name, base));
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    return response.json();
  }

  const [area, meta, { pois }, nodes] = await Promise.all([
    read("area.json"), read("map_meta.json"), read("poi.json"), read("nodes.json"),
  ]);
  if (area.area_id !== areaId || meta.area_id !== areaId) {
    throw new Error("Mismatched area ID");
  }
  return {
    area, meta, pois, nodes, project: makeProjection(meta),
    roads: new URL("roads.svg", base).href,
  };
}

function svgElement(tag, attributes) {
  const element = document.createElementNS(svgNamespace, tag);
  for (const [name, value] of Object.entries(attributes)) {
    element.setAttribute(name, value);
  }
  return element;
}

export function mountMap(pack) {
  const { width, height } = pack.meta.svg;
  document.getElementById("map-area").textContent = pack.area.display_name;
  document.getElementById("map").setAttribute("viewBox", `0 0 ${width} ${height}`);
  const roads = document.getElementById("roads");
  roads.setAttribute("width", width);
  roads.setAttribute("height", height);
  roads.setAttribute("href", pack.roads);

  const markers = [];
  for (const poi of pack.pois) {
    const point = pack.project(poi.coord ?? [poi.lon, poi.lat]);
    if (point) {
      const marker = svgElement("circle", { cx: point[0], cy: point[1], r: 4 });
      const title = svgElement("title", {});
      title.textContent = Object.hasOwn(poiLabels, poi.kind) ? poiLabels[poi.kind] : "施設";
      marker.append(title);
      markers.push(marker);
    }
  }
  document.getElementById("pois").replaceChildren(...markers);
}

function projectRoute(coordinates, project) {
  if (!Array.isArray(coordinates) || coordinates.length < 2) {
    return null;
  }
  const points = coordinates.map(project);
  if (points.some((point) => !point)) {
    return null;
  }
  const distances = [0];
  for (let i = 1; i < points.length; i++) {
    const [x, y] = points[i];
    const [previousX, previousY] = points[i - 1];
    distances.push(distances[i - 1] + Math.hypot(x - previousX, y - previousY));
  }
  return { points, distances };
}

export function traceLog(events, project) {
  const completed = [];
  const homeTimes = [];
  let pending = null;
  for (const event of events) {
    if (["wake", "home", "sleep"].includes(event.type)) {
      homeTimes.push(event.at);
    }
    if (event.type === "depart") {
      pending = { start: event.at, route: projectRoute(event.route, project) };
    } else if (event.type === "arrive" || event.type === "home") {
      if (pending?.route && pending.start < event.at) {
        completed.push({ ...pending, end: event.at });
      }
      pending = null;
    } else if (["gap", "wake", "sleep"].includes(event.type)) {
      pending = null;
    }
  }
  return { completed, pending, homeTimes };
}

function sampleRoute(route, fraction) {
  const { points, distances } = route;
  if (fraction <= 0 || distances.at(-1) === 0) {
    return { point: points[0], index: 0 };
  }
  if (fraction >= 1) {
    return { point: points.at(-1), index: points.length - 1 };
  }
  const target = distances.at(-1) * fraction;
  const index = distances.findIndex((distance, i) => i > 0 && distance >= target);
  const [x, y] = points[index - 1];
  const [nextX, nextY] = points[index];
  const ratio = (target - distances[index - 1]) / (distances[index] - distances[index - 1]);
  return { point: [x + (nextX - x) * ratio, y + (nextY - y) * ratio], index };
}

function coveredRoute(route, fraction, sample) {
  if (fraction <= 0) {
    return [];
  }
  if (fraction >= 1) {
    return route.points;
  }
  return [...route.points.slice(0, sample.index), sample.point];
}

export function prepareLiveMap(snapshot, timeline, pack) {
  const route = projectRoute(snapshot.leg?.route, pack.project);
  const leg = route ? { ...snapshot.leg, route } : null;
  // 日次ログの出発時刻が state のレグと一致した時だけ、移動中の軌跡を描く。
  const logRoute = leg && timeline.pending?.start === leg.start ? timeline.pending.route : null;
  return {
    leg, logRoute,
    completed: timeline.completed.map(({ route }) => route.points),
    position: pack.project(pack.nodes[snapshot.walker.node_id])
      ?? timeline.completed.at(-1)?.route.points.at(-1),
  };
}

export function liveMapFrame(walk, time) {
  const { leg, logRoute, completed } = walk;
  if (!leg || time < leg.start) {
    return { completed, position: walk.position, partial: [] };
  }
  const fraction = (time - leg.start) / (leg.end - leg.start);
  const position = sampleRoute(leg.route, fraction).point;
  const partial = logRoute ? coveredRoute(logRoute, fraction, sampleRoute(logRoute, fraction)) : [];
  return { completed, position, partial };
}

export function replayMapFrame(timeline, time, home) {
  const completed = [];
  const lastHome = timeline.homeTimes.findLast((at) => at <= time) ?? -Infinity;
  let position = lastHome !== -Infinity ? home : null;
  let partial = [];
  for (const leg of timeline.completed) {
    if (time >= leg.end) {
      completed.push(leg.route.points);
      if (!position || leg.end > lastHome) {
        position = leg.route.points.at(-1);
      }
    } else if (time >= leg.start) {
      const fraction = (time - leg.start) / (leg.end - leg.start);
      const sample = sampleRoute(leg.route, fraction);
      position = sample.point;
      partial = coveredRoute(leg.route, fraction, sample);
      break;
    } else {
      break;
    }
  }
  return { completed, position, partial };
}

const trail = document.getElementById("trail");
const activeTrail = document.getElementById("active-trail");
const dot = document.getElementById("walker-dot");
let drawnRoutes = [];

function svgPoints(points) {
  return points.map((point) => point.join(",")).join(" ");
}

export function showMapFrame({ completed = [], partial = [], position } = {}) {
  if (completed.length !== drawnRoutes.length || completed.some((points, i) => points !== drawnRoutes[i])) {
    trail.replaceChildren(...completed.map((points) => svgElement("polyline", { points: svgPoints(points) })));
    drawnRoutes = completed;
  }
  activeTrail.setAttribute("points", svgPoints(partial));
  dot.setAttribute("visibility", position ? "visible" : "hidden");
  if (position) {
    dot.setAttribute("cx", position[0]);
    dot.setAttribute("cy", position[1]);
  }
}
