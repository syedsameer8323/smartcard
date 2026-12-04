import { useState } from "react";
import { Link } from "react-router-dom";
import Logo from "../../components/Logo.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import Spinner from "../../components/Spinner.jsx";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import "../../styles/rider.css";

const VEHICLES = [["bike", "Motorbike"], ["scooter", "Scooter"], ["bicycle", "Bicycle"], ["van", "Van"]];

/** Public form: anyone can apply; an admin reviews it before the account can take deliveries. */
export default function DeliveryApply() {
  const [form, setForm] = useState({ name: "", email: "", phone: "", vehicle_type: "bike", vehicle_number: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try { await deliveryApi.apply({ ...form, email: form.email.trim(), name: form.name.trim() }); setDone(true); }
    catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };

  return (
    <div className="rd rd-auth">
      <div className="rd-card">
        <div className="top"><Logo /><span className="rd-chip">Rider</span></div>
        {done ? (
          <>
            <div style={{ fontSize: "3rem", textAlign: "center" }}>✅</div>
            <h1 style={{ textAlign: "center" }}>Application received</h1>
            <p className="muted" style={{ textAlign: "center" }}>Thanks, {form.name.split(" ")[0]}! We'll review your details. You can sign in any time to check the status. Once you're approved you can go on duty.</p>
            <Link className="rd-btn big block" to="/delivery/login">Go to sign in</Link>
          </>
        ) : (
          <>
            <h1>Deliver with SmartCart</h1>
            <p className="muted" style={{ margin: 0 }}>Earn for every parcel you deliver. Apply in a minute; we'll review it and let you know.</p>
            <form onSubmit={submit} noValidate>
              <label className="rd-label">Full name<input className="rd-input" autoComplete="name" value={form.name} onChange={set("name")} /></label>
              <label className="rd-label">Email<input className="rd-input" type="email" autoComplete="email" inputMode="email" value={form.email} onChange={set("email")} /></label>
              <label className="rd-label">Phone number<input className="rd-input" type="tel" autoComplete="tel" inputMode="tel" value={form.phone} onChange={set("phone")} /></label>
              <label className="rd-label">Vehicle<select className="rd-input" value={form.vehicle_type} onChange={set("vehicle_type")}>{VEHICLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              <label className="rd-label">Vehicle number (optional)<input className="rd-input" maxLength={20} value={form.vehicle_number} onChange={set("vehicle_number")} /></label>
              <PasswordInput id="da-pw" label="Choose a password" value={form.password} onChange={set("password")} autoComplete="new-password" />
              {error && <p className="rd-err" role="alert">{error}</p>}
              <button className="rd-btn big block" disabled={busy || !form.name || !form.email || !form.phone || !form.password}>{busy ? <><Spinner /> Sending…</> : "Submit application"}</button>
            </form>
            <p className="muted" style={{ margin: 0 }}>Already approved? <Link className="rd-link" to="/delivery/login">Sign in</Link></p>
          </>
        )}
      </div>
    </div>
  );
}
