import { useState } from "react";
import { Link } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";

export const TICKET_LABEL = { open: "Open", pending: "Waiting for customer", resolved: "Resolved", closed: "Closed" };
const FILTERS = [["", "All"], ["open", "Open"], ["pending", "Waiting"], ["resolved", "Resolved"], ["closed", "Closed"]];
const fmt = (iso) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

export default function Support() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [status, setStatus] = useState("open");
  const [role, setRole] = useState("");
  const [page, setPage] = useState(1);
  const res = useAsync(() => adminApi.tickets({ q: dq, status, role, page }), [dq, status, role, page]);
  const rows = res.data?.results || [];

  return (
    <>
      <PageHeader title="Support" subtitle="Requests from customers and sellers" />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Subject, name, email or ticket number…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search tickets" /></div>
          <div className="adm-filters">
            <select className="ctl" value={role} onChange={(e) => { setRole(e.target.value); setPage(1); }} aria-label="From"><option value="">Customers and sellers</option><option value="customer">Customers</option><option value="seller">Sellers</option></select>
            <div className="seg" role="tablist">{FILTERS.map(([v, l]) => <button key={v} role="tab" aria-selected={status === v} className={status === v ? "on" : ""} onClick={() => { setStatus(v); setPage(1); }}>{l}</button>)}</div>
          </div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load tickets" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="shield" title="No tickets here" text="Nothing matches this filter." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Ticket</th><th>From</th><th>Category</th><th>Status</th><th>Updated</th></tr></thead>
            <tbody>{rows.map((t) => (
              <tr key={t.id}>
                <td><Link to={`/admin/support/${t.id}`}><b>#{t.id} {t.subject}</b></Link>{t.order_code && <span className="adm-sub">Order {t.order_code}</span>}</td>
                <td>{t.user_name}<span className="adm-sub">{t.user_role} · {t.user_email}</span></td>
                <td style={{ textTransform: "capitalize" }}>{t.category}</td>
                <td><span className={`status adm-s-${t.status}`}>{TICKET_LABEL[t.status]}</span></td>
                <td>{fmt(t.updated_at)}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
    </>
  );
}
