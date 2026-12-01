import { Link } from "react-router-dom";
import { useEffect } from "react";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import { useAsync } from "../../utils/hooks.js";

export default function DeliveryDashboard() {
  const toast = useToast();
  const me = useAsync(() => deliveryApi.me(), []);
  const list = useAsync(() => deliveryApi.shipments(), []);

  useEffect(() => {
    const t = window.setInterval(() => !document.hidden && list.reload(), 20000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const toggle = async () => {
    try { await deliveryApi.setAvailable(!me.data.is_available); me.reload(); } catch (e) { toast.error(parseApiError(e).message); }
  };

  const Card = ({ s }) => (
    <Link to={`/delivery/shipments/${s.id}`} className="dp-card" style={{ textDecoration: "none", color: "inherit" }}>
      <div className="dp-row"><b>{s.order_code}</b><StatusBadge status={s.status} /></div>
      <span>{s.customer.name} · {s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</span>
      <small className="muted">{s.destination_address}</small>
      {s.payment.collect_cash && <div className="dp-cash">Collect ₹{s.payment.collect_cash} cash</div>}
    </Link>
  );

  const active = list.data?.active || [];
  const recent = list.data?.recent || [];
  return (
    <>
      <div className="dp-card">
        <div className="dp-row">
          <div><h3>Hi {me.data?.name?.split(" ")[0] || "there"} 👋</h3><small className="muted">{me.data ? (me.data.is_available ? "You're on duty" : "You're off duty. No new parcels will be assigned.") : "…"}</small></div>
          {me.data && <label className="switch"><input type="checkbox" checked={me.data.is_available} onChange={toggle} />On duty</label>}
        </div>
      </div>

      <h3 style={{ margin: 0 }}>Your deliveries</h3>
      {list.error ? <EmptyState icon="alert" title="Couldn't load deliveries" text={list.error} action={<button className="btn btn-primary" onClick={list.reload}>Try again</button>} />
        : list.loading && !list.data ? <Skeleton className="sk-hero" />
        : active.length === 0 ? <EmptyState icon="truck" title="Nothing assigned" text="New parcels appear here when a seller or admin assigns them to you." />
        : active.map((s) => <Card key={s.id} s={s} />)}

      {recent.length > 0 && <>
        <h3 style={{ margin: 0 }}>Recently delivered</h3>
        {recent.map((s) => <Card key={s.id} s={s} />)}
      </>}
    </>
  );
}
