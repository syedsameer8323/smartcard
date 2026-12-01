import { useState } from "react";
import { Link } from "react-router-dom";
import ProductImage from "../../components/ProductImage.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { returnsApi } from "../../services/shop.js";
import { money, shortDate } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/phase3b.css";

const STEPS = ["requested", "approved", "received", "completed"];

export function ReturnProgress({ status }) {
  if (status === "rejected" || status === "cancelled") return <span className={`ret-chip ${status === "rejected" ? "bad" : "wait"}`}>{status === "rejected" ? "Declined" : "Cancelled"}</span>;
  const at = STEPS.indexOf(status);
  return (
    <ol className="ret-steps" aria-label={`Progress: ${status}`}>
      {STEPS.map((s, i) => <li key={s} className={i <= at ? "done" : ""}>{s === "received" ? "Item received" : s[0].toUpperCase() + s.slice(1)}</li>)}
    </ol>
  );
}

export default function Returns() {
  const toast = useToast();
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(null);
  const res = useAsync(() => returnsApi.list({ page }), [page]);
  const rows = res.data?.results || [];
  const cancel = async (id) => {
    setBusy(id);
    try { await returnsApi.cancel(id); toast.success("Request cancelled"); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(null); }
  };
  return (
    <>
      <PageHeader title="Returns & replacements" subtitle="Track requests for items you've received." />
      {res.error ? <EmptyState icon="alert" title="Couldn't load your requests" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        : res.loading && !res.data ? <Skeleton className="sk-hero" />
        : rows.length === 0 ? <EmptyState icon="box" title="No return requests" text="You can ask for a return or replacement from My orders within a few days of delivery." action={<Link className="btn btn-primary" to="/orders">Go to my orders</Link>} />
        : (
          <div className="ret-list">
            {rows.map((r) => (
              <article key={r.id} className="panel ret-card">
                <div className="mini-img"><ProductImage product={{ id: r.item.product || r.item.id, name: r.item.name, image_url: r.item.image_url }} /></div>
                <div className="grow">
                  <b>{r.item.name}</b>
                  <small className="muted block">{r.kind_label} · {r.reason_label} · {r.order_code} · {shortDate(r.created_at)}</small>
                  <ReturnProgress status={r.status} />
                  {r.note && <small className="muted block">You wrote: {r.note}</small>}
                  {r.seller_note && <small className="block">Seller: {r.seller_note}</small>}
                  {r.status === "completed" && r.kind === "refund" && <small className="good block">{r.refund_reference === "manual" ? `Refund of ${money(r.refund_amount)}: the seller will send it to you directly.` : `Refund of ${money(r.refund_amount)} started.`}</small>}
                </div>
                {r.status === "requested" && <button className="btn btn-outline btn-sm" disabled={busy === r.id} onClick={() => cancel(r.id)}>Cancel request</button>}
              </article>
            ))}
          </div>
        )}
      {res.data && <Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} />}
    </>
  );
}
