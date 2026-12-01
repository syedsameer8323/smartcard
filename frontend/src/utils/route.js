// Helpers for the "simulate route" demo mode. No API key: OSRM's public demo server, with a
// straight-line fallback if it is unreachable, so a demo never dies on a flaky network.

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/** Evenly spaced points along a polyline, `n` of them including both ends. */
export function resample(points, n) {
  if (points.length < 2 || n < 2) return points;
  const cum = [0];
  for (let i = 1; i < points.length; i += 1) cum.push(cum[i - 1] + dist(points[i - 1], points[i]));
  const total = cum[cum.length - 1] || 1;
  const out = [];
  let seg = 1;
  for (let k = 0; k < n; k += 1) {
    const target = (total * k) / (n - 1);
    while (seg < cum.length - 1 && cum[seg] < target) seg += 1;
    const span = cum[seg] - cum[seg - 1] || 1;
    const t = Math.min(1, Math.max(0, (target - cum[seg - 1]) / span));
    out.push([
      points[seg - 1][0] + (points[seg][0] - points[seg - 1][0]) * t,
      points[seg - 1][1] + (points[seg][1] - points[seg - 1][1]) * t,
    ]);
  }
  return out;
}

export async function buildRoute(from, to, steps = 45) {
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 6000);
    const url = `https://router.project-osrm.org/route/v1/driving/${from[1]},${from[0]};${to[1]},${to[0]}?overview=full&geometries=geojson`;
    const res = await fetch(url, { signal: ctrl.signal });
    clearTimeout(timer);
    const json = await res.json();
    const coords = json?.routes?.[0]?.geometry?.coordinates;
    if (coords?.length > 1) return resample(coords.map(([lng, lat]) => [lat, lng]), steps);
  } catch {
    /* fall through to the straight line */
  }
  return resample([from, to], steps);
}

/** A start point about 3 km from the destination, for when the seller has no pickup pin. */
export const offsetPoint = (to, km = 3) => [to[0] - km / 111, to[1] - km / 111];
