import { useEffect, useState } from "react";
import Icon from "./Icon.jsx";
import Spinner from "./Spinner.jsx";
import { pincodeApi } from "../services/shop.js";
import "../styles/phase3.css";

const KEY = "smartcart_pin";
const fmt = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });

export const savedPin = () => { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } };
export const rememberPin = (pin) => { try { localStorage.setItem(KEY, pin); } catch { /* private mode: ignore */ } };

/** "Arrives 12 Dec – 14 Dec" style text from a /pincode/check/ result. */
export function etaText(r) {
  if (!r?.serviceable || !r.earliest) return "";
  return r.earliest === r.latest ? `Arrives by ${fmt(r.earliest)}` : `Arrives ${fmt(r.earliest)} – ${fmt(r.latest)}`;
}

/** Looks a PIN up (debounced). Returns { result, loading }. Nothing is fetched until the PIN has 6 digits. */
export function usePincode(pin) {
  const [state, setState] = useState({ result: null, loading: false });
  useEffect(() => {
    const p = String(pin || "").trim();
    if (!/^\d{6}$/.test(p)) { setState({ result: null, loading: false }); return undefined; }
    let alive = true;
    setState((s) => ({ ...s, loading: true }));
    const t = setTimeout(() => {
      pincodeApi.check(p)
        .then(({ data }) => alive && setState({ result: data, loading: false }))
        .catch(() => alive && setState({ result: null, loading: false }));
    }, 300);
    return () => { alive = false; clearTimeout(t); };
  }, [pin]);
  return state;
}

/** Product-page widget: enter a PIN, see whether we deliver and when. */
export default function PincodeCheck({ outOfStock }) {
  const [pin, setPin] = useState(savedPin());
  const [draft, setDraft] = useState(savedPin());
  const { result, loading } = usePincode(pin);
  useEffect(() => { if (result?.valid) rememberPin(result.pincode); }, [result]);
  const submit = (e) => { e.preventDefault(); setPin(draft.trim()); };
  const bad = draft && !/^\d{0,6}$/.test(draft);
  return (
    <div className="pin-check">
      <form onSubmit={submit} className="pin-row">
        <label htmlFor="pin-input"><Icon name="truck" size={16} /> Delivery to</label>
        <input id="pin-input" className="ctl" inputMode="numeric" maxLength={6} placeholder="Enter PIN code" value={draft}
          onChange={(e) => setDraft(e.target.value.replace(/\D/g, ""))} aria-invalid={bad} />
        <button className="btn btn-outline btn-sm" disabled={!/^\d{6}$/.test(draft) || loading}>{loading ? <Spinner /> : "Check"}</button>
      </form>
      {result && (
        <p className={`pin-msg ${result.serviceable ? "ok" : "bad"}`} role="status">
          {result.serviceable
            ? <><b>{etaText(result)}</b>{result.city ? ` · ${result.city}` : ""}{outOfStock ? " once back in stock" : ""}{!result.cod_available && <small> · Cash on delivery not available</small>}</>
            : result.message}
        </p>
      )}
    </div>
  );
}
