import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { DEFAULT_CENTER, ICONS, useLeafletMap } from "./MapView.jsx";

/**
 * Drop-a-pin picker. `value` is {lat,lng} or null; `onChange` gets {lat,lng} (6 decimals) or null.
 * Customers drop the pin on their door instead of us guessing from a typed Indian address.
 */
export default function MapPicker({ value, onChange, height = 280 }) {
  const el = useRef(null);
  const map = useLeafletMap(el, { center: value ? [value.lat, value.lng] : DEFAULT_CENTER, zoom: value ? 16 : 12 });
  const marker = useRef(null);
  const change = useRef(onChange);
  change.current = onChange;
  const [locating, setLocating] = useState(false);
  const [note, setNote] = useState("");

  const place = (lat, lng, pan = false) => {
    const m = map.current;
    if (!m) return;
    const ll = [lat, lng];
    if (!marker.current) {
      marker.current = L.marker(ll, { icon: ICONS.pin(), draggable: true }).addTo(m);
      marker.current.on("dragend", () => {
        const p = marker.current.getLatLng();
        change.current({ lat: +p.lat.toFixed(6), lng: +p.lng.toFixed(6) });
      });
    } else marker.current.setLatLng(ll);
    if (pan) m.setView(ll, Math.max(m.getZoom(), 16));
  };

  useEffect(() => {
    const m = map.current;
    if (!m) return undefined;
    const onClick = (e) => {
      place(e.latlng.lat, e.latlng.lng);
      change.current({ lat: +e.latlng.lat.toFixed(6), lng: +e.latlng.lng.toFixed(6) });
    };
    m.on("click", onClick);
    return () => m.off("click", onClick);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map.current]);

  // Reflect external changes (choosing a saved address, clearing the pin).
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (value) place(value.lat, value.lng, true);
    else if (marker.current) {
      marker.current.remove();
      marker.current = null;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value?.lat, value?.lng, map.current]);

  const useMyLocation = () => {
    setNote("");
    if (!navigator.geolocation) return setNote("This browser can't share your location. Tap the map instead.");
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        const lat = +pos.coords.latitude.toFixed(6);
        const lng = +pos.coords.longitude.toFixed(6);
        place(lat, lng, true);
        onChange({ lat, lng });
      },
      () => {
        setLocating(false);
        setNote("Couldn't get your location. Allow location access, or tap the map to drop the pin.");
      },
      { enableHighAccuracy: true, timeout: 12000 },
    );
  };

  return (
    <div className="map-picker">
      <div className="map-picker-bar">
        <button type="button" className="btn btn-outline btn-sm" onClick={useMyLocation} disabled={locating}>
          {locating ? "Locating…" : "📍 Use my current location"}
        </button>
        {value && (
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onChange(null)}>
            Remove pin
          </button>
        )}
      </div>
      <div ref={el} className="map-box" style={{ height }} role="application" aria-label="Tap the map to drop a pin on your delivery location" />
      <small className="muted block">
        {value ? "Pin set. Drag it to fine-tune the exact doorstep." : "Tap the map to drop a pin on your doorstep. This helps the delivery partner find you."}
      </small>
      {note && <small className="field-error">{note}</small>}
    </div>
  );
}
