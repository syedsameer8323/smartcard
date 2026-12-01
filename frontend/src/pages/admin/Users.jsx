import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { parseApiError } from "../../services/api.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { shortDate } from "../../utils/format.js";

const STATES = [["", "All"], ["active", "Active"], ["blocked", "Blocked"]];

export default function Users() {
  const toast = useToast();
  const [params] = useSearchParams();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [role, setRole] = useState("");
  const [state, setState] = useState(params.get("state") || "");
  const [page, setPage] = useState(1);
  const [blocking, setBlocking] = useState(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.users({ q: dq, role, state, page }), [dq, role, state, page]);
  const rows = res.data?.results || [];

  const run = async (user, body, done) => {
    setBusy(true);
    try { await adminApi.setUserActive(user.id, body); toast.success(done); setBlocking(null); setReason(""); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); }
    finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Users" subtitle="Customers, sellers and admins" />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Search name or email…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search users" /></div>
          <div className="adm-filters">
            <select className="ctl" value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }} aria-label="Role"><option value="">All roles</option><option value="customer">Customers</option><option value="seller">Sellers</option><option value="delivery">Delivery partners</option><option value="admin">Admins</option></select>
            <div className="seg" role="tablist">{STATES.map(([v, l]) => <button key={v} role="tab" aria-selected={state === v} className={state === v ? "on" : ""} onClick={() => { setState(v); setPage(1); }}>{l}</button>)}</div>
          </div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load users" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="user" title="No matching users" text="Try a different search or filter." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>User</th><th>Role</th><th>Orders</th><th>Joined</th><th>Status</th><th /></tr></thead>
            <tbody>{rows.map((u) => (
              <tr key={u.id}>
                <td><b>{u.name}</b><span className="adm-sub">{u.email}</span></td>
                <td style={{ textTransform: "capitalize" }}>{u.role}{u.seller_status && u.seller_status !== "approved" ? ` (${u.seller_status})` : ""}</td>
                <td>{u.orders_count}</td>
                <td>{shortDate(u.created_at)}</td>
                <td><span className={`status ${u.is_active ? "adm-s-active" : "adm-s-blocked"}`}>{u.is_active ? "Active" : "Blocked"}</span></td>
                <td>{u.role !== "admin" && (u.is_active
                  ? <button className="btn btn-outline btn-sm" onClick={() => { setReason(""); setBlocking(u); }}>Block</button>
                  : <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => run(u, { is_active: true }, "Account unblocked")}>Unblock</button>)}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>

      {blocking && <ConfirmModal title={`Block ${blocking.name}?`} message="They will be signed out and unable to log in until you unblock them." confirmLabel="Block account" busy={busy} confirmDisabled={!reason.trim()}
        onClose={() => setBlocking(null)} onConfirm={() => run(blocking, { is_active: false, reason }, "Account blocked")}>
        <div className="adm-field"><label htmlFor="block-reason">Reason (kept in the audit log)</label><textarea id="block-reason" className="ctl" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
      </ConfirmModal>}
    </>
  );
}
