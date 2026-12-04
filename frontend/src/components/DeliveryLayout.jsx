import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import Icon from "./Icon.jsx";
import Logo from "./Logo.jsx";
import NotificationBell from "./NotificationBell.jsx";
import PasswordInput from "./PasswordInput.jsx";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { authApi, parseApiError } from "../services/api.js";
import { deliveryApi } from "../services/shop.js";
import { useAsync } from "../utils/hooks.js";
import "../styles/rider.css";

const TABS = [["/delivery", "truck", "Deliveries", true], ["/delivery/history", "list", "History"], ["/delivery/earnings", "dollar", "Earnings"], ["/delivery/account", "user", "Profile"]];

/** Shown instead of the app while an application is under review / not approved, or a temporary password must be replaced. */
function Gate({ me, reload, logout }) {
  const toast = useToast();
  const [pw, setPw] = useState({ current: "", next: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const out = <button className="rd-btn line block" onClick={logout}>Sign out</button>;

  if (me.approval === "pending") {
    return <div className="rd-gate"><div className="big">⏳</div><h1>Application under review</h1>
      <p className="muted">Thanks for applying, {me.name?.split(" ")[0]}. We're checking your details and will notify you once you're approved. You can sign in again any time to check.</p>
      <button className="rd-btn soft block" onClick={reload}>Check status</button>{out}</div>;
  }
  if (me.approval === "rejected") {
    return <div className="rd-gate"><div className="big">🚫</div><h1>Application not approved</h1>
      <p className="muted">{me.approval_note || "Unfortunately we can't take your application forward right now."} Contact SmartCart support if you think this is a mistake.</p>{out}</div>;
  }
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await authApi.changePassword({ current_password: pw.current, new_password: pw.next });
      toast.success("Password updated. You're all set.");
      reload();
    } catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };
  return (
    <div className="rd-gate"><div className="big">🔐</div><h1>Set a new password</h1>
      <p className="muted">SmartCart gave you a temporary password. Choose your own before you start delivering.</p>
      <form className="rd-card" onSubmit={submit} style={{ textAlign: "left" }}>
        <PasswordInput id="rd-cur" label="Temporary password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} autoComplete="current-password" />
        <PasswordInput id="rd-new" label="New password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} autoComplete="new-password" />
        {error && <p className="rd-err" role="alert">{error}</p>}
        <button className="rd-btn big block" disabled={busy || !pw.current || !pw.next}>{busy ? <><Spinner /> Saving…</> : "Save and continue"}</button>
      </form>{out}
    </div>
  );
}

/** Rider app shell: its own top bar and a bottom tab bar (one-handed use), unlike the sidebar layouts of seller and admin. */
export default function DeliveryLayout() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const toast = useToast();
  const me = useAsync(() => deliveryApi.me(), []);
  const p = me.data;
  const onRun = pathname.startsWith("/delivery/shipments/");
  const signOut = async () => { await logout(); navigate("/delivery/login", { replace: true }); };
  const ready = p && p.approval === "approved" && !p.must_change_password;

  const toggle = async () => {
    try { await deliveryApi.setAvailable(!p.is_available); me.reload(); } catch (e) { toast.error(parseApiError(e).message); }
  };

  return (
    <div className="rd">
      <header className="rd-top">
        <span className="logo-wrap"><Logo /><span className="rd-chip">Rider</span></span>
        {ready && <button className={`rd-duty ${p.is_available ? "on" : ""}`} onClick={toggle} aria-pressed={p.is_available}><i />{p.is_available ? "On duty" : "Off duty"}</button>}
        {ready && <NotificationBell />}
      </header>
      {!p ? <div className="rd-gate"><Spinner /></div>
        : !ready ? <Gate me={p} reload={me.reload} logout={signOut} />
        : <main className="rd-main"><Outlet context={{ me: p, reloadMe: me.reload, signOut }} /></main>}
      {ready && !onRun && (
        <div className="rd-tabs"><nav aria-label="Rider">
          {TABS.map(([to, icon, label, end]) => <NavLink key={to} to={to} end={end}><Icon name={icon} size={21} />{label}</NavLink>)}
        </nav></div>
      )}
    </div>
  );
}
