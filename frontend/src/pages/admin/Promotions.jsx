import { useState } from "react";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { money } from "../../utils/format.js";

const BLANK_COUPON = { code: "", discount_type: "percentage", discount_value: "", minimum_order_value: "0", usage_limit: "", expires_at: "" };
const BLANK_BANNER = { title: "", subtitle: "", image_url: "", link_url: "", sort_order: "0", is_active: true };
const toIso = (local) => (local ? new Date(local).toISOString() : null);

function Coupons() {
  const toast = useToast();
  const [scope, setScope] = useState("");
  const [page, setPage] = useState(1);
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.coupons({ scope, page }), [scope, page]);
  const rows = res.data?.results || [];
  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); setForm(null); setRemoving(null); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  const create = () => run(() => adminApi.createCoupon({
    code: form.code, discount_type: form.discount_type, discount_value: form.discount_value,
    minimum_order_value: form.minimum_order_value || "0", usage_limit: form.usage_limit ? Number(form.usage_limit) : null, expires_at: toIso(form.expires_at),
  }), "Coupon created");

  return (
    <section className="panel flush">
      <div className="toolbar">
        <div className="seg" role="tablist">{[["", "All"], ["platform", "Platform-wide"], ["seller", "Sellers'"]].map(([v, l]) => <button key={v} role="tab" aria-selected={scope === v} className={scope === v ? "on" : ""} onClick={() => { setScope(v); setPage(1); }}>{l}</button>)}</div>
        <button className="btn btn-primary" onClick={() => setForm({ ...BLANK_COUPON })}>New platform coupon</button>
      </div>
      {res.error ? <EmptyState icon="alert" title="Couldn't load coupons" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
        : rows.length === 0 ? <EmptyState icon="percent" title="No coupons" text="Create a platform-wide coupon that works on every seller's products." />
        : <div className="table-wrap"><table className="table">
          <thead><tr><th>Code</th><th>Discount</th><th>Min. order</th><th>Used</th><th>Expires</th><th>Owner</th><th>Active</th><th /></tr></thead>
          <tbody>{rows.map((c) => (
            <tr key={c.id}>
              <td><b>{c.code}</b></td>
              <td>{c.discount_type === "percentage" ? `${Number(c.discount_value)}%` : money(c.discount_value)}</td>
              <td>{Number(c.minimum_order_value) > 0 ? money(c.minimum_order_value) : "—"}</td>
              <td>{c.usage_count}{c.usage_limit ? ` / ${c.usage_limit}` : ""}</td>
              <td>{c.expires_at ? new Date(c.expires_at).toLocaleDateString("en-IN") : "Never"}</td>
              <td>{c.seller_name || "Platform"}</td>
              <td><input type="checkbox" className="switch" checked={c.is_active} disabled={busy} onChange={() => run(() => adminApi.updateCoupon(c.id, { is_active: !c.is_active }), c.is_active ? "Coupon deactivated" : "Coupon activated")} aria-label={`Active: ${c.code}`} /></td>
              <td><button className="btn btn-outline btn-sm" onClick={() => setRemoving(c)}>Delete</button></td>
            </tr>
          ))}</tbody>
        </table></div>}
      {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}

      {form && <ConfirmModal title="New platform coupon" message="Works on every seller's products." confirmLabel="Create coupon" busy={busy} confirmDisabled={!form.code.trim() || !form.discount_value} onClose={() => setForm(null)} onConfirm={create}>
        <div className="adm-field"><label htmlFor="c-code">Code</label><input id="c-code" className="ctl" maxLength={40} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} /></div>
        <div className="adm-field"><label htmlFor="c-type">Type</label><select id="c-type" className="ctl" value={form.discount_type} onChange={(e) => setForm({ ...form, discount_type: e.target.value })}><option value="percentage">Percentage off</option><option value="fixed">Fixed amount off</option></select></div>
        <div className="adm-field"><label htmlFor="c-val">{form.discount_type === "percentage" ? "Percent (1 to 100)" : "Amount (₹)"}</label><input id="c-val" className="ctl" inputMode="decimal" value={form.discount_value} onChange={(e) => setForm({ ...form, discount_value: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="c-min">Minimum order (₹)</label><input id="c-min" className="ctl" inputMode="decimal" value={form.minimum_order_value} onChange={(e) => setForm({ ...form, minimum_order_value: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="c-lim">Usage limit (blank = unlimited)</label><input id="c-lim" className="ctl" inputMode="numeric" value={form.usage_limit} onChange={(e) => setForm({ ...form, usage_limit: e.target.value.replace(/\D/g, "") })} /></div>
        <div className="adm-field"><label htmlFor="c-exp">Expires (optional)</label><input id="c-exp" className="ctl" type="datetime-local" value={form.expires_at} onChange={(e) => setForm({ ...form, expires_at: e.target.value })} /></div>
      </ConfirmModal>}
      {removing && <ConfirmModal title={`Delete ${removing.code}?`} message="Coupons that have been used can only be deactivated." confirmLabel="Delete" busy={busy} onClose={() => setRemoving(null)} onConfirm={() => run(() => adminApi.deleteCoupon(removing.id), "Coupon deleted")} />}
    </section>
  );
}

function Banners() {
  const toast = useToast();
  const res = useAsync(() => adminApi.banners(), []);
  const rows = Array.isArray(res.data) ? res.data : res.data?.results || [];
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); setForm(null); setRemoving(null); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };
  const save = () => {
    const body = { title: form.title, subtitle: form.subtitle, image_url: form.image_url, link_url: form.link_url, sort_order: Number(form.sort_order) || 0, is_active: form.is_active };
    return form.id ? run(() => adminApi.updateBanner(form.id, body), "Banner updated") : run(() => adminApi.createBanner(body), "Banner added");
  };

  return (
    <section className="panel flush">
      <div className="toolbar"><span className="muted small">Shown on the customer home page, lowest order first.</span><button className="btn btn-primary" onClick={() => setForm({ ...BLANK_BANNER })}>Add banner</button></div>
      {res.error ? <EmptyState icon="alert" title="Couldn't load banners" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
        : rows.length === 0 ? <EmptyState icon="star" title="No banners yet" text="Add a promotional image with a link, for example to /shop." />
        : <div className="table-wrap"><table className="table">
          <thead><tr><th>Banner</th><th>Link</th><th>Order</th><th>Live</th><th /></tr></thead>
          <tbody>{rows.map((b) => (
            <tr key={b.id}>
              <td><div className="cell-product"><div className="thumb-sm"><img src={b.image_url} alt="" style={{ width: "100%", height: "100%", objectFit: "cover" }} /></div><div><b>{b.title}</b><small className="muted">{b.subtitle}</small></div></div></td>
              <td className="adm-detail">{b.link_url || "—"}</td><td>{b.sort_order}</td>
              <td><input type="checkbox" className="switch" checked={b.is_active} disabled={busy} onChange={() => run(() => adminApi.updateBanner(b.id, { is_active: !b.is_active }), b.is_active ? "Banner hidden" : "Banner is live")} aria-label={`Live: ${b.title}`} /></td>
              <td><div className="adm-actions"><button className="btn btn-outline btn-sm" onClick={() => setForm({ ...b, subtitle: b.subtitle || "", link_url: b.link_url || "", sort_order: String(b.sort_order) })}>Edit</button><button className="btn btn-outline btn-sm" onClick={() => setRemoving(b)}>Delete</button></div></td>
            </tr>
          ))}</tbody>
        </table></div>}

      {form && <ConfirmModal title={form.id ? "Edit banner" : "Add banner"} message="" confirmLabel="Save" busy={busy} confirmDisabled={!form.title.trim() || !form.image_url.trim()} onClose={() => setForm(null)} onConfirm={save}>
        <div className="adm-field"><label htmlFor="b-title">Title</label><input id="b-title" className="ctl" maxLength={100} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="b-sub">Subtitle (optional)</label><input id="b-sub" className="ctl" maxLength={160} value={form.subtitle} onChange={(e) => setForm({ ...form, subtitle: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="b-img">Image link (https://)</label><input id="b-img" className="ctl" value={form.image_url} onChange={(e) => setForm({ ...form, image_url: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="b-link">Opens (e.g. /shop, optional)</label><input id="b-link" className="ctl" value={form.link_url} onChange={(e) => setForm({ ...form, link_url: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="b-order">Display order</label><input id="b-order" className="ctl" inputMode="numeric" value={form.sort_order} onChange={(e) => setForm({ ...form, sort_order: e.target.value.replace(/\D/g, "") })} /></div>
      </ConfirmModal>}
      {removing && <ConfirmModal title={`Delete "${removing.title}"?`} message="This cannot be undone." confirmLabel="Delete" busy={busy} onClose={() => setRemoving(null)} onConfirm={() => run(() => adminApi.deleteBanner(removing.id), "Banner deleted")} />}
    </section>
  );
}

export default function Promotions() {
  const [tab, setTab] = useState("coupons");
  return (
    <>
      <PageHeader title="Promotions" subtitle="Platform-wide coupons and homepage banners" />
      <div className="seg" role="tablist" style={{ marginBottom: "1rem" }}>{[["coupons", "Coupons"], ["banners", "Banners"]].map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}</button>)}</div>
      {tab === "coupons" ? <Coupons /> : <Banners />}
    </>
  );
}
