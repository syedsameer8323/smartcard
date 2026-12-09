import { useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import MapView from "../../components/MapView.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { compressImage } from "../../utils/image.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/delivery.css";
import "../../styles/central-delivery.css";

const TABS = [["dispatch", "Ready for pickup"], ["couriers", "Couriers"], ["cash", "Cash & payments"], ["live", "Live map"], ["shipments", "All shipments"], ["partners", "Partners"], ["economics", "Economics"]];
const VEHICLES = { bike: "Motorbike", scooter: "Scooter", bicycle: "Bicycle", van: "Van" };
const BLANK = { name: "", email: "", phone: "", password: "", vehicle_type: "bike", vehicle_number: "" };
const COURIERS = ["India Post", "Delhivery", "DTDC", "Blue Dart", "Ecom Express", "XpressBees", "Shadowfax"];
const time = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : "—");
const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "—");
const rs = (n) => `₹${Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** One end of a trip: who/where, with a warning when the pin is missing or only approximate. */
function Place({ title, d }) {
  return (
    <div className="dq-place">
      <b>{title}</b>
      <span><strong>{d.name}</strong></span>
      <span>{d.address || "No address"}</span>
      <span>
        {!d.point && <span className="dq-flag bad">No map pin</span>}
        {d.approximate && <span className="dq-flag">Pin found from the address</span>}
        {d.exact && <span className="dq-flag" style={{ background: "var(--ok)", color: "#fff" }}>Exact pin</span>}
        {d.map_url && <> <a href={d.map_url} target="_blank" rel="noreferrer">Open in Maps</a></>}
      </span>
    </div>
  );
}

/** Pickup and drop on one map, so you can see exactly what the rider will be sent to. */
function TripPreview({ s, onClose }) {
  const markers = [];
  if (s.pickup_details.point) markers.push({ key: "p", ...s.pickup_details.point, kind: "pickup", label: `Pickup: ${s.pickup_details.name}` });
  if (s.drop_details.point) markers.push({ key: "d", ...s.drop_details.point, kind: "destination", label: `Drop: ${s.drop_details.name}` });
  return (
    <div className="overlay center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" style={{ width: "min(720px,100%)", textAlign: "left", alignItems: "stretch" }} role="dialog" aria-modal="true" aria-label="Pickup and drop preview">
        <h3>{s.order_code} · pickup and drop</h3>
        {markers.length > 0 ? <MapView markers={markers} height={280} fitKey={`${s.id}`} /> : <p className="muted">Neither end has a map pin yet. Use the addresses below.</p>}
        <div className="dq-route"><Place title="Pickup" d={s.pickup_details} /><Place title="Drop" d={s.drop_details} /></div>
        {s.distance_km != null && <small className="muted">About {Math.round(s.distance_km)} km in a straight line.</small>}
        <div className="modal-actions"><button className="btn btn-outline" onClick={onClose}>Close</button></div>
      </div>
    </div>
  );
}

function CourierForm({ s, busy, onSubmit, onCancel }) {
  const [f, setF] = useState({ courier_name: "", tracking_number: "", tracking_url: "", expected_delivery: "", courier_cost: "" });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="courier-form" style={{ borderRadius: 10 }}>
      <div className="adm-field"><label htmlFor={`cn-${s.id}`}>Courier company</label>
        <input id={`cn-${s.id}`} className="ctl" list="courier-list" value={f.courier_name} onChange={set("courier_name")} placeholder="e.g. Delhivery" />
        <datalist id="courier-list">{COURIERS.map((c) => <option key={c} value={c} />)}</datalist></div>
      <div className="adm-field"><label htmlFor={`tn-${s.id}`}>Tracking number</label><input id={`tn-${s.id}`} className="ctl" value={f.tracking_number} onChange={set("tracking_number")} /></div>
      <div className="adm-field"><label htmlFor={`cc-${s.id}`}>Courier charge (₹)</label><input id={`cc-${s.id}`} className="ctl" inputMode="decimal" value={f.courier_cost} onChange={set("courier_cost")} placeholder="What SmartCart pays" /></div>
      <div className="adm-field"><label htmlFor={`tu-${s.id}`}>Tracking link (optional)</label><input id={`tu-${s.id}`} className="ctl" inputMode="url" value={f.tracking_url} onChange={set("tracking_url")} placeholder="https://" /></div>
      <div className="adm-field"><label htmlFor={`ed-${s.id}`}>Expected delivery (optional)</label><input id={`ed-${s.id}`} className="ctl" type="date" value={f.expected_delivery} onChange={set("expected_delivery")} /></div>
      <div style={{ display: "flex", gap: ".5rem", alignItems: "end" }}>
        <button className="btn btn-primary" disabled={busy || !f.courier_name || !f.tracking_number} onClick={() => { const b = { ...f }; Object.keys(b).forEach((k) => !b[k] && delete b[k]); onSubmit(b); }}>Book and ship</button>
        <button className="btn btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

/** Shared "do it, toast it, reload it" helper. */
function useRun(reload) {
  const toast = useToast();
  const [busy, setBusy] = useState(null);
  const run = async (id, fn, msg) => {
    setBusy(id);
    try { const r = await fn(); toast.success(r?.data?.message || msg); reload(); return true; }
    catch (e) { toast.error(errorText(e)); return false; } finally { setBusy(null); }
  };
  return [busy, run];
}

function Dispatch({ isSuper }) {
  const res = useAsync(() => adminApi.deliveryShipments({ status: "open" }), []);
  const rows = res.data?.results || [];
  const [busy, run] = useRun(res.reload);
  const [choice, setChoice] = useState({});
  const [courierFor, setCourierFor] = useState(null);
  const [preview, setPreview] = useState(null);
  const [showAll, setShowAll] = useState({});
  const partners = useAsync(() => adminApi.deliveryPartners(), []);
  const everyone = (Array.isArray(partners.data) ? partners.data : []).filter((p) => p.is_active && p.is_available && p.approval === "approved");

  useEffect(() => {
    const t = window.setInterval(() => !document.hidden && res.reload(), 20000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (res.error) return <EmptyState icon="alert" title="Couldn't load the queue" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />;
  if (res.loading && !res.data) return <Skeleton className="sk-hero" />;
  if (rows.length === 0) return <EmptyState icon="truck" title="Nothing waiting" text="When a seller packs an order and marks it ready, it shows up here for you to send a rider or book a courier." />;
  const waiting = rows.filter((s) => s.status === "awaiting_partner").length;

  return (
    <>
      {preview && <TripPreview s={preview} onClose={() => setPreview(null)} />}
      <p className="muted small" style={{ marginTop: 0 }}>{waiting} parcel{waiting === 1 ? "" : "s"} waiting. Check the pickup and drop, then send the nearest rider, or book a courier when the parcel is far or nobody is nearby.</p>
      <div className="dq-list">
        {rows.map((s) => {
          const list = showAll[s.id] ? everyone.map((p) => ({ ...p, distance_km: null })) : s.eligible_partners;
          const pid = choice[s.id] ?? s.partner?.id ?? "";
          const problems = !s.pickup_details.point && !s.pickup_details.address;
          return (
            <article key={s.id} className={`dq-card ${s.needs_courier ? "warn" : ""}`}>
              <div className="dq-head">
                <div><b>{s.order_code}</b> <StatusBadge status={s.status} /><span className={`mode-chip ${s.mode === "courier" ? "courier" : ""}`}>{s.mode === "courier" ? "Courier" : "Local"}{s.distance_km != null ? ` · ${Math.round(s.distance_km)} km` : ""}</span>
                  <small className="muted block">{s.store_name} → {s.customer_name} · ready {when(s.ready_for_pickup_at)}</small>
                  <small className="muted block">{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</small></div>
                <div>{s.payment_method === "cod" ? <span className="dq-cash">Cash on delivery</span> : <span className="mode-chip">Prepaid</span>}</div>
              </div>
              <div className="dq-route"><Place title="Pickup" d={s.pickup_details} /><Place title="Drop" d={s.drop_details} /></div>
              {problems && <small className="rd-err" style={{ color: "var(--err)" }}>The seller hasn't set a pickup location, so a rider can't be sent yet. Ask {s.store_name} to set it under Pickups & delivery.</small>}
              {s.needs_courier && <small style={{ color: "var(--amber)" }}><b>{s.mode === "courier" ? "Too far for a local rider." : "No rider on duty within range."}</b> Book a courier for this parcel.</small>}
              {s.status === "failed_attempt" && <small style={{ color: "var(--err)" }}><b>Delivery failed (attempt {s.delivery_attempts}):</b> {s.failure?.label}{s.failure?.note ? `, "${s.failure.note}"` : ""}. {s.partner?.name || "The rider"} still has the parcel.</small>}
              {s.status === "returning" && <small>Going back to <b>{s.store_name}</b>. Waiting for the seller to confirm it arrived; then the order is cancelled, stock restored{s.payment_method === "cod" ? "" : " and the customer refunded"}.</small>}
              {s.status === "assigned" && s.partner && <small>Assigned to <b>{s.partner.name}</b>{s.partner.phone ? ` · ${s.partner.phone}` : ""}. Waiting for pickup.</small>}
              {isSuper && s.status === "failed_attempt" && (
                <div className="dq-actions">
                  {s.delivery_attempts < 2 && <button className="btn btn-primary btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.retryDelivery(s.id), "Sent out again with a new delivery code")}>Try again{s.partner ? ` (${s.partner.name})` : ""}</button>}
                  <button className="btn btn-outline btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.returnToSeller(s.id), "Parcel is going back to the seller")}>Return to seller</button>
                  <small className="muted">{s.delivery_attempts >= 2 ? "Already tried twice. " : ""}If nobody decides, it goes back automatically.</small>
                </div>
              )}
              {isSuper && s.status === "returning" && (
                <div className="dq-actions">
                  <button className="btn btn-primary btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.returnReceived(s.id), "Marked as back with the seller. Order cancelled.")}>Parcel is back with the seller</button>
                </div>
              )}
              {isSuper && (s.status === "awaiting_partner" || s.status === "assigned") && (
                <div className="dq-actions">
                  <button className="btn btn-outline btn-sm" onClick={() => setPreview(s)}>Preview trip</button>
                  {s.mode !== "courier" && s.status === "awaiting_partner" && <button className="btn btn-primary btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.autoAssignShipment(s.id), "Done")}>Auto-assign nearest rider</button>}
                  {s.mode !== "courier" && (
                    <>
                      <select className="ctl" aria-label={`Rider for ${s.order_code}`} value={pid} onChange={(e) => setChoice({ ...choice, [s.id]: e.target.value })}>
                        <option value="">{list.length ? "Choose a rider…" : "No rider in range"}</option>
                        {list.map((p) => <option key={p.id} value={p.id}>{p.name}{p.distance_km != null ? ` · ${p.distance_km} km away` : ""} · {p.active_shipments} active</option>)}
                      </select>
                      <button className="btn btn-outline btn-sm" disabled={busy === s.id || !pid} onClick={() => run(s.id, () => adminApi.assignShipment(s.id, Number(pid)), "Rider assigned")}>{s.partner ? "Reassign" : "Assign"}</button>
                      <label className="muted small"><input type="checkbox" checked={!!showAll[s.id]} onChange={(e) => setShowAll({ ...showAll, [s.id]: e.target.checked })} /> include riders out of range</label>
                    </>
                  )}
                  <button className={`btn ${s.needs_courier ? "btn-primary" : "btn-outline"} btn-sm`} onClick={() => setCourierFor(courierFor === s.id ? null : s.id)}>Book courier</button>
                </div>
              )}
              {courierFor === s.id && <CourierForm s={s} busy={busy === s.id} onCancel={() => setCourierFor(null)} onSubmit={async (b) => { if (await run(s.id, () => adminApi.bookCourier(s.id, b), "Courier booked. The customer can see the tracking number.")) setCourierFor(null); }} />}
            </article>
          );
        })}
      </div>
    </>
  );
}

/** Parcels with a courier: delivery proof, customer confirmation, disputes, and paying the courier. */
function Couriers({ isSuper }) {
  const res = useAsync(() => adminApi.deliveryShipments({ status: "in_transit" }), []);
  const rows = res.data?.results || [];
  const [busy, run] = useRun(res.reload);
  const toast = useToast();
  const [proofFor, setProofFor] = useState(null);
  const [proof, setProof] = useState({ url: "", note: "", uploading: false });
  const choose = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setProof((p) => ({ ...p, uploading: true }));
    try { const { data } = await adminApi.uploadDeliveryProof(await compressImage(file)); setProof((p) => ({ ...p, url: data.url, uploading: false })); }
    catch (err) { toast.error(errorText(err)); setProof((p) => ({ ...p, uploading: false })); }
  };
  if (res.error) return <EmptyState icon="alert" title="Couldn't load couriers" text={res.error} />;
  if (res.loading && !res.data) return <Skeleton className="sk-hero" />;
  if (rows.length === 0) return <EmptyState icon="truck" title="No parcels with couriers" text="Parcels you book with a courier appear here until they are delivered." />;
  return (
    <div className="dq-list">
      {rows.map((s) => (
        <article key={s.id} className="dq-card">
          <div className="dq-head">
            <div><b>{s.order_code}</b> <StatusBadge status={s.status} />
              <small className="muted block">{s.courier?.name} · {s.courier?.tracking_number}{s.courier?.tracking_url && <> · <a href={s.courier.tracking_url} target="_blank" rel="noreferrer">track</a></>}{s.courier?.expected_delivery ? ` · by ${new Date(`${s.courier.expected_delivery}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}` : ""}</small>
              <small className="muted block">{s.store_name} → {s.customer_name} · courier charge {rs(s.courier_payment?.cost)}{s.courier_payment?.paid_at ? " (paid)" : ""}</small></div>
            {s.cod ? <span className="dq-cash">Courier collects {rs(s.cod.amount)}</span> : <span className="mode-chip">Prepaid</span>}
          </div>
          <div className="dq-route"><Place title="Pickup" d={s.pickup_details} /><Place title="Drop" d={s.drop_details} /></div>
          {s.claim && !s.claim.disputed_at && <small>Delivery reported with <a href={s.claim.proof_url} target="_blank" rel="noreferrer">proof</a>. Waiting for the customer to confirm; it completes on its own on {new Date(s.claim.auto_confirm_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })} if they don't reply.</small>}
          {s.claim?.disputed_at && <small style={{ color: "var(--err)" }}>Customer disputes: "{s.claim.dispute_reason}". <a href={s.claim.proof_url} target="_blank" rel="noreferrer">See the proof you sent</a>.</small>}
          {isSuper && (
            <div className="dq-actions">
              {(!s.claim || s.claim.disputed_at) && !s.claim?.disputed_at && <button className="btn btn-primary btn-sm" onClick={() => { setProof({ url: "", note: "", uploading: false }); setProofFor(s.id); }}>Courier delivered it (add proof)</button>}
              {s.claim?.disputed_at && <>
                <button className="btn btn-primary btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.resolveCourier(s.id, { outcome: "delivered" }), "Marked as delivered")}>It was delivered</button>
                <button className="btn btn-outline btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.resolveCourier(s.id, { outcome: "not_delivered", note: "Rejected after review" }), "Claim rejected")}>Not delivered</button>
              </>}
              {!s.claim && <button className="btn btn-outline btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.courierDelivered(s.id), "Marked as delivered")}>Force delivered</button>}
              {!s.claim && <button className="btn btn-outline btn-sm" disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.returnToSeller(s.id, { reason: "Courier is returning the parcel" }), "Parcel is going back to the seller")}>Courier is returning it</button>}
            </div>
          )}
          {proofFor === s.id && (
            <div className="courier-form" style={{ borderRadius: 10 }}>
              <div className="adm-field"><label htmlFor={`pf-${s.id}`}>Proof of delivery (required)</label>
                <input id={`pf-${s.id}`} className="ctl" type="file" accept="image/jpeg,image/png,image/webp" onChange={choose} />
                <small className="muted">A screenshot of the courier's "Delivered" status, or the signed receipt.</small>
                {proof.uploading && <small className="muted">Uploading…</small>}
                {proof.url && <a href={proof.url} target="_blank" rel="noreferrer"><img src={proof.url} alt="Proof preview" style={{ maxHeight: 90, borderRadius: 8, marginTop: ".3rem" }} /></a>}</div>
              <div className="adm-field"><label htmlFor={`pn-${s.id}`}>Note (optional)</label><input id={`pn-${s.id}`} className="ctl" maxLength={300} value={proof.note} onChange={(e) => setProof({ ...proof, note: e.target.value })} placeholder="e.g. Signed by the customer" />
                <small className="muted">The customer is asked to confirm. If they don't answer or object, it completes automatically after 3 days.</small></div>
              <div style={{ display: "flex", gap: ".5rem", alignItems: "end" }}>
                <button className="btn btn-primary" disabled={busy === s.id || !proof.url} onClick={async () => { if (await run(s.id, () => adminApi.claimCourierDelivered(s.id, { proof_url: proof.url, note: proof.note }), "Sent. We've asked the customer to confirm receipt.")) setProofFor(null); }}>Send for confirmation</button>
                <button className="btn btn-ghost" onClick={() => setProofFor(null)}>Cancel</button>
              </div>
            </div>
          )}
        </article>
      ))}
    </div>
  );
}

/** Money to get back (cash on delivery) and money to pay out (couriers). Riders' payouts are under Partners. */
function Cash({ isSuper }) {
  const cash = useAsync(() => adminApi.deliveryShipments({ cash: "pending" }), []);
  const unpaid = useAsync(() => adminApi.deliveryShipments({ courier: "unpaid" }), []);
  const reload = () => { cash.reload(); unpaid.reload(); };
  const [busy, run] = useRun(reload);
  const [ask, setAsk] = useState(null);
  const cashRows = cash.data?.results || [];
  const unpaidRows = unpaid.data?.results || [];
  const total = cashRows.reduce((n, s) => n + Number(s.cod?.amount || 0), 0);
  return (
    <>
      {ask && (
        <ConfirmModal title={ask.kind === "cash" ? `Cash received for ${ask.s.order_code}` : `Pay courier for ${ask.s.order_code}`}
          message={ask.kind === "cash" ? `Use this once ${ask.s.cod?.held_by === "courier" ? ask.s.courier?.name : ask.s.partner?.name || "the rider"} has handed ${rs(ask.s.cod?.amount)} back to SmartCart.` : "Use this after you've paid the courier. You can correct the charge to match their invoice."}
          confirmLabel={ask.kind === "cash" ? "Mark cash received" : "Mark courier paid"} busy={busy === ask.s.id} onClose={() => setAsk(null)}
          onConfirm={async () => { const body = ask.kind === "cash" ? { reference: ask.ref } : { reference: ask.ref, amount: ask.amount }; if (await run(ask.s.id, () => (ask.kind === "cash" ? adminApi.receiveCod : adminApi.payCourier)(ask.s.id, body), ask.kind === "cash" ? "Cash recorded" : "Courier payment recorded")) setAsk(null); }}>
          {ask.kind === "courier" && <div className="adm-field"><label htmlFor="cp-a">Courier charge (₹)</label><input id="cp-a" className="ctl" inputMode="decimal" value={ask.amount} onChange={(e) => setAsk({ ...ask, amount: e.target.value })} /></div>}
          <div className="adm-field"><label htmlFor="cp-r">Reference (optional)</label><input id="cp-r" className="ctl" maxLength={120} value={ask.ref} onChange={(e) => setAsk({ ...ask, ref: e.target.value })} placeholder={ask.kind === "cash" ? "Deposit / UPI reference" : "UTR / invoice number"} /></div>
        </ConfirmModal>
      )}
      <section className="panel" style={{ marginBottom: ".75rem" }}>
        <div className="panel-head"><div><h3>Cash on delivery to get back ({rs(total)})</h3><p className="muted small">Riders and couriers collect cash from customers. It belongs to SmartCart, so record it here when it is handed back.</p></div></div>
        {cash.loading && !cash.data ? <div className="pad"><Skeleton className="sk-hero" /></div> : cashRows.length === 0 ? <p className="muted" style={{ padding: "0 1rem 1rem" }}>No cash outstanding.</p> : (
          <div className="table-wrap"><table className="table"><thead><tr><th>Order</th><th>Held by</th><th>Amount</th><th>Delivered</th><th /></tr></thead>
            <tbody>{cashRows.map((s) => (
              <tr key={s.id}><td><b>{s.order_code}</b><small className="muted block">{s.store_name}</small></td>
                <td>{s.cod.held_by === "courier" ? `${s.courier?.name || "Courier"} (courier)` : s.partner?.name || "Rider"}</td>
                <td><b>{rs(s.cod.amount)}</b></td><td>{when(s.delivered_at)}</td>
                <td className="right">{isSuper && <button className="btn btn-primary btn-sm" onClick={() => setAsk({ kind: "cash", s, ref: "" })}>Mark received</button>}</td></tr>
            ))}</tbody></table></div>
        )}
      </section>
      <section className="panel">
        <div className="panel-head"><div><h3>Couriers to pay</h3><p className="muted small">SmartCart pays the courier for every parcel it books.</p></div></div>
        {unpaid.loading && !unpaid.data ? <div className="pad"><Skeleton className="sk-hero" /></div> : unpaidRows.length === 0 ? <p className="muted" style={{ padding: "0 1rem 1rem" }}>No unpaid couriers.</p> : (
          <div className="table-wrap"><table className="table"><thead><tr><th>Order</th><th>Courier</th><th>Charge</th><th>Status</th><th /></tr></thead>
            <tbody>{unpaidRows.map((s) => (
              <tr key={s.id}><td><b>{s.order_code}</b></td><td>{s.courier?.name}<small className="muted block">{s.courier?.tracking_number}</small></td>
                <td>{Number(s.courier_payment?.cost) > 0 ? rs(s.courier_payment.cost) : <span className="muted">not entered</span>}</td><td><StatusBadge status={s.status} /></td>
                <td className="right">{isSuper && <button className="btn btn-primary btn-sm" onClick={() => setAsk({ kind: "courier", s, ref: "", amount: String(s.courier_payment?.cost || "") })}>Mark paid</button>}</td></tr>
            ))}</tbody></table></div>
        )}
      </section>
    </>
  );
}

function Economics() {
  const [days, setDays] = useState("30");
  const res = useAsync(() => adminApi.deliveryEconomics({ days }), [days]);
  const d = res.data;
  const Stat = ({ label, value, hint, tone }) => <div className={`dq-stat ${tone || ""}`}><b>{value}</b><small>{label}</small>{hint && <small>{hint}</small>}</div>;
  return (
    <>
      <div className="dp-row" style={{ marginBottom: ".75rem" }}>
        <span className="muted small">Customers pay no shipping, so delivery must be paid for by seller commission (and the optional per-parcel seller fee).</span>
        <select className="ctl" aria-label="Period" value={days} onChange={(e) => setDays(e.target.value)}><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="0">All time</option></select>
      </div>
      {res.error ? <EmptyState icon="alert" title="Couldn't load" text={res.error} /> : !d ? <Skeleton className="sk-hero" /> : (
        <>
          <div className="dq-stats">
            <Stat label="Parcels delivered" value={d.parcels} hint={`${d.local_parcels} by rider · ${d.courier_parcels} by courier`} />
            <Stat label="Revenue from delivered sales" value={rs(d.revenue)} hint={`commission ${rs(d.commission)} + seller fees ${rs(d.seller_delivery_fees)}`} />
            <Stat label="Delivery costs" value={rs(d.delivery_costs)} hint={`riders ${rs(d.rider_fees)} + couriers ${rs(d.courier_costs)}${d.returned_parcels ? ` + ${d.returned_parcels} returned parcel${d.returned_parcels > 1 ? "s" : ""} ${rs(d.returned_cost)}` : ""}`} />
            <Stat label={d.net >= 0 ? "Left after delivery costs" : "Lost on delivery"} value={rs(d.net)} tone={d.net >= 0 ? "good" : "bad"} />
          </div>
          <section className="panel pad" style={{ marginTop: ".75rem" }}>
            <h3 style={{ marginTop: 0 }}>Per parcel</h3>
            <p style={{ margin: 0 }}>Earns <b>{rs(d.per_parcel.revenue)}</b>, costs <b>{rs(d.per_parcel.cost)}</b> to deliver, leaves <b>{rs(d.per_parcel.net)}</b>.</p>
            {d.parcels > 0 && d.per_parcel.net < 0 && <p className="muted small">Delivery costs more than it earns. Raise the seller commission, set a per-parcel seller delivery fee, lower the rider fee, or send fewer parcels by courier (Settings).</p>}
          </section>
          <div className="dq-stats" style={{ marginTop: ".75rem" }}>
            <Stat label="Still to pay riders" value={rs(d.to_pay.riders)} hint="see Partners" />
            <Stat label="Still to pay couriers" value={rs(d.to_pay.couriers)} hint="see Cash & payments" />
            <Stat label="Cash to get back" value={rs(d.cash_to_receive.total)} hint={`riders ${rs(d.cash_to_receive.from_riders)} · couriers ${rs(d.cash_to_receive.from_couriers)}`} />
          </div>
          <small className="muted block" style={{ marginTop: ".5rem" }}>Commission here is the seller commission rate applied to delivered items, before any returns.</small>
        </>
      )}
    </>
  );
}

function Shipments({ isSuper }) {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const res = useAsync(() => adminApi.deliveryShipments({ status: status || undefined, q: q || undefined }), [status, q]);
  const rows = res.data?.results || [];
  const [busy, run] = useRun(res.reload);
  const [preview, setPreview] = useState(null);
  return (
    <section className="panel flush">
      {preview && <TripPreview s={preview} onClose={() => setPreview(null)} />}
      <div className="pad dp-row">
        <input className="ctl" placeholder="Search order no. or name" aria-label="Search shipments" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="ctl" aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {["awaiting_partner", "assigned", "out_for_delivery", "in_transit", "delivered", "failed_attempt", "returning", "returned"].map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
        </select>
      </div>
      {res.error ? <EmptyState icon="alert" title="Couldn't load shipments" text={res.error} />
        : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
        : rows.length === 0 ? <EmptyState icon="truck" title="No shipments" text="Shipments are created when a seller marks items as packed and ready." />
        : <div className="table-wrap"><table className="table">
          <thead><tr><th>Shipment</th><th>Seller</th><th>Status</th><th>Carried by</th><th /></tr></thead>
          <tbody>{rows.map((s) => (
            <tr key={s.id}>
              <td><b>{s.order_code}</b><small className="muted block">{s.code} · {s.customer_name}</small></td>
              <td>{s.store_name || s.seller_name || "—"}</td>
              <td><StatusBadge status={s.status} /><span className={`mode-chip ${s.mode === "courier" ? "courier" : ""}`}>{s.mode === "courier" ? "Courier" : "Local"}{s.distance_km != null ? ` · ${Math.round(s.distance_km)} km` : ""}</span>{s.otp_attempts >= 5 && <small className="block danger-text">Code locked</small>}</td>
              <td>{s.mode === "courier" ? (s.courier ? <span>{s.courier.name}<small className="muted block">{s.courier.tracking_number}</small></span> : <span className="muted">Not booked yet</span>) : <span>{s.partner?.name || "—"}</span>}</td>
              <td className="right nowrap">
                <button className="btn btn-outline btn-sm" onClick={() => setPreview(s)}>Trip</button>
                {isSuper && ["assigned", "out_for_delivery"].includes(s.status) && <button className="btn btn-outline btn-sm" style={{ marginLeft: ".4rem" }} disabled={busy === s.id} onClick={() => run(s.id, () => adminApi.resetShipmentOtp(s.id), "New delivery code generated")}>Reset code</button>}
              </td>
            </tr>
          ))}</tbody></table></div>}
    </section>
  );
}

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
    if (s.pickup && (picked === s.id || (rows || []).length === 1)) list.push({ key: `u${s.id}`, ...s.pickup, kind: "pickup", label: `Pickup: ${s.order_code}` });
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
            <small className="muted block">ETA {time(s.eta)}{s.is_demo ? " · demo route" : ""}{!s.location ? " · no signal yet" : s.last_ping_at ? ` · seen ${Math.max(0, Math.round((Date.now() - new Date(s.last_ping_at).getTime()) / 1000))}s ago` : ""}</small>
          </button>
        ))}
      </div>
    </div>
  );
}

function Partners({ res, isSuper }) {
  const toast = useToast();
  const all = Array.isArray(res.data) ? res.data : [];
  const pending = all.filter((p) => p.approval === "pending");
  const rows = all.filter((p) => p.approval !== "pending");
  const [rej, setRej] = useState(null);
  const [pay, setPay] = useState(null);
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
      {pay && <ConfirmModal title={`Record a payout to ${pay.name}`} message={`Use this after you've paid them (UPI or bank transfer). They currently have ₹${pay.owed} to be paid.`} confirmLabel="Record payout" busy={busy}
        onClose={() => setPay(null)} onConfirm={() => run(async () => { await adminApi.payPartner(pay.id, { amount: pay.amount, reference: pay.reference }); setPay(null); }, "Payout recorded")}>
        <div className="adm-field"><label htmlFor="po-a">Amount paid (₹)</label><input id="po-a" className="ctl" inputMode="decimal" value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="po-r">Reference (optional)</label><input id="po-r" className="ctl" maxLength={120} value={pay.reference} onChange={(e) => setPay({ ...pay, reference: e.target.value })} placeholder="UPI / transaction ID" /></div>
      </ConfirmModal>}
      {rej && <ConfirmModal title={`Reject ${rej.name}?`} message="They'll be told their application was not approved. You can add a short reason." confirmLabel="Reject application" busy={busy}
        onClose={() => setRej(null)} onConfirm={() => run(async () => { await adminApi.updatePartner(rej.id, { approval: "rejected", approval_note: rej.note }); setRej(null); }, "Application rejected")}>
        <div className="adm-field"><label htmlFor="rj-note">Reason (optional)</label><input id="rj-note" className="ctl" maxLength={300} value={rej.note} onChange={(e) => setRej({ ...rej, note: e.target.value })} /></div>
      </ConfirmModal>}
      <section className="panel flush">
        {res.error ? <EmptyState icon="alert" title="Couldn't load partners" text={res.error} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="user" title="No delivery partners yet" text="Onboard one so sellers can assign parcels." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Partner</th><th>Vehicle</th><th>Duty</th><th>Active</th><th>Owed to partner</th><th>Cash to hand back</th><th>Account</th></tr></thead>
            <tbody>{rows.map((p) => (
              <tr key={p.id}>
                <td><b>{p.name}</b>{p.approval === "rejected" && <span className="status adm-s-blocked" style={{ marginLeft: ".4rem" }}>Not approved</span>}{p.must_change_password && <span className="status" style={{ marginLeft: ".4rem" }}>Temp password</span>}<small className="muted block">{p.email} · {p.phone}</small></td>
                <td>{VEHICLES[p.vehicle_type]}{p.vehicle_number ? ` · ${p.vehicle_number}` : ""}</td>
                <td><span className={`status ${p.is_available ? "adm-s-active" : "adm-s-blocked"}`}>{p.is_available ? "On duty" : "Off duty"}</span></td>
                <td>{p.active_shipments}</td>
                <td><b>₹{Number(p.owed || 0).toLocaleString("en-IN")}</b><small className="muted block">earned ₹{Number(p.earned || 0).toLocaleString("en-IN")} · paid ₹{Number(p.paid || 0).toLocaleString("en-IN")}</small>
                  {isSuper && p.owed > 0 && <button className="btn btn-primary btn-sm" style={{ marginTop: ".3rem" }} disabled={busy} onClick={() => setPay({ id: p.id, name: p.name, owed: p.owed, amount: String(p.owed), reference: "" })}>Record payout</button>}</td>
                <td>{Number(p.cash_held) > 0 ? <b>₹{Number(p.cash_held).toLocaleString("en-IN")}</b> : <span className="muted">—</span>}{Number(p.cash_held) > 0 && <small className="muted block">cash on delivery they still hold</small>}</td>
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
  const [tab, setTab] = useState("dispatch");
  const partnersRes = useAsync(() => adminApi.deliveryPartners(), []);
  return (
    <>
      <PageHeader title="Delivery" subtitle="SmartCart assigns riders, books couriers, and handles the cash and the payments" />
      <div className="tabs" role="tablist" style={{ marginBottom: ".75rem" }}>
        {TABS.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} className={`btn btn-sm ${tab === k ? "btn-primary" : "btn-outline"}`} onClick={() => setTab(k)} style={{ marginRight: ".4rem", marginBottom: ".3rem" }}>{label}</button>)}
      </div>
      {tab === "dispatch" && <Dispatch isSuper={!!isSuper} />}
      {tab === "couriers" && <Couriers isSuper={!!isSuper} />}
      {tab === "cash" && <Cash isSuper={!!isSuper} />}
      {tab === "live" && <LiveMap />}
      {tab === "shipments" && <Shipments isSuper={!!isSuper} />}
      {tab === "partners" && <Partners res={partnersRes} isSuper={!!isSuper} />}
      {tab === "economics" && <Economics />}
    </>
  );
}
