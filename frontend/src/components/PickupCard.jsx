import { useState } from "react";
import { useToast } from "./Toast.jsx";
import { parseApiError } from "../services/api.js";
import { deliveryApi } from "../services/shop.js";

const REASONS = [["customer_unavailable", "The customer was not available"], ["wrong_address", "Wrong address / can't find it"], ["item_not_ready", "Item not packed or ready"], ["refused_handover", "Customer wouldn't hand it over"], ["unreachable", "Phone unreachable"], ["other", "Another reason"]];

/** One customer return the rider must collect and take back to the seller. */
export default function PickupCard({ p, onChanged }) {
  const toast = useToast();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState({ open: false, reason: "customer_unavailable", note: "" });
  const go = async (fn, ok) => {
    setBusy(true);
    try { await fn(); toast.success(ok); setCode(""); setFail({ ...fail, open: false }); onChanged(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(false); }
  };
  const toCustomer = p.status === "assigned";
  const target = toCustomer ? p.customer : p.seller;
  return (
    <div className="rd-card rd-job">
      <div className="rd-row"><b>↩️ Return pickup · {p.order_code}</b><span className={`rd-pill ${toCustomer ? "warn" : ""}`}>{toCustomer ? "Collect from customer" : "Take to seller"}</span></div>
      <span>{p.item.name} × {p.item.quantity}</span>
      {toCustomer
        ? <>
            <small className="muted">📍 Collect from <b>{p.customer.name}</b>: {p.customer.address}</small>
            {p.customer.phone && <a className="rd-btn soft block" href={`tel:${p.customer.phone}`}>📞 Call {p.customer.name}</a>}
          </>
        : <small className="muted">🏬 Drop at <b>{p.seller.name}</b>: {p.seller.address || "address not set"}</small>}
      {target.map_url && <a className="rd-btn line block" href={target.map_url} target="_blank" rel="noreferrer">Open in Google Maps →</a>}
      {target.approximate && <small className="muted">The location was found from the address and may be slightly off.</small>}
      {p.failure && <small className="rd-err">Last attempt failed: {p.failure.label}</small>}

      {toCustomer && <>
        <small className="muted">Ask the customer for their 6-digit pickup code. They can see it under Returns in their account.</small>
        <input className="rd-input" style={{ font: "700 1.4rem var(--font-body)", letterSpacing: ".4rem", textAlign: "center" }} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="••••••" aria-label="Pickup code" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />
        <button className="rd-btn big block" disabled={busy || code.length !== 6} onClick={() => go(() => deliveryApi.collectPickup(p.id, code), "Item collected. Now take it to the seller.")}>{busy ? "Checking…" : "I collected the item"}</button>
        {!fail.open ? <button className="rd-btn line block" onClick={() => setFail({ ...fail, open: true })}>Couldn't collect it</button> : (
          <div className="rd-card">
            <select className="rd-input" aria-label="Reason" value={fail.reason} onChange={(e) => setFail({ ...fail, reason: e.target.value })}>{REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
            <input className="rd-input" placeholder="Short note (needed for 'another reason')" maxLength={200} value={fail.note} onChange={(e) => setFail({ ...fail, note: e.target.value })} />
            <button className="rd-btn big block" disabled={busy} onClick={() => go(() => deliveryApi.failPickup(p.id, { reason: fail.reason, note: fail.note }), "Reported. SmartCart will decide what happens next.")}>Report failed pickup</button>
          </div>
        )}
      </>}
      {!toCustomer && p.status === "in_transit" && <button className="rd-btn big block" disabled={busy} onClick={() => go(() => deliveryApi.deliverPickup(p.id), "Handed to the seller. Thank you!")}>{busy ? "Saving…" : "I handed it to the seller"}</button>}
      {p.status === "failed_attempt" && <small className="muted">Waiting for SmartCart to decide: retry or close this pickup.</small>}
    </div>
  );
}
