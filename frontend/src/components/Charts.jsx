import { useEffect, useRef, useState } from "react";
import "../styles/phase6.css";

/* Small, dependency-free chart kit (SVG + CSS) used by the admin Analytics page.
   Every chart is responsive, theme-aware (colours come from CSS variables), has hover/touch tooltips and a text summary for screen readers. */

export const PALETTE = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)", "var(--c6)", "var(--c7)"];

const INR = new Intl.NumberFormat("en-IN");
export const compactMoney = (n) => (n >= 1e7 ? `₹${+(n / 1e7).toFixed(1)}Cr` : n >= 1e5 ? `₹${+(n / 1e5).toFixed(1)}L` : n >= 1e3 ? `₹${+(n / 1e3).toFixed(1)}k` : `₹${Math.round(n)}`);
export const compactNum = (n) => (n >= 1e7 ? `${+(n / 1e7).toFixed(1)}Cr` : n >= 1e5 ? `${+(n / 1e5).toFixed(1)}L` : n >= 1e4 ? `${+(n / 1e3).toFixed(1)}k` : INR.format(Math.round(n)));

const NICE = [1, 2, 4, 6, 8, 10];
function niceMax(v) {
  if (v <= 0) return 4;
  const p = 10 ** Math.floor(Math.log10(v));
  return (NICE.find((n) => v / p <= n) || 10) * p;
}
const parse = (iso) => new Date(`${iso}T00:00:00`);
export function dateLabel(iso, gran, long = false) {
  const d = parse(iso);
  if (gran === "month") return d.toLocaleDateString("en-IN", long ? { month: "long", year: "numeric" } : { month: "short", year: "2-digit" });
  return d.toLocaleDateString("en-IN", long ? { weekday: "short", day: "numeric", month: "short", year: "numeric" } : { day: "numeric", month: "short" });
}

function useWidth(fallback = 640) {
  const ref = useRef(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const set = () => setW(Math.max(260, Math.round(el.clientWidth || fallback)));
    set();
    if (typeof ResizeObserver === "undefined") { window.addEventListener("resize", set); return () => window.removeEventListener("resize", set); }
    const ro = new ResizeObserver(set);
    ro.observe(el);
    return () => ro.disconnect();
  }, [fallback]);
  return [ref, w];
}

export const Legend = ({ items }) => (
  <ul className="ch-legend">{items.map((i) => <li key={i.label}><i style={{ background: i.color }} />{i.label}</li>)}</ul>
);

function Tip({ x, w, title, rows }) {
  const left = x > w * 0.62;
  return (
    <div className="ch-tip" style={left ? { right: `${w - x + 10}px` } : { left: `${x + 10}px` }} role="status">
      <b>{title}</b>
      {rows.map((r) => <span key={r.label}><i style={{ background: r.color }} />{r.label}<em>{r.value}</em></span>)}
    </div>
  );
}

function Grid({ w, m, ph, top, fmt }) {
  return [0, 1, 2, 3, 4].map((i) => {
    const y = m.t + ph - (ph * i) / 4;
    return (
      <g key={i}>
        <line x1={m.l} x2={w - m.r} y1={y} y2={y} className={i === 0 ? "ch-axis" : "ch-grid"} />
        <text x={m.l - 8} y={y + 4} textAnchor="end" className="ch-tick">{fmt((top / 4) * i)}</text>
      </g>
    );
  });
}

function XLabels({ n, xOf, labelOf, y, max = 6 }) {
  const step = Math.max(1, Math.ceil(n / max));
  const out = [];
  for (let i = 0; i < n; i += step) out.push(i);
  return out.map((i) => <text key={i} x={xOf(i)} y={y} textAnchor={i === 0 && n > 2 ? "start" : "middle"} className="ch-tick">{labelOf(i)}</text>);
}

/** Line / area chart over time. series: [{ key, label, color, area? }]; data rows hold the numbers under those keys. */
export function AreaChart({ data, series, gran = "day", fmt = compactNum, tipFmt, height = 240, label }) {
  const [ref, w] = useWidth();
  const [hover, setHover] = useState(null);
  const m = { l: 54, r: 14, t: 12, b: 28 };
  const n = data.length;
  const ph = height - m.t - m.b;
  const pw = w - m.l - m.r;
  const max = Math.max(...data.flatMap((d) => series.map((s) => Number(d[s.key]) || 0)), 0);
  const top = niceMax(max);
  const xOf = (i) => m.l + (n <= 1 ? pw / 2 : (pw * i) / (n - 1));
  const yOf = (v) => m.t + ph - (ph * (Number(v) || 0)) / top;
  const line = (s) => data.map((d, i) => `${i ? "L" : "M"}${xOf(i).toFixed(1)},${yOf(d[s.key]).toFixed(1)}`).join(" ");
  const area = (s) => `${line(s)} L${xOf(n - 1).toFixed(1)},${m.t + ph} L${xOf(0).toFixed(1)},${m.t + ph} Z`;
  const move = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * w;
    setHover(Math.min(n - 1, Math.max(0, Math.round(((px - m.l) / pw) * (n - 1)))));
  };
  const key = (e) => {
    if (e.key === "ArrowRight") setHover((h) => Math.min(n - 1, (h ?? -1) + 1));
    else if (e.key === "ArrowLeft") setHover((h) => Math.max(0, (h ?? n) - 1));
    else if (e.key === "Escape") setHover(null);
  };
  const empty = max === 0;
  return (
    <div className="ch" ref={ref}>
      <svg width={w} height={height} viewBox={`0 0 ${w} ${height}`} role="img" aria-label={label} tabIndex={0} onKeyDown={key} onBlur={() => setHover(null)}
        onPointerMove={move} onPointerLeave={() => setHover(null)}>
        <Grid w={w} m={m} ph={ph} top={top} fmt={fmt} />
        {series.map((s) => s.area !== false && series.indexOf(s) === 0 && <path key={`a${s.key}`} d={area(s)} fill={s.color} opacity=".14" />)}
        {series.map((s) => <path key={s.key} d={line(s)} fill="none" stroke={s.color} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />)}
        {n <= 31 && series.map((s) => data.map((d, i) => <circle key={`${s.key}${i}`} cx={xOf(i)} cy={yOf(d[s.key])} r={hover === i ? 4.5 : 2.2} fill={s.color} />))}
        <XLabels n={n} xOf={xOf} labelOf={(i) => dateLabel(data[i].date, gran)} y={height - 8} />
        {hover !== null && <line x1={xOf(hover)} x2={xOf(hover)} y1={m.t} y2={m.t + ph} className="ch-cross" />}
      </svg>
      {empty && <p className="ch-empty">No data in this period</p>}
      {hover !== null && !empty && (
        <Tip x={xOf(hover)} w={w} title={dateLabel(data[hover].date, gran, true)}
          rows={series.map((s) => ({ label: s.label, color: s.color, value: (tipFmt || fmt)(Number(data[hover][s.key]) || 0) }))} />
      )}
      {series.length > 1 && <Legend items={series.map((s) => ({ label: s.label, color: s.color }))} />}
    </div>
  );
}

/** Stacked columns over time. rows: [{ date, values: { name: number } }], names: stack order (bottom to top). */
export function StackedBars({ rows, names, gran = "day", fmt = compactMoney, height = 250, label }) {
  const [ref, w] = useWidth();
  const [hover, setHover] = useState(null);
  const m = { l: 54, r: 10, t: 12, b: 28 };
  const n = rows.length;
  const ph = height - m.t - m.b;
  const pw = w - m.l - m.r;
  const totals = rows.map((r) => names.reduce((a, k) => a + (r.values[k] || 0), 0));
  const top = niceMax(Math.max(...totals, 0));
  const slot = pw / n;
  const bw = Math.max(3, Math.min(34, slot * 0.7));
  const xOf = (i) => m.l + slot * i + slot / 2;
  const empty = Math.max(...totals, 0) === 0;
  return (
    <div className="ch" ref={ref}>
      <svg width={w} height={height} viewBox={`0 0 ${w} ${height}`} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
        <Grid w={w} m={m} ph={ph} top={top} fmt={fmt} />
        {rows.map((r, i) => {
          let y = m.t + ph;
          return (
            <g key={r.date} opacity={hover === null || hover === i ? 1 : 0.55}>
              {names.map((k, si) => {
                const h = ((r.values[k] || 0) / top) * ph;
                y -= h;
                return h > 0 ? <rect key={k} x={xOf(i) - bw / 2} y={y} width={bw} height={Math.max(h, 0.5)} fill={PALETTE[si % PALETTE.length]} rx={si === names.length - 1 ? 2 : 0} /> : null;
              })}
            </g>
          );
        })}
        <XLabels n={n} xOf={xOf} labelOf={(i) => dateLabel(rows[i].date, gran)} y={height - 8} max={n > 14 ? 6 : 8} />
        {rows.map((r, i) => <rect key={`h${r.date}`} x={m.l + slot * i} y={m.t} width={slot} height={ph} fill="transparent" onPointerEnter={() => setHover(i)} onPointerDown={() => setHover(i)} />)}
      </svg>
      {empty && <p className="ch-empty">No sales in this period</p>}
      {hover !== null && !empty && (
        <Tip x={xOf(hover)} w={w} title={dateLabel(rows[hover].date, gran, true)}
          rows={[...names].reverse().map((k) => ({ label: k, color: PALETTE[names.indexOf(k) % PALETTE.length], value: fmt(rows[hover].values[k] || 0) })).filter((r) => r.value !== fmt(0))
            .concat([{ label: "Total", color: "transparent", value: fmt(totals[hover]) }])} />
      )}
      <Legend items={names.map((k, i) => ({ label: k, color: PALETTE[i % PALETTE.length] }))} />
    </div>
  );
}

/** Ranked horizontal bars (top products, top sellers ...). items: [{ label, value, sub? }]. */
export function HBars({ items, fmt = compactNum, color = "var(--c1)", empty = "Nothing to show yet" }) {
  if (!items.length) return <p className="ch-none">{empty}</p>;
  const max = Math.max(...items.map((i) => i.value), 0) || 1;
  return (
    <ol className="hb">
      {items.map((i) => (
        <li key={i.label}>
          <div className="hb-top"><span title={i.label}>{i.label}</span><b>{fmt(i.value)}</b></div>
          <div className="hb-track"><i style={{ width: `${i.value > 0 ? Math.max((i.value / max) * 100, 2) : 0}%`, background: color }} /></div>
          {i.sub && <small>{i.sub}</small>}
        </li>
      ))}
    </ol>
  );
}

/** Horizontal bars split into parts (e.g. seller's share vs platform commission). items: [{ label, parts: { key: number } }]. */
export function StackedHBars({ items, parts, fmt = compactMoney, empty = "Nothing to show yet" }) {
  if (!items.length) return <p className="ch-none">{empty}</p>;
  const sum = (i) => parts.reduce((a, p) => a + (i.parts[p.key] || 0), 0);
  const max = Math.max(...items.map(sum), 0) || 1;
  return (
    <>
      <ol className="hb">
        {items.map((i) => (
          <li key={i.label}>
            <div className="hb-top"><span title={i.label}>{i.label}</span><b>{fmt(sum(i))}</b></div>
            <div className="hb-track">
              {parts.map((p) => (i.parts[p.key] > 0 ? <i key={p.key} title={`${p.label}: ${fmt(i.parts[p.key])}`} style={{ width: `${(i.parts[p.key] / max) * 100}%`, background: p.color }} /> : null))}
            </div>
          </li>
        ))}
      </ol>
      <Legend items={parts.map((p) => ({ label: p.label, color: p.color }))} />
    </>
  );
}

/** Donut with a legend. items: [{ label, value, color? }]. */
export function Donut({ items, fmt = compactNum, centre, label }) {
  const [hover, setHover] = useState(null);
  const list = items.filter((i) => i.value > 0).map((i, idx) => ({ ...i, color: i.color || PALETTE[idx % PALETTE.length] }));
  const total = list.reduce((a, i) => a + i.value, 0);
  const R = 56, C = 2 * Math.PI * R;
  let acc = 0;
  if (!total) return <p className="ch-none">Nothing to show yet</p>;
  const active = hover !== null ? list[hover] : null;
  return (
    <div className="donut">
      <svg viewBox="0 0 160 160" role="img" aria-label={label} className="donut-svg">
        <g transform="rotate(-90 80 80)">
          {list.map((i, idx) => {
            const len = (i.value / total) * C;
            const el = <circle key={i.label} cx="80" cy="80" r={R} fill="none" stroke={i.color} strokeWidth={hover === idx ? 26 : 22}
              strokeDasharray={`${Math.max(len - 1.5, 0.5)} ${C - Math.max(len - 1.5, 0.5)}`} strokeDashoffset={-acc}
              onPointerEnter={() => setHover(idx)} onPointerLeave={() => setHover(null)} />;
            acc += len;
            return el;
          })}
        </g>
        <text x="80" y="76" textAnchor="middle" className="donut-big">{active ? fmt(active.value) : centre?.value ?? fmt(total)}</text>
        <text x="80" y="95" textAnchor="middle" className="donut-small">{active ? active.label : centre?.label || "Total"}</text>
      </svg>
      <ul className="donut-legend">
        {list.map((i, idx) => (
          <li key={i.label} className={hover === idx ? "on" : ""} onPointerEnter={() => setHover(idx)} onPointerLeave={() => setHover(null)}>
            <i style={{ background: i.color }} /><span title={i.label}>{i.label}</span><b>{fmt(i.value)}</b><em>{Math.round((i.value / total) * 100)}%</em>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Grid of coloured cells. grid: rows x cols of numbers. */
export function Heatmap({ grid, rowLabels, colLabels, unit = "orders", label }) {
  const max = Math.max(...grid.flat(), 0);
  if (!max) return <p className="ch-none">No orders in this period</p>;
  return (
    <div className="heat" role="img" aria-label={label} style={{ "--cols": colLabels.length }}>
      <div className="heat-row heat-hd"><span />{colLabels.map((c) => <small key={c} className="heat-col">{c}</small>)}</div>
      {grid.map((row, r) => (
        <div className="heat-row" key={rowLabels[r]}>
          <small className="heat-lab">{rowLabels[r]}</small>
          {row.map((v, c) => <span key={c} className="heat-cell" title={`${rowLabels[r]} ${colLabels[c]}: ${v} ${unit}`} style={{ opacity: v ? 0.14 + 0.86 * (v / max) : 0.05 }}>{v > 0 && v === max ? v : ""}</span>)}
        </div>
      ))}
      <div className="heat-scale"><small>fewer</small><i /><small>more</small></div>
    </div>
  );
}
