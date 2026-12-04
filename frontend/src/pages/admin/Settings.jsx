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
  useEffect(() => { if (res.data) setForm({ shipping_fee: String(Number(res.data.shipping_fee)), free_shipping_above: String(Number(res.data.free_shipping_above)), gst_percent: String(Number(res.data.gst_percent)), return_window_days: String(res.data.return_window_days ?? 7), delivery_partner_fee: String(Number(res.data.delivery_partner_fee ?? 40)) }); }, [res.data]);

  if (res.error) return <><PageHeader title="Settings" /><EmptyState icon="alert" title="Couldn't load settings" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} /></>;
  if (!form) return <><PageHeader title="Settings" /><Skeleton className="sk-hero" /></>;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { await adminApi.saveSettings(form); toast.success("Settings saved. Customers see the new rates after they reload."); res.reload(); }
    catch (err) { toast.error(errorText(err)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Settings" subtitle="Shipping and tax shown to customers" />
      <form className="panel" onSubmit={save} style={{ maxWidth: 520 }}>
        <div className="adm-field"><label htmlFor="s-ship">Shipping fee (₹)</label><input id="s-ship" className="ctl" inputMode="decimal" value={form.shipping_fee} onChange={set("shipping_fee")} /><small className="muted">0 means shipping is always free.</small></div>
        <div className="adm-field"><label htmlFor="s-free">Free shipping above (₹)</label><input id="s-free" className="ctl" inputMode="decimal" value={form.free_shipping_above} onChange={set("free_shipping_above")} /><small className="muted">Orders at or above this amount (after discounts) ship free. 0 means no threshold.</small></div>
        <div className="adm-field"><label htmlFor="s-ret">Return window (days after delivery)</label><input id="s-ret" className="ctl" inputMode="numeric" value={form.return_window_days} onChange={set("return_window_days")} /><small className="muted">How long customers can ask for a return or replacement. Use 0 to switch returns off.</small></div>
        <div className="adm-field"><label htmlFor="s-gst">GST included in prices (%)</label><input id="s-gst" className="ctl" inputMode="decimal" value={form.gst_percent} onChange={set("gst_percent")} /><small className="muted">Prices already include GST. This only shows the GST portion at checkout; it does not add tax.</small></div>
        <div className="adm-field"><label htmlFor="s-dpf">Delivery partner fee per parcel (₹)</label><input id="s-dpf" className="ctl" inputMode="decimal" value={form.delivery_partner_fee} onChange={set("delivery_partner_fee")} /><small className="muted">Paid to a delivery partner for each parcel they deliver. Shown in their Earnings tab; changing it affects future deliveries only.</small></div>
        <button className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : "Save settings"}</button>
      </form>
    </>
  );
}
