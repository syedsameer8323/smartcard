import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { parseApiError } from "../../services/api.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { money, shortDate } from "../../utils/format.js";

const FILTERS = [["", "All"], ["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected"], ["suspended", "Suspended"]];
const LABEL = { pending: "Pending", approved: "Approved", rejected: "Rejected", suspended: "Suspended" };

export default function Sellers() {
  const toast = useToast();
  const [params] = useSearchParams();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [status, setStatus] = useState(params.get("status") || "");
  const [page, setPage] = useState(1);
  const [action, setAction] = useState(null); // { seller, mode: "rejected" | "suspended" | "commission" }
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.sellers({ q: dq, status, page }), [dq, status, page]);
  const rows = res.data?.results || [];

  const save = async (seller, body, done) => {
    setBusy(true);
    try { await adminApi.updateSeller(seller.id, body); toast.success(done); setAction(null); setText(""); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); }
    finally { setBusy(false); }
  };
  const open = (seller, mode) => { setText(mode === "commission" ? String(seller.commission_rate) : ""); setAction({ seller, mode }); };
  const mode = action?.mode;

  return (
    <>
      <PageHeader title="Sellers" subtitle="Review applications and manage seller accounts" />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Search store, name or email…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search sellers" /></div>
          <div className="seg" role="tablist">{FILTERS.map(([v, l]) => <button key={v} role="tab" aria-selected={status === v} className={status === v ? "on" : ""} onClick={() => { setStatus(v); setPage(1); }}>{l}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load sellers" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="store" title="No sellers found" text={status === "pending" ? "No applications are waiting for review." : "Try a different search or filter."} />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Store</th><th>Status</th><th>Products</th><th>Sales</th><th>Commission</th><th>Applied</th><th /></tr></thead>
            <tbody>{rows.map((s) => (
              <tr key={s.id}>
                <td><b>{s.store_name || s.name}</b><span className="adm-sub">{s.name} · {s.email}</span>{s.status_reason && <span className="adm-sub">Reason: {s.status_reason}</span>}</td>
                <td><span className={`status adm-s-${s.status}`}>{LABEL[s.status]}</span>{!s.account_active && <span className="adm-sub">Account blocked</span>}</td>
                <td>{s.products_count}</td>
                <td>{money(s.sales_total)}</td>
                <td>{s.commission_rate}%</td>
                <td>{shortDate(s.created_at)}</td>
                <td><div className="adm-actions">
                  {s.status !== "approved" && <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => save(s, { status: "approved" }, "Seller approved")}>Approve</button>}
                  {s.status === "pending" && <button className="btn btn-outline btn-sm" onClick={() => open(s, "rejected")}>Reject</button>}
                  {s.status === "approved" && <button className="btn btn-outline btn-sm" onClick={() => open(s, "suspended")}>Suspend</button>}
                  <button className="btn btn-outline btn-sm" onClick={() => open(s, "commission")}>Commission</button>
                </div></td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>

      {action && <ConfirmModal
        title={mode === "commission" ? `Commission for ${action.seller.store_name || action.seller.name}` : `${mode === "rejected" ? "Reject" : "Suspend"} ${action.seller.store_name || action.seller.name}?`}
        message={mode === "commission" ? "Percentage the marketplace keeps from this seller's sales (0 to 50)." : "The seller will see this reason in their workspace, and their products stay hidden from customers."}
        confirmLabel={mode === "commission" ? "Save" : mode === "rejected" ? "Reject seller" : "Suspend seller"}
        busy={busy} confirmDisabled={!text.trim()} onClose={() => setAction(null)}
        onConfirm={() => mode === "commission"
          ? save(action.seller, { commission_rate: text }, "Commission updated")
          : save(action.seller, { status: mode, reason: text }, mode === "rejected" ? "Seller rejected" : "Seller suspended")}>
        <div className="adm-field">
          {mode === "commission"
            ? <><label htmlFor="adm-text">Commission (%)</label><input id="adm-text" className="ctl" inputMode="decimal" value={text} onChange={(e) => setText(e.target.value)} /></>
            : <><label htmlFor="adm-text">Reason</label><textarea id="adm-text" className="ctl" rows={3} maxLength={300} value={text} onChange={(e) => setText(e.target.value)} /></>}
        </div>
      </ConfirmModal>}
    </>
  );
}
