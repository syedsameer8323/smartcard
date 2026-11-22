import { useState } from "react";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";

const GROUPS = [["", "All"], ["user", "Users"], ["seller", "Sellers"], ["product", "Products"], ["order", "Orders"], ["payout", "Payouts"], ["settings", "Settings"], ["staff", "Staff"]];
const fmt = (iso) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
const detailText = (d) => Object.entries(d || {}).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}: ${typeof v === "object" ? Object.values(v).join(" → ") : v}`).join(" · ");

export default function AuditLog() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [group, setGroup] = useState("");
  const [page, setPage] = useState(1);
  const res = useAsync(() => adminApi.auditLog({ q: dq, action: group, page }), [dq, group, page]);
  const rows = res.data?.results || [];

  return (
    <>
      <PageHeader title="Audit log" subtitle="Who changed what, newest first" />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Search admin email or action…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search audit log" /></div>
          <div className="seg" role="tablist">{GROUPS.map(([v, l]) => <button key={v} role="tab" aria-selected={group === v} className={group === v ? "on" : ""} onClick={() => { setGroup(v); setPage(1); }}>{l}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load the audit log" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="shield" title="Nothing recorded yet" text="Admin actions such as approvals and blocks will be listed here." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>When</th><th>By</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
            <tbody>{rows.map((e) => (
              <tr key={e.id}>
                <td>{fmt(e.created_at)}</td>
                <td>{e.actor_name ? <><b>{e.actor_name}</b><span className="adm-sub">{e.actor_email}</span></> : "System"}</td>
                <td><b>{e.action}</b></td>
                <td>{e.target_type ? `${e.target_type} #${e.target_id}` : "—"}</td>
                <td className="adm-detail">{detailText(e.detail) || "—"}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
    </>
  );
}
