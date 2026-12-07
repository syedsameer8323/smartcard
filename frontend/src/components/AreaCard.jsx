import { useState } from "react";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { parseApiError } from "../services/api.js";
import { deliveryApi } from "../services/shop.js";

/** A rider's working area: sellers only see riders whose area covers their pickup point (no cross-state trips). */
export default function AreaCard({ me, onSaved, highlight = false }) {
  const toast = useToast();
  const [radius, setRadius] = useState(me.radius_km || 25);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState("");

  const save = async (key, body, ok) => {
    setBusy(key);
    try { await deliveryApi.setArea({ radius_km: radius, ...body }); toast.success(ok); onSaved?.(); } catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(""); }
  };
  const useHere = () => {
    if (!navigator.geolocation) return toast.error("This phone can't share its location. Enter your PIN code instead.");
    setBusy("gps");
    navigator.geolocation.getCurrentPosition(
      (p) => save("gps", { lat: p.coords.latitude, lng: p.coords.longitude, label: "My location" }, "Working area saved"),
      () => { setBusy(""); toast.error("Location is blocked. Allow it in your browser, or enter your PIN code."); },
      { enableHighAccuracy: true, timeout: 12000 },
    );
  };

  return (
    <div className={`rd-card ${highlight ? "rd-hero" : ""}`}>
      <h3>Your working area</h3>
      <small className={highlight ? "" : "muted"}>
        {me.area_set ? `Working from ${me.base_label || "your saved location"}, up to ${me.radius_km} km away. You only get parcels picked up inside this area.`
          : "Tell us where you work from. Sellers only see riders near their shop, so you never get a parcel from another city."}
      </small>
      <label className="rd-label">Travel up to
        <select className="rd-input" value={radius} onChange={(e) => setRadius(Number(e.target.value))}>{[5, 10, 15, 25, 35, 50, 60].map((r) => <option key={r} value={r}>{r} km</option>)}</select>
      </label>
      <button className={`rd-btn ${highlight ? "light" : "soft"} block`} disabled={!!busy} onClick={useHere}>{busy === "gps" ? <><Spinner /> Saving…</> : "📍 Use my current location"}</button>
      <div className="rd-row" style={{ flexWrap: "nowrap" }}>
        <input className="rd-input" inputMode="numeric" maxLength={6} placeholder="or enter PIN code" aria-label="PIN code" value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))} />
        <button className="rd-btn line" disabled={!!busy || pin.length !== 6} onClick={() => save("pin", { pincode: pin }, "Working area saved")}>{busy === "pin" ? "…" : "Save"}</button>
      </div>
    </div>
  );
}
