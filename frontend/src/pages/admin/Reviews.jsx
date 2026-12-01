import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { Stars } from "../../components/Stars.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";

const STATES = [["", "All"], ["visible", "Visible"], ["hidden", "Hidden"]];

export default function Reviews() {
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [state, setState] = useState("");
  const [rating, setRating] = useState("");
  const [page, setPage] = useState(1);
  const [hiding, setHiding] = useState(null); // review being hidden
  const [reason, setReason] = useState("");
  const [deleting, setDeleting] = useState(null);
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.reviews({ q: dq || undefined, state: state || undefined, rating: rating || undefined, page }), [dq, state, rating, page]);
  useEffect(() => { setPage(1); }, [dq, state, rating]);

  const run = async (fn, msg) => {
    setBusy(true);
    try { await fn(); toast.success(msg); setHiding(null); setDeleting(null); setReason(""); res.reload(); }
    catch (e) { toast.error(errorText(e)); } finally { setBusy(false); }
  };
  const rows = res.data?.results || [];
  return (
    <>
      <PageHeader title="Reviews" subtitle="Moderate customer reviews. Hidden reviews disappear from the store and from product ratings." />
      <section className="panel flush">
        <div className="toolbar adm-filters">
          <input className="ctl" type="search" placeholder="Search product, customer or text…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search reviews" style={{ maxWidth: 320 }} />
          <div className="seg" role="tablist">{STATES.map(([v, l]) => <button key={v} role="tab" aria-selected={state === v} className={state === v ? "on" : ""} onClick={() => setState(v)}>{l}</button>)}</div>
          <select className="ctl" style={{ width: "auto" }} value={rating} onChange={(e) => setRating(e.target.value)} aria-label="Filter by rating">
            <option value="">Any rating</option>{[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n} star{n > 1 ? "s" : ""}</option>)}
          </select>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load reviews" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="star" title="No reviews found" text="Reviews appear here once customers rate delivered products." />
          : <div className="table-wrap"><table className={`table ${res.loading ? "dim" : ""}`}>
            <thead><tr><th>Review</th><th>Product</th><th>Customer</th><th>Status</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.id}>
                <td style={{ maxWidth: 360 }}><Stars value={r.rating} /><b style={{ display: "block" }}>{r.title}</b><small className="muted" style={{ overflowWrap: "anywhere" }}>{r.body}</small></td>
                <td>{r.product_name}</td>
                <td>{r.user_name}<small className="muted block">{r.user_email}</small></td>
                <td>{r.is_hidden ? <span className="status adm-s-blocked" title={r.hidden_reason}>Hidden</span> : <span className="status adm-s-active">Visible</span>}{r.is_hidden && r.hidden_reason && <small className="muted block">{r.hidden_reason}</small>}</td>
                <td>{isSuper && <div className="adm-actions">
                  {r.is_hidden
                    ? <button className="btn btn-outline btn-sm" onClick={() => run(() => adminApi.moderateReview(r.id, { hidden: false }), "Review restored")}>Restore</button>
                    : <button className="btn btn-outline btn-sm" onClick={() => setHiding(r)}>Hide</button>}
                  <button className="btn btn-outline btn-sm" onClick={() => setDeleting(r)}>Delete</button>
                </div>}</td>
              </tr>))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>

      {hiding && <ConfirmModal title="Hide this review?" message="It will no longer show on the product or count towards its rating." confirmLabel="Hide review" busy={busy} confirmDisabled={!reason.trim()}
        onClose={() => { setHiding(null); setReason(""); }} onConfirm={() => run(() => adminApi.moderateReview(hiding.id, { hidden: true, reason: reason.trim() }), "Review hidden")}>
        <div className="adm-field"><label htmlFor="hide-reason">Reason (logged)</label><input id="hide-reason" className="ctl" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Abusive language" /></div>
      </ConfirmModal>}
      {deleting && <ConfirmModal title="Delete this review?" message="This permanently removes it. Hiding is usually better because it can be undone." confirmLabel="Delete" busy={busy}
        onClose={() => setDeleting(null)} onConfirm={() => run(() => adminApi.deleteReview(deleting.id), "Review deleted")} />}
    </>
  );
}
