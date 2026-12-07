import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Logo from "./Logo.jsx";
import { catalogApi } from "../services/shop.js";
import { hasImage } from "../utils/storefront.js";
import { useStorefrontTheme } from "../utils/theme.js";
import "../styles/auth-glass.css";

const POINTS = ["Free, tracked delivery on every order", "Secure payments, clear prices", "Sellers we vet before they sell"];

/**
 * Sign-in / sign-up shell: a dark scene with the store's own product photos softly blurred behind a
 * frosted-glass card. (Drop /public/landing/auth-bg.jpg in to add a photograph behind everything.)
 */
export default function AuthLayout({ title, subtitle, children, footer, kicker, heading, blurb, points, wide }) {
  useStorefrontTheme();
  const [shots, setShots] = useState([]);
  useEffect(() => {
    let alive = true;
    catalogApi.products({ sort: "newest", page_size: 8 })
      .then(({ data }) => alive && setShots((data.results || []).filter(hasImage).slice(0, 4)))
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  return (
    <div className="gl-page">
      <div className="gl-bg" aria-hidden="true">
        <span className="gl-photo" />
        <span className="gl-orb gl-orb-a" /><span className="gl-orb gl-orb-b" />
        <div className="gl-tiles">{shots.map((p, i) => <img key={p.id} className={`gl-tile gl-tile-${i}`} src={p.image_url} alt="" loading="lazy" />)}</div>
        <span className="gl-grid" /><span className="gl-vignette" />
      </div>
      <div className="gl-wrap">
        <header className="gl-top">
          <Link to="/" aria-label="SmartCart home"><Logo variant="dark" /></Link>
          <Link to="/" className="gl-back">← Back to store</Link>
        </header>
        <div className="gl-main">
          <section className="gl-brand">
            <span className="gl-kicker">{kicker || "Welcome to SmartCart"}</span>
            <h2>{heading || <>Shop at the <em>speed of now.</em></>}</h2>
            <p>{blurb || "Thoughtful finds from sellers we trust, with every order tracked from the shelf to your door."}</p>
            <ul className="gl-points">{(points || POINTS).map((t) => <li key={t}><i aria-hidden="true">✓</i>{t}</li>)}</ul>
          </section>
          <section className={`gl-card${wide ? " gl-card-wide" : ""}`} aria-labelledby="gl-title">
            <h1 id="gl-title">{title}</h1>
            <p className="gl-sub">{subtitle}</p>
            {children}
            {footer && <p className="gl-footer">{footer}</p>}
          </section>
        </div>
      </div>
    </div>
  );
}
