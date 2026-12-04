import { useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import MapView from "../../components/MapView.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/delivery.css";

const TABS = [["live", "Live map"], ["shipments", "Shipments"], ["partners", "Partners"]];
const VEHICLES = { bike: "Motorbike", scooter: "Scooter", bicycle: "Bicycle", van: "Van" };
const BLANK = { name: "", email: "", phone: "", password: "", vehicle_type: "bike", vehicle_number: "" };
const time = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "—");

function LiveMap() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [picked, setPicked] = useState(null);

  useEffect(() => {
    let alive = true;
    const load = () => adminApi.deliveryLive().then(({ data }) => alive && (setRows(data.results), setError("")))
      .catch((e) => alive && setError(errorText(e)));
    load();
    const t = window.setInterval(() => !document.hidden && load(), 10000);
    return () => { alive = false; window.clearInterval(t); };
  }, []);

  const markers = useMemo(() => (rows || []).flatMap((s) => {
    const list = [];
    if (s.location) list.push({ key: `p${s.id}`, ...s.location, kind: "partner", label: `${s.partner?.name || "Partner"} · ${s.order_code}` });
    if (s.destination && (picked === s.id || (rows || []).length === 1)) list.push({ key: `d${s.id}`, ...s.destination, kind: "destination", label: `Drop: ${s.order_code}` });
    return list;
  }), [rows, picked]);

  if (error && !rows) return <EmptyState icon="alert" title="Couldn't load the live map" text={error} />;
  if (!rows) return <Skeleton className="sk-hero" />;
  return (
    <div className="admin-live">
      <MapView markers={markers} height={460} fitKey={`${rows.length}-${picked}`} />
      <div className="live-list">
        {rows.length === 0 ? <p className="muted">No parcels on the road right now.</p> : rows.map((s) => (
          <button key={s.id} className={`live-item ${picked === s.id ? "on" : ""}`} onClick={() => setPicked(picked === s.id ? null : s.id)}>
            <b>{s.order_code}</b> · {s.partner?.name || "—"}
            <small className="muted block">ETA {time(s.eta)}{s.is_demo ? " · demo route" : ""}{!s.location ? " · no signal yet" : ""}</small>
          </button>
        ))}
      </div>
    </div>
  );
}

function Shipments({ partners, isSuper }) {
  const toast = useToast();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const res = useAsync(() => adminApi.deliveryShipments({ status: status || undefined, q: q || undefined }), [status, q]);
  const rows = res.data?.results || [];
  const [busy, setBusy] = useState(null);
  const [choice, setChoice] = useState({});

  const run = async (id, fn, msg) => {
    setBusy(id);
    try { await fn(); toast.success(msg); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(null); }
  };

  return (
    <section className="panel flush">
      <div className="pad dp-row">
        <input className="ctl" placeholder="Search order no. or name" aria-label="Search shipments" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="ctl" aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {["awaiting_partner", "assigned", "out_for_delivery", "delivered"].map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
        </select>
      </div>
      {res.error ? <EmptyState icon="alert" title="Couldn't load shipments" text={res.error} />
        : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
        : rows.length === 0 ? <EmptyState icon="truck" title="No shipments" text="Shipments are created when a seller marks items as shipped." />
        : <div className="table-wrap"><table className="table">
          <thead><tr><th>Shipment</th><th>Seller</th><th>Status</th><th>Partner</th><th /></tr></thead>
          <tbody>{rows.map((s) => {
            const open = ["awaiting_partner", "assigned"].includes(s.status);
            return (
              <tr key={s.id}>
                <td><b>{s.order_code}</b><small className="muted block">{s.code} · {s.customer_name}</small></td>
                <td>{s.seller_name || "—"}</td>
                <td><StatusBadge status={s.status} />{s.otp_attempts >= 5 && <small className="block danger-text">Code locked</small>}</td>
                <td>{open && isSuper ? (
                  <select className="ctl" aria-label={`Partner for ${s.order_code}`} value={choice[s.id] ?? s.partner?.id ?? ""} onChange={(e) => setChoice({ ...choice, [s.id]: e.target.value })}>
                    <option value="">Select…</option>
                    {partners.filter((p) => p.is_active && p.is_available).map((p) => <option key={p.id} value={p.id}>{p.name} · {p.active_shipments}</option>)}
                  </select>
                ) : s.partner?.name || "—"}</td>
                <td className="right nowrap">
                  {open && isSuper && <button className="btn btn-primary btn-sm" disabled={busy === s.id || !(choice[s.id] || s.partner?.id)} onClick={() => run(s.id, () => adminApi.assignShipment(s.id, Number(choice[s.id] || s.partner.id)), "Partner assigned")}>{s.partner ? "Reassign" : "Assign"}</button>}
                  {isSuper && ["assigned", "out_for_delivery"].includes(s.status) && <button className="btn btn-outline btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.resetShipmentOtp(s.id), "New delivery code generated")}>Reset code</button>}
                </td>
              </tr>
            );
          })}</tbody>
        </table></div>}
    </section>
  );
}

function Partners({ res, isSuper }) {
  const toast = useToast();
  const all = Array.isArray(res.data) ? res.data : [];
  const pending = all.filter((p) => p.approval === "pending");
  const rows = all.filter((p) => p.approval !== "pending");
  const [rej, setRej] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); setForm(null); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  const f = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <>
      {isSuper && <div className="dp-row" style={{ marginBottom: ".75rem" }}><span className="muted small">Partners sign in at /delivery/login. Applicants can apply at /delivery/apply and appear below for review.</span><button className="btn btn-primary" onClick={() => setForm(BLANK)}>Onboard partner</button></div>}
      {pending.length > 0 && (
        <section className="panel" style={{ marginBottom: ".75rem" }}>
          <div className="panel-head"><div><h3>Applications to review ({pending.length})</h3><p className="muted small">Approved partners can go on duty and receive parcels.</p></div></div>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Applicant</th><th>Vehicle</th><th>Applied</th><th /></tr></thead>
            <tbody>{pending.map((p) => (
              <tr key={p.id}>
                <td><b>{p.name}</b><small className="muted block">{p.email} · {p.phone}</small></td>
                <td>{VEHICLES[p.vehicle_type]}{p.vehicle_number ? ` · ${p.vehicle_number}` : ""}</td>
                <td>{new Date(p.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</td>
                <td>{isSuper ? <div style={{ display: "flex", gap: ".4rem" }}>
                  <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => run(() => adminApi.updatePartner(p.id, { approval: "approved" }), "Partner approved")}>Approve</button>
                  <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => setRej({ id: p.id, name: p.name, note: "" })}>Reject</button>
                </div> : <span className="muted small">Full admins only</span>}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
      )}
      {rej && <ConfirmModal title={`Reject ${rej.name}?`} message="They'll be told their application was not approved. You can add a short reason." confirmLabel="Reject application" busy={busy}
        onClose={() => setRej(null)} onConfirm={() => run(async () => { await adminApi.updatePartner(rej.id, { approval: "rejected", approval_note: rej.note }); setRej(null); }, "Application rejected")}>
        <div className="adm-field"><label htmlFor="rj-note">Reason (optional)</label><input id="rj-note" className="ctl" maxLength={300} value={rej.note} onChange={(e) => setRej({ ...rej, note: e.target.value })} /></div>
      </ConfirmModal>}
      <section className="panel flush">
        {res.error ? <EmptyState icon="alert" title="Couldn't load partners" text={res.error} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="user" title="No delivery partners yet" text="Onboard one so sellers can assign parcels." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Partner</th><th>Vehicle</th><th>Duty</th><th>Active</th><th>Account</th></tr></thead>
            <tbody>{rows.map((p) => (
              <tr key={p.id}>
                <td><b>{p.name}</b>{p.approval === "rejected" && <span className="status adm-s-blocked" style={{ marginLeft: ".4rem" }}>Not approved</span>}{p.must_change_password && <span className="status" style={{ marginLeft: ".4rem" }}>Temp password</span>}<small className="muted block">{p.email} · {p.phone}</small></td>
                <td>{VEHICLES[p.vehicle_type]}{p.vehicle_number ? ` · ${p.vehicle_number}` : ""}</td>
                <td><span className={`status ${p.is_available ? "adm-s-active" : "adm-s-blocked"}`}>{p.is_available ? "On duty" : "Off duty"}</span></td>
                <td>{p.active_shipments}</td>
                <td>{isSuper ? <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => run(() => adminApi.updatePartner(p.id, { is_active: !p.is_active }), p.is_active ? "Partner disabled" : "Partner enabled")}>{p.is_active ? "Disable" : "Enable"}</button> : p.is_active ? "Active" : "Disabled"}</td>
              </tr>
            ))}</tbody>
          </table></div>}
      </section>
      {form && <ConfirmModal title="Onboard a delivery partner" message="Share this temporary password securely. The partner must set their own password the first time they sign in." confirmLabel="Create partner" busy={busy}
        confirmDisabled={!form.name.trim() || !form.email.trim() || !form.phone.trim() || !form.password}
        onClose={() => setForm(null)} onConfirm={() => run(() => adminApi.createPartner(form), "Partner created")}>
        <div className="adm-field"><label htmlFor="dp-name">Name</label><input id="dp-name" className="ctl" maxLength={150} value={form.name} onChange={f("name")} /></div>
        <div className="adm-field"><label htmlFor="dp-email">Email</label><input id="dp-email" className="ctl" type="email" value={form.email} onChange={f("email")} /></div>
        <div className="adm-field"><label htmlFor="dp-phone">Phone</label><input id="dp-phone" className="ctl" type="tel" value={form.phone} onChange={f("phone")} /></div>
        <div className="adm-field"><label htmlFor="dp-pass">Password</label><input id="dp-pass" className="ctl" type="password" autoComplete="new-password" value={form.password} onChange={f("password")} /></div>
        <div className="adm-field"><label htmlFor="dp-veh">Vehicle</label><select id="dp-veh" className="ctl" value={form.vehicle_type} onChange={f("vehicle_type")}>{Object.entries(VEHICLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div className="adm-field"><label htmlFor="dp-num">Vehicle number (optional)</label><input id="dp-num" className="ctl" maxLength={20} value={form.vehicle_number} onChange={f("vehicle_number")} /></div>
      </ConfirmModal>}
    </>
  );
}

export default function Delivery() {
  const { isSuper } = useOutletContext() || {};
  const [tab, setTab] = useState("live");
  const partnersRes = useAsync(() => adminApi.deliveryPartners(), []);
  const partners = Array.isArray(partnersRes.data) ? partnersRes.data : [];
  return (
    <>
      <PageHeader title="Delivery" subtitle="Partners, assignments and every parcel on the road" />
      <div className="tabs" role="tablist" style={{ marginBottom: ".75rem" }}>
        {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} className={`btn btn-sm ${tab === k ? "btn-primary" : "btn-outline"}`} onClick={() => setTab(k)} style={{ marginRight: ".4rem" }}>{label}</button>)}
      </div>
      {tab === "live" && <LiveMap />}
      {tab === "shipments" && <Shipments partners={partners} isSuper={!!isSuper} />}
      {tab === "partners" && <Partners res={partnersRes} isSuper={!!isSuper} />}
    </>
  );
}
