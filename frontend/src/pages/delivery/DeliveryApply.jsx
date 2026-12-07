import { useState } from "react";
import { Link } from "react-router-dom";
import AuthLayout from "../../components/AuthLayout.jsx";
import TextField from "../../components/TextField.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import Spinner from "../../components/Spinner.jsx";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";

const VEHICLES = [["bike", "Motorbike"], ["scooter", "Scooter"], ["bicycle", "Bicycle"], ["van", "Van"]];
const APPLY_POINTS = ["Apply in about a minute", "We review every application", "Start earning once you're approved"];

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
    <AuthLayout
      wide
      kicker="Become a delivery partner"
      heading={<>Deliver with <em>SmartCart.</em></>}
      blurb="Earn for every parcel you deliver. Apply in a minute; we'll review it and let you know."
      points={APPLY_POINTS}
      title={done ? "Application received" : "Deliver with SmartCart"}
      subtitle={done ? "" : "Tell us a little about you and your vehicle."}
      footer={done ? null : <>Already approved? <Link to="/delivery/login">Sign in</Link></>}
    >
      {done ? (
        <div className="gl-done">
          <span className="gl-tick" aria-hidden="true">✓</span>
          <p>Thanks, {form.name.trim().split(" ")[0]}! We'll review your details. You can sign in any time to check the status. Once you're approved you can go on duty.</p>
          <Link className="btn btn-primary btn-block" to="/delivery/login">Go to sign in</Link>
        </div>
      ) : (
        <form onSubmit={submit} noValidate>
          {error && <div className="alert alert-error" role="alert">{error}</div>}
          <TextField id="da-name" label="Full name" autoComplete="name" value={form.name} onChange={set("name")} />
          <div className="gl-row2">
            <TextField id="da-email" label="Email" type="email" autoComplete="email" inputMode="email" value={form.email} onChange={set("email")} />
            <TextField id="da-phone" label="Phone number" type="tel" autoComplete="tel" inputMode="tel" value={form.phone} onChange={set("phone")} />
          </div>
          <div className="gl-row2">
            <div className="field">
              <label htmlFor="da-vehicle">Vehicle</label>
              <select id="da-vehicle" value={form.vehicle_type} onChange={set("vehicle_type")}>{VEHICLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            </div>
            <TextField id="da-vno" label="Vehicle number (optional)" maxLength={20} value={form.vehicle_number} onChange={set("vehicle_number")} />
          </div>
          <PasswordInput id="da-pw" label="Choose a password" value={form.password} onChange={set("password")} autoComplete="new-password" />
          <button className="btn btn-primary btn-block" disabled={busy || !form.name || !form.email || !form.phone || !form.password}>{busy ? <><Spinner /> Sending…</> : "Submit application"}</button>
        </form>
      )}
    </AuthLayout>
  );
}
