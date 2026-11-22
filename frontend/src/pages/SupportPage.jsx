import { useState } from "react";
import TicketThread from "../components/TicketThread.jsx";
import { useToast } from "../components/Toast.jsx";
import { EmptyState, PageHeader, Skeleton } from "../components/ui.jsx";
import { errorText, supportApi } from "../services/admin.js";
import { useAsync } from "../utils/hooks.js";

const STATUS = { open: "Open", pending: "Waiting for your reply", resolved: "Resolved", closed: "Closed" };
const CATEGORIES = [["order", "An order"], ["payment", "A payment"], ["refund", "A refund"], ["seller", "A seller or my store"], ["other", "Something else"]];
const fmt = (iso) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

/** Help & support for customers and sellers (same page, shown inside each role's layout). */
export default function SupportPage() {
  const toast = useToast();
  const list = useAsync(() => supportApi.list(), []);
  const tickets = Array.isArray(list.data) ? list.data : [];
  const [openId, setOpenId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);

  const show = async (id) => {
    setOpenId(id);
    setDetail(null);
    try { const { data } = await supportApi.get(id); setDetail(data); } catch (e) { toast.error(errorText(e)); }
  };
  const create = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const orderDigits = form.order.replace(/\D/g, "");
      const { data } = await supportApi.create({ subject: form.subject, message: form.message, category: form.category, order_id: orderDigits ? Number(orderDigits) : undefined });
      toast.success("Request sent. We'll reply here.");
      setForm(null);
      list.reload();
      setOpenId(data.id);
      setDetail(data);
    } catch (err) { toast.error(errorText(err)); } finally { setBusy(false); }
  };
  const reply = async (body) => {
    try { const { data } = await supportApi.reply(openId, { body }); setDetail(data); list.reload(); }
    catch (e) { toast.error(errorText(e)); throw e; }
  };

  return (
    <div className="container" style={{ paddingTop: "1rem", paddingBottom: "2rem" }}>
      <PageHeader title="Help & support" subtitle="Ask us about an order, payment or refund" actions={<button className="btn btn-primary" onClick={() => setForm({ subject: "", category: "order", order: "", message: "" })}>New request</button>} />
      {form && (
        <form className="panel" onSubmit={create} style={{ marginBottom: "1rem" }}>
          <div className="adm-field"><label htmlFor="sp-sub">Subject</label><input id="sp-sub" className="ctl" maxLength={160} value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></div>
          <div className="adm-field"><label htmlFor="sp-cat">This is about</label><select id="sp-cat" className="ctl" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>{CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
          <div className="adm-field"><label htmlFor="sp-ord">Order number (optional)</label><input id="sp-ord" className="ctl" inputMode="numeric" placeholder="e.g. 123" value={form.order} onChange={(e) => setForm({ ...form, order: e.target.value })} /></div>
          <div className="adm-field"><label htmlFor="sp-msg">Describe the problem</label><textarea id="sp-msg" className="ctl" rows={4} maxLength={2000} value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} /></div>
          <div className="adm-actions" style={{ marginTop: ".75rem" }}><button className="btn btn-primary" disabled={busy || form.subject.trim().length < 3 || form.message.trim().length < 5}>{busy ? "Sending…" : "Send request"}</button><button type="button" className="btn btn-ghost" onClick={() => setForm(null)}>Cancel</button></div>
        </form>
      )}
      {list.error ? <EmptyState icon="alert" title="Couldn't load your requests" text={list.error} action={<button className="btn btn-primary" onClick={list.reload}>Try again</button>} />
        : list.loading && !list.data ? <Skeleton className="sk-hero" />
        : tickets.length === 0 && !form ? <EmptyState icon="shield" title="No requests yet" text="If something goes wrong with an order or payment, send us a request and we'll help." />
        : <div className="two-col">
          <section className="panel">
            <h3>Your requests</h3>
            <ul className="top-list">{tickets.map((t) => (
              <li key={t.id}><button className="btn btn-ghost" style={{ width: "100%", justifyContent: "space-between", textAlign: "left" }} onClick={() => show(t.id)} aria-pressed={openId === t.id}>
                <span><b>#{t.id} {t.subject}</b><small className="muted block">{fmt(t.updated_at)}</small></span><span className={`status adm-s-${t.status}`}>{STATUS[t.status]}</span>
              </button></li>
            ))}</ul>
          </section>
          <section className="panel">
            {!openId ? <p className="muted">Choose a request to see the conversation.</p>
              : !detail ? <Skeleton className="sk-hero" />
              : <><h3>{detail.subject}</h3>{detail.order_code && <p className="muted small">About order {detail.order_code}</p>}
                <TicketThread messages={detail.messages} disabled={detail.status === "closed"} onSend={reply} placeholder="Add a message…" />
                {detail.status === "closed" && <p className="muted small">This request is closed. Please start a new one if you still need help.</p>}</>}
          </section>
        </div>}
    </div>
  );
}
