/** Small geometry helpers for the rider's route screen (distances in metres, points are [lat, lng]). */
const R = 6371000;
const rad = (d) => (d * Math.PI) / 180;

export function distM(a, b) {
  const h = Math.sin(rad(b[0] - a[0]) / 2) ** 2 + Math.cos(rad(a[0])) * Math.cos(rad(b[0])) * Math.sin(rad(b[1] - a[1]) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

/** Distance from point p to the nearest part of the route line. */
export function distToRoute(p, route) {
  if (!route.length) return Infinity;
  const kx = Math.cos(rad(p[0])) * 111320, ky = 110540;
  const xy = (q) => [(q[1] - p[1]) * kx, (q[0] - p[0]) * ky];
  let best = Infinity;
  for (let i = 0; i < route.length - 1; i += 1) {
    const [x1, y1] = xy(route[i]), [x2, y2] = xy(route[i + 1]);
    const dx = x2 - x1, dy = y2 - y1, len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, -(x1 * dx + y1 * dy) / len2)) : 0;
    best = Math.min(best, Math.hypot(x1 + t * dx, y1 + t * dy));
  }
  return best;
}

export function nearestIndex(p, route) {
  let best = 0, bd = Infinity;
  route.forEach((q, i) => { const d = distM(p, q); if (d < bd) { bd = d; best = i; } });
  return best;
}

export function pathLength(route, from = 0) {
  let sum = 0;
  for (let i = from; i < route.length - 1; i += 1) sum += distM(route[i], route[i + 1]);
  return sum;
}

export const fmtDist = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.max(10, Math.round(m / 10) * 10)} m`);
export const fmtTime = (s) => { const m = Math.max(1, Math.round(s / 60)); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };

export function turnIcon(type, modifier = "") {
  if (type === "arrive") return "📍";
  if (type === "depart") return "🚀";
  if (type.includes("roundabout") || type === "rotary") return "🔄";
  if (modifier.includes("uturn")) return "↩️";
  if (modifier.includes("left")) return "⬅️";
  if (modifier.includes("right")) return "➡️";
  return "⬆️";
}
