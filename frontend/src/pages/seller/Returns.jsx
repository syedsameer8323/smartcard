import { useEffect, useState } from "react";
import ProductImage from "../../components/ProductImage.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { ReturnProgress } from "../customer/Returns.jsx";
import { parseApiError } from "../../services/api.js";
import { sellerApi } from "../../services/shop.js";
import { money, shortDate } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/phase3b.css";

const TABS = [["open", "Open"], ["completed", "Completed"], ["rejected", "Declined"], ["", "All"]];
const NEXT = { requested: [["approve", "Approve", "btn-primary"], ["reject", "Decline", "btn-outline"]], approved: [["received", "Mark item received", "btn-primary"]], received: [["complete", "Complete", "btn-primary"]] };
const HELP = { complete: "For online payments the refund is sent to the customer's payment method. For cash orders you refund the customer yourself." };

export function ReturnsTable({ api, actions = true }) {
  const toast = useToast();
  const [tab, setTab] = useState("open");
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [pending, setPending] = useState(null); // { r, action, label }
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => api.list({ status: tab || undefined, q: q.trim() || undefined, page }), [tab, page, q]);
  useEffect(() => { setPage(1); }, [tab, q]);
  const rows = res.data?.results || [];

  const run = async () => {
    setBusy(true);
    try { await api.act(pending.r.id, pending.action, note.trim()); toast.success("Updated"); setPending(null); setNote(""); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(false); }
  };
  return (
    <>
      <section className="panel flush">
        <div className="toolbar adm-filters">
          {api.searchable && <input className="ctl" type="search" placeholder="Search item, customer or seller…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search returns" style={{ maxWidth: 300 }} />}
          <div className="seg" role="tablist">{TABS.map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load returns" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="box" title="No return requests" text="Requests appear here when customers ask to return or replace delivered items." />
          : <div className="ret-list pad">{rows.map((r) => (
            <article key={r.id} className="ret-card">
              <div className="mini-img"><ProductImage product={{ id: r.item.product || r.item.id, name: r.item.name, image_url: r.item.image_url }} /></div>
              <div className="grow">
                <b>{r.item.name}</b> <span className="muted">× {r.item.quantity} · {money(r.item.price)}</span>
                <small className="muted block">{r.order_code} · {r.customer_name}{r.seller_name && api.searchable ? ` · seller ${r.seller_name}` : ""} · {shortDate(r.created_at)}</small>
                <small className="block"><b>{r.kind_label}</b>: {r.reason_label}</small>
                {r.note && <small className="block">"{r.note}"</small>}
                <ReturnProgress status={r.status} />
                {r.seller_note && <small className="muted block">Note: {r.seller_note}</small>}
                {r.status === "completed" && r.kind === "refund" && <small className="good block">Refund {money(r.refund_amount)} {r.refund_reference === "manual" ? "(paid by seller)" : "(via payment gateway)"}</small>}
              </div>
              {actions && <div className="ret-actions">{(NEXT[r.status] || []).map(([action, label, cls]) => (
                <button key={action} className={`btn btn-sm ${cls}`} onClick={() => { setPending({ r, action, label }); setNote(""); }}>{label}</button>))}</div>}
            </article>))}</div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
      {pending && (
        <ConfirmModal title={`${pending.label}?`} message={HELP[pending.action] || "The customer will be notified."} confirmLabel={pending.label} busy={busy}
          confirmDisabled={pending.action === "reject" && !note.trim()} onClose={() => setPending(null)} onConfirm={run}>
          <div className="adm-field"><label htmlFor="rt-act-note">{pending.action === "reject" ? "Reason for the customer (required)" : "Note for the customer (optional)"}</label>
            <input id="rt-act-note" className="ctl" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></div>
        </ConfirmModal>
      )}
    </>
  );
}

export default function SellerReturns() {
  return (
    <>
      <PageHeader title="Returns & replacements" subtitle="Approve or decline requests, then complete them once the item is back." />
      <ReturnsTable api={{ list: sellerApi.returns, act: sellerApi.returnAction }} />
    </>
  );
}
