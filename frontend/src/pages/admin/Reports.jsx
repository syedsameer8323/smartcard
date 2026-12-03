import { useState } from "react";
import ExportMenu from "../../components/ExportMenu.jsx";
import { useToast } from "../../components/Toast.jsx";
import { PageHeader } from "../../components/ui.jsx";
import { adminApi, errorText, saveBlob } from "../../services/admin.js";

const REPORTS = [
  ["sales", "Sales (item level)", "Every item sold with seller, price, status and payment.", true],
  ["orders", "Orders", "One row per order with totals, discount, shipping and payment.", true],
  ["sellers", "Seller earnings", "Delivered sales, commission, payouts and balance per seller.", false],
  ["users", "Users", "All accounts with role, status and order count.", false],
  ["payouts", "Payouts", "Every payout you have recorded.", false],
];

export default function Reports() {
  const toast = useToast();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState("");

  const download = async (name, dated, fmt) => {
    setBusy(`${name}:${fmt}`);
    try {
      const { data } = await adminApi.report(name, { ...(dated ? { date_from: from || undefined, date_to: to || undefined } : {}), file_format: fmt });
      saveBlob(data, `smartcart-${name}.${fmt}`);
    } catch (e) {
      // error bodies of blob responses are blobs too; fall back to a generic message
      toast.error(e?.response?.status === 403 ? "You don't have access to reports." : errorText(e));
    } finally { setBusy(""); }
  };

  return (
    <>
      <PageHeader title="Reports" subtitle="Download data as an Excel workbook, a PDF, or a CSV for Google Sheets" />
      <section className="panel">
        <h3>Date range</h3>
        <p className="muted small">Applies to the sales and orders reports. Leave blank for everything.</p>
        <div className="adm-filters"><input className="ctl" type="date" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date" /><input className="ctl" type="date" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date" /></div>
      </section>
      <div className="two-col">
        {REPORTS.map(([name, title, text, dated]) => (
          <section className="panel" key={name}>
            <h3>{title}</h3>
            <p className="muted">{text}</p>
            <ExportMenu label="" busy={busy.startsWith(`${name}:`) ? busy.split(":")[1] : busy ? "wait" : ""} onExport={(fmt) => download(name, dated, fmt)} />
          </section>
        ))}
      </div>
    </>
  );
}
