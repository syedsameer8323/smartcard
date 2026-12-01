import { useEffect, useState } from "react";
import MapPicker from "../../components/MapPicker.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { sellerApi } from "../../services/shop.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/delivery.css";

function PickupCard() {
  const toast = useToast();
  const [pin, setPin] = useState(null);
  const [address, setAddress] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    sellerApi.pickup().then(({ data }) => {
      setAddress(data.pickup_address || "");
      if (data.pickup_lat != null) setPin({ lat: data.pickup_lat, lng: data.pickup_lng });
    }).finally(() => setLoaded(true));
  }, []);

  const save = async () => {
    if (!pin) return toast.error("Tap the map to drop a pin on your shop first.");
    setBusy(true);
    try {
      await sellerApi.savePickup({ pickup_lat: pin.lat, pickup_lng: pin.lng, pickup_address: address });
      toast.success("Pickup location saved.");
    } catch (e) {
      toast.error(parseApiError(e).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel pad">
      <h3>Pickup location</h3>
      <p className="muted small">Delivery partners collect your parcels here, and customers see it on the tracking map. Used for new shipments.</p>
      {loaded && <MapPicker value={pin} onChange={setPin} height={240} />}
      <div className="adm-field">
        <label htmlFor="pk-address">Pickup address</label>
        <input id="pk-address" className="ctl" maxLength={300} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Shop name, street, area" />
      </div>
      <button className="btn btn-primary" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save pickup location"}</button>
    </section>
  );
}

export default function Deliveries() {
  const toast = useToast();
  const res = useAsync(() => sellerApi.shipments(), []);
  const rows = res.data?.results || [];
  const partners = res.data?.partners || [];
  const [busyId, setBusyId] = useState(null);
  const [choice, setChoice] = useState({});

  // Keep statuses fresh while the page is open.
  useEffect(() => {
    const t = window.setInterval(() => !document.hidden && res.reload(), 20000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const assign = async (s) => {
    const pid = choice[s.id] || s.partner?.id;
    if (!pid) return toast.error("Choose a delivery partner first.");
    setBusyId(s.id);
    try {
      await sellerApi.assignShipment(s.id, Number(pid));
      toast.success("Delivery partner assigned.");
      res.reload();
    } catch (e) {
      toast.error(parseApiError(e).message);
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <PageHeader title="Deliveries" subtitle="Assign a delivery partner to each shipped parcel" />
      <section className="panel flush">
        {res.error ? (
          <EmptyState icon="alert" title="Couldn't load deliveries" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        ) : res.loading && !res.data ? (
          <div className="pad"><Skeleton className="sk-hero" /></div>
        ) : rows.length === 0 ? (
          <EmptyState icon="truck" title="No shipments yet" text="When you mark an order item as shipped, a shipment appears here for you to assign." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Order</th><th>Items</th><th>Status</th><th>Delivery partner</th><th /></tr></thead>
              <tbody>
                {rows.map((s) => {
                  const locked = !["awaiting_partner", "assigned"].includes(s.status);
                  return (
                    <tr key={s.id}>
                      <td><b>{s.order_code}</b><small className="muted block">{s.customer_name}</small></td>
                      <td className="wrap">{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</td>
                      <td>
                        <StatusBadge status={s.status} />
                        {s.status === "out_for_delivery" && s.eta && <small className="muted block">ETA {new Date(s.eta).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</small>}
                      </td>
                      <td>
                        {locked ? (
                          <span>{s.partner?.name || "—"}</span>
                        ) : (
                          <select className="ctl" aria-label={`Partner for ${s.order_code}`} value={choice[s.id] ?? s.partner?.id ?? ""} onChange={(e) => setChoice({ ...choice, [s.id]: e.target.value })}>
                            <option value="">Select a partner…</option>
                            {partners.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.active_shipments} active</option>)}
                          </select>
                        )}
                      </td>
                      <td className="right nowrap">
                        {!locked && <button className="btn btn-primary btn-sm" disabled={busyId === s.id} onClick={() => assign(s)}>{s.partner ? "Reassign" : "Assign"}</button>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {!res.loading && partners.length === 0 && rows.length > 0 && (
        <p className="muted small">No delivery partners are on duty right now. Ask SmartCart support to onboard or enable one.</p>
      )}
      <PickupCard />
    </>
  );
}
