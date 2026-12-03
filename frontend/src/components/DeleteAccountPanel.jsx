import { useState } from "react";
import { useNavigate } from "react-router-dom";
import PasswordInput from "./PasswordInput.jsx";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { authApi, parseApiError } from "../services/api.js";
import "../styles/phase5.css";

/** "Delete my account" for customers, sellers and delivery partners. Checks first whether anything blocks it. */
export default function DeleteAccountPanel() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ reason: "", feedback: "", password: "", confirm: "" });
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const start = async () => {
    setOpen(true); setLoading(true); setError("");
    try { setInfo((await authApi.deletionPreview()).data); } catch (e) { setError(parseApiError(e).message); } finally { setLoading(false); }
  };
  const cancel = () => { setOpen(false); setForm({ reason: "", feedback: "", password: "", confirm: "" }); setError(""); };
  const ready = form.confirm === "DELETE" && (!info?.needs_password || form.password.length > 0);

  const submit = async (e) => {
    e.preventDefault();
    if (!ready) return;
    setBusy(true); setError("");
    try {
      await authApi.deleteAccount({ confirm: form.confirm, password: form.password, reason: form.reason, feedback: form.feedback });
      toast.success("Your account has been deleted");
      await logout();
      navigate("/", { replace: true });
    } catch (err) {
      const data = err?.response?.data;
      if (data?.blockers) setInfo((i) => ({ ...i, can_delete: false, blockers: data.blockers }));
      setError(parseApiError(err).message);
    } finally { setBusy(false); }
  };

  return (
    <section className="panel profile-card danger-zone" aria-labelledby="dz-title">
      <h3 id="dz-title">Delete account</h3>
      {!open ? (
        <>
          <p className="muted">Permanently delete your account and personal data. This can't be undone.</p>
          <button type="button" className="btn btn-outline btn-danger-outline" onClick={start}>Delete my account…</button>
        </>
      ) : loading ? <p className="muted"><Spinner /> Checking your account…</p>
      : !info ? <><p className="field-error">{error || "Couldn't check your account."}</p><button className="btn btn-outline" onClick={cancel}>Close</button></>
      : !info.can_delete ? (
        <>
          <p><b>You can't delete your account yet:</b></p>
          <ul className="dz-list">{info.blockers.map((b) => <li key={b}>{b}</li>)}</ul>
          <button type="button" className="btn btn-outline" onClick={cancel}>Close</button>
        </>
      ) : (
        <form onSubmit={submit} noValidate>
          <p><b>This will permanently delete:</b></p>
          <ul className="dz-list">{info.removed.map((r) => <li key={r}>{r}</li>)}</ul>
          <p className="muted small">{info.kept.join(" ")}</p>
          <div className="field"><label htmlFor="dz-reason">Why are you leaving? (optional)</label>
            <select id="dz-reason" className="ctl" value={form.reason} onChange={set("reason")}>
              <option value="">Choose a reason</option>
              {info.reasons.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </select></div>
          <div className="field"><label htmlFor="dz-fb">Anything we should know? (optional)</label>
            <textarea id="dz-fb" className="ctl" rows={2} maxLength={300} value={form.feedback} onChange={set("feedback")} /></div>
          {info.needs_password && <PasswordInput id="dz-pw" label="Your password" value={form.password} onChange={set("password")} autoComplete="current-password" />}
          <div className="field"><label htmlFor="dz-confirm">Type <b>DELETE</b> to confirm</label>
            <input id="dz-confirm" className="ctl" value={form.confirm} onChange={set("confirm")} autoComplete="off" autoCapitalize="characters" /></div>
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="dz-actions">
            <button type="submit" className="btn btn-danger" disabled={!ready || busy}>{busy ? <><Spinner /> Deleting…</> : "Permanently delete my account"}</button>
            <button type="button" className="btn btn-ghost" onClick={cancel} disabled={busy}>Keep my account</button>
          </div>
        </form>
      )}
    </section>
  );
}
