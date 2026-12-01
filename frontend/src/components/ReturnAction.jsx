import { useState } from "react";
import { Link } from "react-router-dom";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { parseApiError } from "../services/api.js";
import { returnsApi } from "../services/shop.js";
import { shortDate } from "../utils/format.js";
import "../styles/phase3b.css";

export const RETURN_REASONS = [
  ["damaged", "Arrived damaged"], ["defective", "Not working / defective"], ["wrong_item", "Wrong item received"],
  ["not_as_described", "Not as described"], ["no_longer_needed", "No longer needed"], ["other", "Other"],
];

const TONE = { requested: "wait", approved: "ok", received: "ok", completed: "ok", rejected: "bad", cancelled: "wait" };

function ReturnModal({ item, onClose, onDone }) {
  const toast = useToast();
  const [kind, setKind] = useState("refund");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    if (!reason) { setError("Please choose a reason."); return; }
    if (reason === "other" && !note.trim()) { setError("Please describe the problem."); return; }
    setBusy(true); setError("");
    try { const { data } = await returnsApi.request(item.id, { kind, reason, note }); toast.success(data.message); onDone(); }
    catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };
  return (
    <div className="overlay center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <form className="modal return-modal" role="dialog" aria-modal="true" aria-label="Return or replace" onSubmit={submit} noValidate>
        <h3>Return or replace</h3>
        <p className="muted">{item.name}</p>
        <div className="seg" role="radiogroup" aria-label="What would you like?">
          {[["refund", "Return for refund"], ["replacement", "Replacement"]].map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={kind === v} className={kind === v ? "on" : ""} onClick={() => setKind(v)}>{l}</button>
          ))}
        </div>
        <label htmlFor="rt-reason">Reason</label>
        <select id="rt-reason" className="ctl" value={reason} onChange={(e) => setReason(e.target.value)}>
          <option value="">Choose a reason…</option>
          {RETURN_REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <label htmlFor="rt-note">Details {reason !== "other" && <span className="muted">(optional)</span>}</label>
        <textarea id="rt-note" className="ctl" rows={3} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Tell the seller what went wrong" />
        {error && <p className="field-error">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn btn-outline" onClick={onClose} disabled={busy}>Close</button>
          <button className="btn btn-primary" disabled={busy}>{busy ? <><Spinner /> Sending…</> : "Send request"}</button>
        </div>
      </form>
    </div>
  );
}

/** Return button or status chip for one delivered order item. */
export default function ReturnAction({ item, onChanged }) {
  const [open, setOpen] = useState(false);
  const info = item.return_info;
  if (!info || item.status !== "delivered") return null;
  const r = info.request;
  return (
    <>
      {r && <Link to="/returns" className={`ret-chip ${TONE[r.status] || ""}`}>{r.kind === "replacement" ? "Replacement" : "Return"}: {r.status_label}</Link>}
      {info.can_request && <button type="button" className="rate-link as-btn" onClick={() => setOpen(true)} title={info.until ? `Until ${shortDate(info.until)}` : ""}>Return / replace</button>}
      {!info.can_request && !r && info.blocked_reason && <small className="muted ret-blocked">{info.blocked_reason}</small>}
      {open && <ReturnModal item={item} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onChanged?.(); }} />}
    </>
  );
}
