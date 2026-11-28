const clip = {
  areaId: "atami",
  file: new URL("./videos/atami-shrine-walk.mp4", import.meta.url).href,
  poster: new URL("./videos/atami-shrine-walk.jpg", import.meta.url).href,
  // 道路形状と映像に写る鳥居の位置から見積もった撮影区間。
  from: [139.071408, 35.098020],
  to: [139.071297, 35.098109],
};

const panel = document.getElementById("video-panel");
const video = document.getElementById("walk-video");
const error = document.getElementById("video-error");
const position = document.getElementById("filmed-position");
const path = document.getElementById("filmed-path");
const dot = document.getElementById("filmed-dot");
const legend = document.getElementById("filmed-legend");
let mapSection = null;

function showFilmedPosition() {
  const visible = !!mapSection && error.hidden && Number.isFinite(video.duration) && video.duration > 0;
  position.setAttribute("visibility", visible ? "visible" : "hidden");
  legend.hidden = !visible;
  if (!visible) {
    return;
  }

  const fraction = Math.min(1, Math.max(0, video.currentTime / video.duration));
  const [from, to] = mapSection;
  const point = from.map((value, i) => value + (to[i] - value) * fraction);
  dot.setAttribute("cx", point[0]);
  dot.setAttribute("cy", point[1]);
  path.setAttribute("points", `${from.join(",")} ${point.join(",")}`);
}

export function showWalkVideo(areaId = clip.areaId, project) {
  panel.hidden = areaId !== clip.areaId;
  mapSection = !panel.hidden && project ? [project(clip.from), project(clip.to)] : null;

  if (panel.hidden) {
    video.pause();
  } else if (!video.hasAttribute("src")) {
    video.poster = clip.poster;
    video.src = clip.file;
  }
  showFilmedPosition();
}

for (const event of ["loadedmetadata", "timeupdate", "seeking", "seeked", "ended"]) {
  video.addEventListener(event, showFilmedPosition);
}
video.addEventListener("error", () => {
  error.hidden = false;
  showFilmedPosition();
});
