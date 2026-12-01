import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import "../styles/delivery.css";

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
  partner: () => emojiIcon("🛵", "map-pin-partner"),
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
export default function MapView({ markers = [], trail = [], height = 360, fitKey = "", className = "" }) {
  const el = useRef(null);
  const map = useLeafletMap(el);
  const layer = useRef(null);
  const fitted = useRef("");

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (!layer.current) layer.current = L.layerGroup().addTo(m);
    layer.current.clearLayers();

    const pts = [];
    if (trail.length > 1) {
      L.polyline(trail, { color: "#d9341a", weight: 4, opacity: 0.75 }).addTo(layer.current);
    }
    markers.forEach((mk) => {
      if (mk.lat == null || mk.lng == null) return;
      const marker = L.marker([mk.lat, mk.lng], { icon: ICONS[mk.kind]?.() || ICONS.pin(), title: mk.label || "" });
      if (mk.label) marker.bindTooltip(mk.label, { direction: "top", offset: [0, -28] });
      marker.addTo(layer.current);
      pts.push([mk.lat, mk.lng]);
    });

    const signature = `${fitKey}|${pts.length}`;
    if (pts.length && fitted.current !== signature) {
      fitted.current = signature;
      if (pts.length === 1) m.setView(pts[0], 15);
      else m.fitBounds(L.latLngBounds(pts), { padding: [44, 44], maxZoom: 16 });
    }
  }, [markers, trail, fitKey, map]);

  return <div ref={el} className={`map-box ${className}`} style={{ height }} role="region" aria-label="Map" />;
}
