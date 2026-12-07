import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "../styles/delivery.css";
import "../styles/central-delivery.css";

// OpenStreetMap tiles: free, no API key. Please keep the attribution visible.
export const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const TILE_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
// Hyderabad: the fallback when nothing else is known.
export const DEFAULT_CENTER = [17.385, 78.4867];

const emojiIcon = (emoji, cls = "") =>
  L.divIcon({
    className: `map-pin ${cls}`,
    html: `<span>${emoji}</span>`,
    iconSize: [38, 38],
    iconAnchor: [19, 34],
  });

export const ICONS = {
  destination: () => emojiIcon("🏠", "map-pin-dest"),
  pickup: () => emojiIcon("🏬", "map-pin-pickup"),
  partner: () => L.divIcon({ className: "map-pin map-pin-partner", html: '<i class="pin-ring"></i><span>🛵</span>', iconSize: [52, 52], iconAnchor: [26, 46] }),
  pin: () => emojiIcon("📍", "map-pin-drop"),
};

export function useLeafletMap(containerRef, { center = DEFAULT_CENTER, zoom = 13 } = {}) {
  const mapRef = useRef(null);
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;
    const map = L.map(containerRef.current, { center, zoom, zoomControl: true, attributionControl: true });
    L.tileLayer(TILE_URL, { attribution: TILE_ATTRIBUTION, maxZoom: 19 }).addTo(map);
    mapRef.current = map;
    // The container can be laid out after mount (modals, tabs): re-measure once.
    const t = setTimeout(() => map.invalidateSize(), 120);
    return () => {
      clearTimeout(t);
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return mapRef;
}

/**
 * Read-only map.
 *  markers: [{ key, lat, lng, kind: "destination"|"pickup"|"partner", label }]
 *  trail:   [[lat,lng], ...]  drawn as a line (the partner's path so far)
 * The camera fits all markers the first time and after `fitKey` changes; afterwards it leaves the
 * user's panning alone, so a 10-second refresh never yanks the map around.
 */
const bearing = (a, b) => {
  const toRad = (d) => (d * Math.PI) / 180;
  const y = Math.sin(toRad(b[1] - a[1])) * Math.cos(toRad(b[0]));
  const x = Math.cos(toRad(a[0])) * Math.sin(toRad(b[0])) - Math.sin(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.cos(toRad(b[1] - a[1]));
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
};

export default function MapView({ markers = [], trail = [], route = [], preview = [], height = 360, fitKey = "", className = "" }) {
  const el = useRef(null);
  const map = useLeafletMap(el);
  const layer = useRef(null);
  const fitted = useRef("");

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    // The map can be rebuilt (React dev mode mounts twice): always draw on the live map, never on a removed one.
    if (!layer.current || !m.hasLayer(layer.current)) {
      layer.current = L.layerGroup().addTo(m);
      fitted.current = "";
    }
    layer.current.clearLayers();

    const pts = [];
    if (route.length > 1) {
      L.polyline(route, { color: "#ffffff", weight: 10, opacity: 0.95, lineCap: "round", lineJoin: "round" }).addTo(layer.current);
      L.polyline(route, { color: "#2563eb", weight: 6, opacity: 0.95, lineCap: "round", lineJoin: "round" }).addTo(layer.current);
      const every = Math.max(8, Math.floor(route.length / 9));
      for (let i = every; i < route.length - 1; i += every) {
        L.marker(route[i], { interactive: false, keyboard: false, icon: L.divIcon({ className: "route-arrow", iconSize: [18, 18], iconAnchor: [9, 9],
          html: `<svg viewBox="0 0 24 24" width="18" height="18" style="transform:rotate(${bearing(route[i - 1], route[i + 1])}deg)"><path d="M12 3l7 17-7-4-7 4z" fill="#fff" stroke="#1d4ed8" stroke-width="1.6" stroke-linejoin="round"/></svg>` }) }).addTo(layer.current);
      }
      route.forEach((p) => pts.push(p));
    }
    if (preview.length > 1) {   // straight line pickup to drop: a quick picture of the trip, not a road route
      L.polyline(preview, { color: "#64748b", weight: 3, opacity: 0.8, dashArray: "8 8" }).addTo(layer.current);
    }
    if (trail.length > 1) {
      L.polyline(trail, { color: "#d9341a", weight: 4, opacity: 0.75 }).addTo(layer.current);
    }
    markers.forEach((mk) => {
      if (mk.lat == null || mk.lng == null) return;
      const marker = L.marker([mk.lat, mk.lng], { icon: ICONS[mk.kind]?.() || ICONS.pin(), title: mk.label || "" });
      if (mk.label) marker.bindTooltip(mk.label, { direction: "top", offset: [0, mk.kind === "partner" ? -40 : -28], permanent: mk.kind === "partner", className: mk.kind === "partner" ? "partner-tip" : "" });
      marker.addTo(layer.current);
      if (mk.kind === "partner" && mk.accuracy > 40 && mk.accuracy <= 1500) {
        L.circle([mk.lat, mk.lng], { radius: mk.accuracy, color: "#2563eb", weight: 1, fillColor: "#2563eb", fillOpacity: 0.1, interactive: false }).addTo(layer.current);
      }
      pts.push([mk.lat, mk.lng]);
    });

    const signature = `${fitKey}|${pts.length}`;
    if (pts.length && fitted.current !== signature) {
      fitted.current = signature;
      if (pts.length === 1) m.setView(pts[0], 15);
      else m.fitBounds(L.latLngBounds(pts), { padding: [44, 44], maxZoom: 16 });
    } else {
      // The partner keeps moving: if they drive out of the visible area, widen the view so they never disappear.
      const mover = markers.find((mk) => mk.kind === "partner" && mk.lat != null);
      if (mover && pts.length > 1 && !m.getBounds().contains([mover.lat, mover.lng])) m.fitBounds(L.latLngBounds(pts), { padding: [44, 44], maxZoom: 16 });
    }
  }, [markers, trail, route, preview, fitKey, map]);

  return <div ref={el} className={`map-box ${className}`} style={{ height }} role="region" aria-label="Map" />;
}
