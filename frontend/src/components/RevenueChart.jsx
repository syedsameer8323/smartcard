import { useState } from "react";
import { money } from "../utils/format.js";
import "../styles/phase4.css";

/* A fixed-size bar chart: the same height and layout for every range, a labelled y-axis with gridlines,
   a handful of evenly spaced x-axis labels (never one per bar) and a tooltip on hover. */

const NICE = [1, 2, 4, 6, 8, 10]; // times a power of ten; each divides by 4 into clean steps
function niceMax(v) {
  if (v <= 0) return 100;
  const p = 10 ** Math.floor(Math.log10(v));
  const f = v / p;
  return (NICE.find((n) => f <= n) || 10) * p;
}
const compact = (n) => (n >= 1e7 ? `₹${+(n / 1e7).toFixed(1)}Cr` : n >= 1e5 ? `₹${+(n / 1e5).toFixed(1)}L` : n >= 1e3 ? `₹${+(n / 1e3).toFixed(1)}k` : `₹${n}`);
const d = (iso) => new Date(`${iso}T00:00:00`);
const fmt = (iso, opts) => d(iso).toLocaleDateString("en-IN", opts);

function axisLabel(iso, gran, count) {
  if (gran === "month") return fmt(iso, { month: "short", year: "2-digit" });
  if (gran === "day" && count <= 7) return fmt(iso, { weekday: "short", day: "numeric" });
  return fmt(iso, { day: "numeric", month: "short" });
}
function tipTitle(iso, gran) {
  if (gran === "month") return fmt(iso, { month: "long", year: "numeric" });
  if (gran === "week") return `Week of ${fmt(iso, { day: "numeric", month: "short", year: "numeric" })}`;
  return fmt(iso, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}

export default function RevenueChart({ data, granularity = "day", label }) {
  const [hover, setHover] = useState(null);
  const values = data.map((p) => Number(p.revenue));
  const top = niceMax(Math.max(...values, 0));
  const ticks = [0, 1, 2, 3, 4].map((i) => (top / 4) * i);
  const n = data.length;
  const step = n <= 8 ? 1 : Math.ceil(n / 8);
  const gap = n > 60 ? 1 : n > 31 ? 2 : n > 14 ? 3 : n > 8 ? 6 : 14;
  const total = values.reduce((a, v) => a + v, 0);
  const best = values.indexOf(Math.max(...values));
  const summary = total > 0
    ? `${label}. Total ${money(total)}. Best ${granularity === "month" ? "month" : granularity === "week" ? "week" : "day"}: ${tipTitle(data[best].date, granularity)}, ${money(values[best])}.`
    : `${label}. No sales in this period.`;
  const hv = hover !== null ? values[hover] : 0;
  const hx = hover !== null ? ((hover + 0.5) / n) * 100 : 0;

  return (
    <div className="rc" role="img" aria-label={summary} style={{ "--gap": `${gap}px` }}>
      <div className="rc-y" aria-hidden="true">
        {ticks.map((t, i) => <span key={t} style={{ bottom: `${i * 25}%` }}>{compact(t)}</span>)}
      </div>
      <div className="rc-plot" onMouseLeave={() => setHover(null)}>
        {ticks.slice(1).map((t, i) => <i key={t} className="rc-grid" style={{ bottom: `${(i + 1) * 25}%` }} />)}
        <div className="rc-cols">
          {data.map((p, i) => (
            <div key={p.date} className={`rc-col ${hover === i ? "on" : ""}`} onMouseEnter={() => setHover(i)} onTouchStart={() => setHover(i)}>
              <div className={`rc-bar ${values[i] > 0 ? "" : "zero"}`} style={values[i] > 0 ? { height: `${Math.max((values[i] / top) * 100, 1.5)}%` } : undefined} />
            </div>
          ))}
        </div>
        {total === 0 && <p className="rc-empty">No sales in this period</p>}
        {hover !== null && (
          <div className={`rc-tip ${hx < 14 ? "l" : hx > 86 ? "r" : ""}`} style={{ left: `${hx}%`, bottom: `min(calc(${(hv / top) * 100}% + 10px), calc(100% - 54px))` }} role="status">
            <small>{tipTitle(data[hover].date, granularity)}</small>
            <b>{money(hv)}</b>
          </div>
        )}
      </div>
      <div className="rc-x" aria-hidden="true">
        {data.map((p, i) => (
          <span key={p.date} className="rc-xl">{i % step === 0 ? <i>{axisLabel(p.date, granularity, n)}</i> : null}</span>
        ))}
      </div>
    </div>
  );
}
