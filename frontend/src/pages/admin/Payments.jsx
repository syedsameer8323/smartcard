import { useState } from "react";
import { Link } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { money, shortDate } from "../../utils/format.js";
import { PAY } from "./Orders.jsx";
import PaymentsHealth from "../../components/PaymentsHealth.jsx";

const Stat = ({ label, value, hint }) => <div className="stat"><div><small>{label}</small><b>{value}</b>{hint && <em>{hint}</em>}</div></div>;

export default function Payments() {
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [payment, setPayment] = useState("");
  const [method, setMethod] = useState("");
  const [page, setPage] = useState(1);
  const res = useAsync(() => adminApi.payments({ q: dq, payment_status: payment, method, page }), [dq, payment, method, page]);
  const rows = res.data?.results || [];
  const s = res.data?.summary;

  return (
    <>
      <PageHeader title="Payments" subtitle="Online payments, cash on delivery and refunds" />
      <PaymentsHealth isSuper />
      {s && <div className="stat-grid">
        <Stat label="Paid online" value={money(s.paid)} />
        <Stat label="Cash collected" value={money(s.cod_collected)} hint={`${money(s.cod_pending)} still to collect`} />
        <Stat label="Refunds issued" value={money(s.refunded)} hint="Promised to customers. See Payment health for what was actually sent." />
        <Stat label="Needs a look" value={`${s.failed_count} failed`} hint={`${s.abandoned_count} abandoned`} />
      </div>}
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Order number or customer…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search payments" /></div>
          <div className="adm-filters">
            <select className="ctl" value={payment} onChange={(e) => { setPayment(e.target.value); setPage(1); }} aria-label="Payment status"><option value="">Any status</option>{Object.entries(PAY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <select className="ctl" value={method} onChange={(e) => { setMethod(e.target.value); setPage(1); }} aria-label="Method"><option value="">Any method</option><option value="razorpay">Razorpay</option><option value="upi_qr">UPI QR</option><option value="cod">Cash on delivery</option></select>
          </div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load payments" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="dollar" title="No payments found" text="Try a different filter." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Order</th><th>Customer</th><th>Date</th><th>Method</th><th>Status</th><th>Amount</th><th>Gateway reference</th></tr></thead>
            <tbody>{rows.map((o) => (
              <tr key={o.id}>
                <td><Link to={`/admin/orders/${o.id}`}><b>{o.code}</b></Link></td><td>{o.customer_name}</td><td>{shortDate(o.created_at)}</td>
                <td>{o.payment_method.toUpperCase()}</td>
                <td>{PAY[o.payment_status] || o.payment_status}{o.abandoned && <span className="adm-sub">Abandoned</span>}</td>
                <td>{money(o.total)}</td>
                <td className="adm-detail">{o.payment_reference || o.razorpay_order_id || "—"}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
    </>
  );
}
