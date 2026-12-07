import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import Spinner from "../../components/Spinner.jsx";
import { useToast } from "../../components/Toast.jsx";
import { supportApi } from "../../services/admin.js";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import { useAsync } from "../../utils/hooks.js";

const CATEGORIES = [["delivery", "A delivery problem"], ["payment", "Earnings or payout"], ["other", "Something else"]];
const STATUS = { open: ["Open", "warn"], pending: ["Waiting for you", ""], resolved: ["Resolved", ""], closed: ["Closed", ""] };
const when = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** Delivery partner support: raise an issue with SmartCart (optionally about one of your orders) and follow the replies. */
export default function RiderHelp() {
  const toast = useToast();
  const [params] = useSearchParams();
  const preOrder = params.get("order") || "";
  const list = useAsync(() => supportApi.list(), []);
  const mine = useAsync(() => deliveryApi.shipments(), []);
  const orders = [...(mine.data?.active || []), ...(mine.data?.recent || [])].filter((x, i, a) => a.findIndex((y) => y.order_id === x.order_id) === i);
  const [view, setView] = useState(preOrder ? "new" : "list");
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState({ category: "delivery", subject: "", message: "", order_id: preOrder });
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (fn, ok) => { setBusy(true); try { const r = await fn(); toast.success(ok); return r; } catch (e) { toast.error(parseApiError(e).message); return null; } finally { setBusy(false); } };

  const create = async (e) => {
    e.preventDefault();
    const body = { ...form }; if (!body.order_id) delete body.order_id;
    const r = await run(() => supportApi.create(body), "Sent to SmartCart support");
    if (r) { setOpen(r.data); setView("thread"); setForm({ category: "delivery", subject: "", message: "", order_id: "" }); list.reload(); }
  };
  const show = async (id) => { try { setOpen((await supportApi.get(id)).data); setView("thread"); } catch (e) { toast.error(parseApiError(e).message); } };
  const send = async (e) => {
    e.preventDefault();
    const r = await run(() => supportApi.reply(open.id, { body: reply }), "Reply sent");
    if (r) { setOpen(r.data); setReply(""); list.reload(); }
  };

  return (
    <>
      <h1>Help &amp; support</h1>
      <div className="rd-chips" role="group" aria-label="Help sections">
        <button aria-pressed={view === "list" || view === "thread"} onClick={() => setView("list")}>My requests</button>
        <button aria-pressed={view === "new"} onClick={() => setView("new")}>Contact SmartCart</button>
      </div>

      {view === "new" && (
        <form className="rd-card" onSubmit={create}>
          <small className="muted">Tell us what's wrong. An admin will reply here, and you'll get a notification.</small>
          <label className="rd-label">What is it about?<select className="rd-input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>{CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label className="rd-label">Which delivery? (optional)
            <select className="rd-input" value={form.order_id} onChange={(e) => setForm({ ...form, order_id: e.target.value })}>
              <option value="">Not about one delivery</option>
              {preOrder && !orders.some((r) => String(r.order_id) === preOrder) && <option value={preOrder}>Order #{preOrder}</option>}
              {orders.map((r) => <option key={r.order_id} value={r.order_id}>{r.order_code}</option>)}
            </select></label>
          <label className="rd-label">Subject<input className="rd-input" maxLength={160} value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} placeholder="e.g. Customer isn't answering the phone" /></label>
          <label className="rd-label">Details<textarea className="rd-input" rows={4} maxLength={2000} value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} /></label>
          <button className="rd-btn big block" disabled={busy || form.subject.trim().length < 3 || form.message.trim().length < 5}>{busy ? <><Spinner /> Sending…</> : "Send to SmartCart"}</button>
        </form>
      )}

      {view === "list" && (
        list.error ? <div className="rd-card"><b className="rd-err">Couldn't load your requests</b><button className="rd-btn soft" onClick={list.reload}>Try again</button></div>
        : list.data && list.data.length === 0 ? <div className="rd-card rd-empty"><span>💬</span><b>No requests yet</b><small>If something goes wrong on a delivery, contact SmartCart from here.</small><button className="rd-btn soft" onClick={() => setView("new")}>Contact SmartCart</button></div>
        : <div className="rd-list">{(list.data || []).map((t) => {
          const [label, tone] = STATUS[t.status] || [t.status, ""];
          return <button key={t.id} className="rd-card" style={{ textAlign: "left", cursor: "pointer" }} onClick={() => show(t.id)}>
            <div className="rd-row"><b>{t.subject}</b><span className={`rd-pill ${tone}`}>{label}</span></div>
            <small className="muted">{t.order_code ? `${t.order_code} · ` : ""}{when(t.updated_at)}</small></button>;
        })}</div>
      )}

      {view === "thread" && open && (
        <>
          <button className="rd-btn line sm" onClick={() => setView("list")}>← All requests</button>
          <div className="rd-card"><div className="rd-row"><h3>{open.subject}</h3><span className={`rd-pill ${(STATUS[open.status] || [])[1] || ""}`}>{(STATUS[open.status] || [open.status])[0]}</span></div>
            {open.order_code && <small className="muted">About {open.order_code}</small>}</div>
          <div className="rd-list">{open.messages.map((m) => (
            <div key={m.id} className="rd-card" style={m.is_staff ? { borderColor: "var(--rd-p2)" } : undefined}>
              <small className="muted"><b>{m.is_staff ? "SmartCart support" : "You"}</b> · {when(m.created_at)}</small>
              <span style={{ whiteSpace: "pre-wrap" }}>{m.body}</span></div>
          ))}</div>
          {open.status !== "closed" && (
            <form className="rd-card" onSubmit={send}>
              <textarea className="rd-input" rows={3} maxLength={2000} placeholder="Write a reply…" aria-label="Reply" value={reply} onChange={(e) => setReply(e.target.value)} />
              <button className="rd-btn block" disabled={busy || reply.trim().length < 2}>Send reply</button>
            </form>
          )}
        </>
      )}
    </>
  );
}
