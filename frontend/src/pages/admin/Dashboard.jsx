import { Link } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { dayLabel, money, shortDate } from "../../utils/format.js";

const Stat = ({ icon, label, value, hint, tone = "indigo" }) => (
  <div className="stat"><span className={`stat-icon ${tone}`}><Icon name={icon} /></span><div><small>{label}</small><b>{value}</b>{hint && <em>{hint}</em>}</div></div>
);

const DELETE_REASONS = { not_using: "No longer uses SmartCart", privacy: "Privacy concerns", alternative: "Found another service", emails: "Too many emails", other: "Something else" };
const PAY = { paid: "Paid", pending: "Pending", failed: "Failed", cod_pending: "COD pending", cod_collected: "COD collected", refunded: "Refunded" };

export default function Dashboard() {
  const { data: s, loading, error, reload } = useAsync(() => adminApi.dashboard(), []);
  if (error) return <><PageHeader title="Dashboard" /><EmptyState icon="alert" title="Couldn't load the dashboard" text={error} action={<button className="btn btn-primary" onClick={reload}>Try again</button>} /></>;
  if (loading && !s) return <><PageHeader title="Dashboard" /><div className="stat-grid">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="sk-stat" />)}</div><Skeleton className="sk-hero" /></>;

  const max = Math.max(...s.chart.map((d) => Number(d.revenue)), 1);
  const total = s.chart.reduce((a, d) => a + Number(d.revenue), 0);
  const attention = [
    s.sellers.pending > 0 && { to: "/admin/sellers?status=pending", icon: "store", tone: "amber", text: `${s.sellers.pending} seller application${s.sellers.pending > 1 ? "s" : ""} waiting for review` },
    s.products.out_of_stock > 0 && { to: null, icon: "box", tone: "red", text: `${s.products.out_of_stock} active product${s.products.out_of_stock > 1 ? "s" : ""} out of stock` },
    s.products.low_stock > 0 && { to: null, icon: "alert", tone: "amber", text: `${s.products.low_stock} product${s.products.low_stock > 1 ? "s" : ""} with ${s.low_stock_threshold} or fewer left` },
    s.users.blocked > 0 && { to: "/admin/users?state=blocked", icon: "shield", tone: "red", text: `${s.users.blocked} blocked account${s.users.blocked > 1 ? "s" : ""}` },
  ].filter(Boolean);

  return (
    <>
      <PageHeader title="Dashboard" subtitle="Marketplace overview" />
      <div className="stat-grid">
        <Stat icon="dollar" label="Marketplace sales" value={money(s.orders.revenue)} hint={`${money(s.orders.refunded)} refunded`} />
        <Stat icon="list" label="Orders" value={s.orders.total} hint={`${s.orders.today} today`} tone="violet" />
        <Stat icon="user" label="Users" value={s.users.total} hint={`${s.users.customers} customers · ${s.users.sellers} sellers`} tone="blue" />
        <Stat icon="box" label="Active products" value={s.products.active} hint={`${s.products.total} total`} tone="amber" />
      </div>

      <div className="two-col">
        <section className="panel">
          <div className="panel-head"><div><h3>Sales, last {s.chart.length} days</h3><p className="muted small">{money(total)} in this period</p></div></div>
          <div className="bars" role="img" aria-label="Sales per day">
            {s.chart.map((d) => (
              <div key={d.date} className="bar-col" title={`${shortDate(d.date)}: ${money(d.revenue)} · ${d.orders} order${d.orders === 1 ? "" : "s"}`}>
                <span className="bar-val" />
                <div className="bar" style={{ height: `${Math.max((Number(d.revenue) / max) * 100, Number(d.revenue) > 0 ? 6 : 2)}%` }} />
                <span className="bar-label">{dayLabel(d.date)}</span>
              </div>
            ))}
          </div>
        </section>
        <section className="panel">
          <h3>Needs attention</h3>
          {attention.length === 0 ? <p className="muted">Nothing needs attention right now.</p> : (
            <ul className="attention">{attention.map((a) => {
              const inner = <><span className={`stat-icon sm ${a.tone}`}><Icon name={a.icon} size={16} /></span>{a.text}{a.to && <Icon name="chevron" size={16} />}</>;
              return <li key={a.text}>{a.to ? <Link to={a.to}>{inner}</Link> : <span className="attention-static">{inner}</span>}</li>;
            })}</ul>
          )}
          <h3 className="mt">Seller applications</h3>
          <div className="adm-status-list">{Object.entries(s.sellers).map(([k, v]) => <span key={k} className="adm-chip"><span className={`status adm-s-${k}`}>{k}</span>{v}</span>)}</div>
          <h3 className="mt">Top sellers</h3>
          {s.top_sellers.length === 0 ? <p className="muted">Sales will appear here.</p> : (
            <ul className="top-list">{s.top_sellers.map((t, i) => (
              <li key={t.id}><span className="rank">{i + 1}</span><div className="grow"><b>{t.name}</b><small className="muted">{t.units} units</small></div><strong>{money(t.revenue)}</strong></li>
            ))}</ul>
          )}
        </section>
      </div>

      <section className="panel">
        <div className="panel-head"><div><h3>Deleted accounts</h3><p className="muted small">People who deleted their own account. Their personal data is removed; only a masked email is kept here.</p></div></div>
        {s.deleted_accounts.total === 0 ? <p className="muted">No accounts have been deleted.</p> : (
          <>
            <div className="dep-grid">
              <span className="adm-chip">Last 30 days<b>{s.deleted_accounts.last_30_days}</b></span>
              <span className="adm-chip">Customers<b>{s.deleted_accounts.by_role.customer}</b></span>
              <span className="adm-chip">Sellers<b>{s.deleted_accounts.by_role.seller}</b></span>
              <span className="adm-chip">Delivery partners<b>{s.deleted_accounts.by_role.delivery}</b></span>
              <span className="adm-chip">All time<b>{s.deleted_accounts.total}</b></span>
            </div>
            <div className="table-wrap"><table className="table">
              <thead><tr><th>Role</th><th>Email</th><th>Deleted</th><th>Reason</th><th>Removed / kept</th></tr></thead>
              <tbody>{s.deleted_accounts.recent.map((d) => (
                <tr key={d.id}><td style={{ textTransform: "capitalize" }}>{d.role === "delivery" ? "Delivery partner" : d.role}</td><td>{d.email}</td><td>{shortDate(d.deleted_at)}</td>
                  <td>{DELETE_REASONS[d.reason] || "Not given"}</td>
                  <td>{d.role === "seller" ? `${d.products_removed} product${d.products_removed === 1 ? "" : "s"} removed` : `${d.orders_kept} order${d.orders_kept === 1 ? "" : "s"} kept (anonymised)`}</td></tr>
              ))}</tbody>
            </table></div>
          </>
        )}
      </section>

      <section className="panel">
        <div className="panel-head"><h3>Order items by status</h3></div>
        <div className="adm-status-list">{Object.keys(s.orders.by_status).length === 0 ? <p className="muted">No orders yet.</p> : Object.entries(s.orders.by_status).map(([k, v]) => <span key={k} className="adm-chip"><StatusBadge status={k} />{v}</span>)}</div>
      </section>

      <section className="panel">
        <div className="panel-head"><h3>Recent orders</h3></div>
        {s.recent_orders.length === 0 ? <EmptyState icon="truck" title="No orders yet" text="Orders placed by customers will show up here." /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Order</th><th>Customer</th><th>Items</th><th>Date</th><th>Total</th><th>Payment</th></tr></thead>
            <tbody>{s.recent_orders.map((o) => (
              <tr key={o.id}><td><b>{o.code}</b></td><td>{o.customer}</td><td>{o.items}</td><td>{shortDate(o.created_at)}</td><td>{money(o.total)}</td><td>{PAY[o.payment_status] || o.payment_status}</td></tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
