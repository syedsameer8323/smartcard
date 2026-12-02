import "../../styles/landing.css";

const FALLBACK = ["Free shipping", "Secure payments", "Live tracking", "Verified sellers", "Easy returns"];

/** Slow, endless ribbon of category names (or store promises when there are no categories yet). */
export default function Marquee({ items = [] }) {
  const words = items.length ? items : FALLBACK;
  const row = [...words, ...words];
  return (
    <div className="lx-marquee" aria-hidden="true">
      <div className="lx-track">
        {[0, 1].map((k) => (
          <ul key={k}>{row.map((w, i) => <li key={`${w}${i}`}>{w}<i>✦</i></li>)}</ul>
        ))}
      </div>
    </div>
  );
}
