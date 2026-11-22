import { useState } from "react";
import { Link } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { money, shortDate } from "../../utils/format.js";

export const PAY = { paid: "Paid", pending: "Pending", failed: "Failed", cod_pending: "COD pending", cod_collected: "COD collected", refunded: "Refunded" };
const ITEM_STATUSES = ["pending", "confirmed", "processing", "shipped", "out_for_delivery", "delivered", "cancelled"];

export default function Orders() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [status, setStatus] = useState("");
  const [payment, setPayment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const reset = (fn) => (e) => { fn(e.target.value); setPage(1); };
  const res = useAsync(() => adminApi.orders({ q: dq, status, payment_status: payment, date_from: from, date_to: to, page }), [dq, status, payment, from, to, page]);
  const rows = res.data?.results || [];

  return (
    <>
      <PageHeader title="Orders" subtitle="Every order on the marketplace" />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Order number, customer name or email…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search orders" /></div>
          <div className="adm-filters">
            <select className="ctl" value={status} onChange={reset(setStatus)} aria-label="Item status"><option value="">Any status</option>{ITEM_STATUSES.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</select>
            <select className="ctl" value={payment} onChange={reset(setPayment)} aria-label="Payment"><option value="">Any payment</option>{Object.entries(PAY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <input className="ctl" type="date" value={from} onChange={reset(setFrom)} aria-label="From date" />
            <input className="ctl" type="date" value={to} onChange={reset(setTo)} aria-label="To date" />
          </div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load orders" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="truck" title="No orders found" text="Try a different search or filter." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Order</th><th>Customer</th><th>Date</th><th>Items</th><th>Status</th><th>Total</th><th>Payment</th></tr></thead>
            <tbody>{rows.map((o) => (
              <tr key={o.id}>
                <td><Link to={`/admin/orders/${o.id}`}><b>{o.code}</b></Link></td>
                <td>{o.customer_name}<span className="adm-sub">{o.customer_email}</span></td>
                <td>{shortDate(o.created_at)}</td>
                <td>{o.item_count}</td>
                <td><div className="adm-actions">{o.statuses.map((s) => <StatusBadge key={s} status={s} />)}</div></td>
                <td>{money(o.total)}</td>
                <td>{PAY[o.payment_status] || o.payment_status}{o.abandoned && <span className="adm-sub">Abandoned</span>}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
    </>
  );
}
