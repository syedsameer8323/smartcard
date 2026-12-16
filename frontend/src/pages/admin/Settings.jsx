import { useEffect, useState } from "react";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";

export default function Settings() {
  const toast = useToast();
  const res = useAsync(() => adminApi.settings(), []);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (res.data) setForm({
      gst_percent: String(Number(res.data.gst_percent)),
      return_window_days: String(res.data.return_window_days ?? 7),
      delivery_partner_fee: String(Number(res.data.delivery_partner_fee ?? 40)),
      local_delivery_km: String(res.data.local_delivery_km ?? 40),
      seller_logistics_fee: String(Number(res.data.seller_logistics_fee ?? 0)),
      auto_assign_partners: !!res.data.auto_assign_partners,
      online_refunds_need_approval: res.data.online_refunds_need_approval !== false,
      email_notifications_enabled: res.data.email_notifications_enabled !== false,
      email_admin_alerts: res.data.email_admin_alerts !== false,
    });
  }, [res.data]);

  if (res.error) return <><PageHeader title="Settings" /><EmptyState icon="alert" title="Couldn't load settings" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} /></>;
  if (!form) return <><PageHeader title="Settings" /><Skeleton className="sk-hero" /></>;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { await adminApi.saveSettings(form); toast.success("Settings saved."); res.reload(); }
    catch (err) { toast.error(errorText(err)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Settings" subtitle="Tax, returns and how SmartCart runs deliveries" />
      <form className="panel" onSubmit={save} style={{ maxWidth: 560 }}>
        <div className="adm-field">
          <label>Shipping for customers</label>
          <div className="status status-delivered" style={{ alignSelf: "flex-start" }}>Always free</div>
          <small className="muted">SmartCart promises free shipping, so customers are never charged for delivery. SmartCart pays the delivery partners and couriers itself (see the delivery costs below and the Economics tab under Delivery).</small>
        </div>
        <div className="adm-field"><label htmlFor="s-ret">Return window (days after delivery)</label><input id="s-ret" className="ctl" inputMode="numeric" value={form.return_window_days} onChange={set("return_window_days")} /><small className="muted">How long customers can ask for a return or replacement. Use 0 to switch returns off.</small></div>
        <div className="adm-field"><label htmlFor="s-gst">GST included in prices (%)</label><input id="s-gst" className="ctl" inputMode="decimal" value={form.gst_percent} onChange={set("gst_percent")} /><small className="muted">Prices already include GST. This only shows the GST portion at checkout; it does not add tax.</small></div>

        <h3 style={{ margin: "1.2rem 0 .2rem" }}>Delivery (paid by SmartCart)</h3>
        <div className="adm-field"><label htmlFor="s-ldk">Local delivery distance (km)</label><input id="s-ldk" className="ctl" inputMode="numeric" value={form.local_delivery_km} onChange={set("local_delivery_km")} /><small className="muted">Parcels going further than this between the seller's pickup point and the customer are sent by courier, so delivery partners only do local trips.</small></div>
        <div className="adm-field"><label htmlFor="s-dpf">Delivery partner fee per parcel (₹)</label><input id="s-dpf" className="ctl" inputMode="decimal" value={form.delivery_partner_fee} onChange={set("delivery_partner_fee")} /><small className="muted">What SmartCart pays a delivery partner for each parcel they deliver. Changing it affects future deliveries only.</small></div>
        <div className="adm-field">
          <label htmlFor="s-auto" style={{ display: "flex", gap: ".5rem", alignItems: "center" }}>
            <input id="s-auto" type="checkbox" checked={form.auto_assign_partners} onChange={(e) => setForm({ ...form, auto_assign_partners: e.target.checked })} />
            Assign the nearest free rider automatically
          </label>
          <small className="muted">When a seller marks a parcel ready, SmartCart picks the nearest on-duty rider within range. If nobody is in range you are asked to book a courier. Leave it off to assign every parcel by hand.</small>
        </div>

        <div className="adm-field">
          <label htmlFor="s-ref" style={{ display: "flex", gap: ".5rem", alignItems: "center" }}>
            <input id="s-ref" type="checkbox" checked={form.online_refunds_need_approval} onChange={(e) => setForm({ ...form, online_refunds_need_approval: e.target.checked })} />
            Online refunds wait for an admin to approve them
          </label>
          <small className="muted">When on, refunds for online payments appear under Payments for you to approve (or to refund yourself), just like cash-on-delivery refunds. When off, they go to Razorpay automatically.</small>
        </div>

        <div className="adm-field">
          <label htmlFor="s-mail" style={{ display: "flex", gap: ".5rem", alignItems: "center" }}>
            <input id="s-mail" type="checkbox" checked={form.email_notifications_enabled} onChange={(e) => setForm({ ...form, email_notifications_enabled: e.target.checked })} />
            Also email important notifications
          </label>
          <small className="muted">Refunds, returns, pickups, payouts, support replies and similar updates reach customers, sellers and delivery partners by email as well as in the app. Turn off to pause these emails (sign-in codes and order emails are not affected).</small>
        </div>
        <div className="adm-field">
          <label htmlFor="s-mail-admin" style={{ display: "flex", gap: ".5rem", alignItems: "center" }}>
            <input id="s-mail-admin" type="checkbox" disabled={!form.email_notifications_enabled} checked={form.email_admin_alerts} onChange={(e) => setForm({ ...form, email_admin_alerts: e.target.checked })} />
            Email admins when something needs them
          </label>
          <small className="muted">New seller applications, refunds to approve or that failed, disputes, failed deliveries and support requests.</small>
        </div>

        <h3 style={{ margin: "1.2rem 0 .2rem" }}>How delivery pays for itself</h3>
        <div className="adm-field"><label htmlFor="s-slf">Delivery fee charged to sellers per parcel (₹)</label><input id="s-slf" className="ctl" inputMode="decimal" value={form.seller_logistics_fee} onChange={set("seller_logistics_fee")} /><small className="muted">Taken from the seller's earnings for every parcel SmartCart delivers, on top of the commission. Use 0 if commission alone covers delivery. The Economics tab under Delivery shows whether your revenue covers rider and courier costs.</small></div>
        <button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button>
      </form>
    </>
  );
}
