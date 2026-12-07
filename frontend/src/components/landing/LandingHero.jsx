import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import Countdown from "../Countdown.jsx";
import { ArrowUpRight } from "../Glyphs.jsx";
import { money } from "../../utils/format.js";
import { percentText } from "../../utils/offers.js";
import { hasImage } from "../../utils/storefront.js";
import "../../styles/landing.css";

function Card({ product, className }) {
  if (!product) return <div className={`lx-card lx-ph ${className}`} aria-hidden="true"><span className="lx-sheen" /></div>;
  return (
    <Link to={`/product/${product.id}`} className={`lx-card ${className}`} aria-label={`${product.name}, ${money(product.sale_price ?? product.price)}`}>
      <img src={product.image_url} alt="" loading="eager" decoding="async" />
      <span className="lx-sheen" aria-hidden="true" />
      <span className="lx-cap">
        <small>{product.category_detail?.name || "Just in"}</small>
        <strong>{product.name}</strong>
        <em>{money(product.sale_price ?? product.price)}</em>
      </span>
    </Link>
  );
}

/**
 * Cinematic, always-dark hero: product photography in layers with real depth (perspective + parallax),
 * an outlined "SMART" word that the photos overlap, and glass UI chips floating at different distances.
 * Every number comes from live data; add /public/landing/hero.jpg to place a photograph behind it all.
 */
export default function LandingHero({ title, text, primary, secondary, tertiary, products = [], facts = [], offer }) {
  const hero = useRef(null);
  const photos = products.filter(hasImage);
  const [center, left, right] = photos;

  useEffect(() => {
    const node = hero.current;
    if (!node || !window.matchMedia || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return undefined;
    let frame = 0;
    const set = (k, v) => node.style.setProperty(k, v);
    const onMove = (e) => {
      if (e.pointerType !== "mouse" || frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const r = node.getBoundingClientRect();
        set("--mx", (((e.clientX - r.left) / r.width) * 2 - 1).toFixed(3));
        set("--my", (((e.clientY - r.top) / r.height) * 2 - 1).toFixed(3));
      });
    };
    const onLeave = () => { set("--mx", "0"); set("--my", "0"); };
    let scrollFrame = 0;
    const onScroll = () => {
      if (scrollFrame) return;
      scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; set("--sy", String(Math.min(window.scrollY, 900))); });
    };
    node.addEventListener("pointermove", onMove);
    node.addEventListener("pointerleave", onLeave);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      node.removeEventListener("pointermove", onMove);
      node.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("scroll", onScroll);
      if (frame) cancelAnimationFrame(frame);
      if (scrollFrame) cancelAnimationFrame(scrollFrame);
    };
  }, []);

  return (
    <section className="lx-hero" ref={hero} aria-label="SmartCart">
      <div className="lx-bg" aria-hidden="true">
        <img className="lx-photo" src="/landing/hero.jpg" alt="" onError={(e) => e.currentTarget.remove()} />
        <span className="lx-glow lx-glow-a" /><span className="lx-glow lx-glow-b" />
        <span className="lx-beams" /><span className="lx-lines" /><span className="lx-noise" />
      </div>
      <div className="lx-word" aria-hidden="true">SMART</div>

      <div className="container lx-layout">
        <div className="lx-copy">
          <span className="lx-eyebrow"><i />Shopping, upgraded</span>
          <h1>{title}</h1>
          <p>{text}</p>
          <div className="lx-actions">
            <Link to={primary.to} className="btn btn-primary btn-lg">{primary.label}<ArrowUpRight size={18} /></Link>
            {secondary && <Link to={secondary.to} className="lx-ghost">{secondary.label}</Link>}
            {tertiary && <Link to={tertiary.to} className="lx-ghost lx-ghost-ride"><span className="lx-ride-dot" aria-hidden="true" />{tertiary.label}</Link>}
          </div>
          {facts.length > 1 && (
            <dl className="lx-facts">{facts.map(([value, label]) => <div key={label}><dt>{value}</dt><dd>{label}</dd></div>)}</dl>
          )}
        </div>

        <div className="lx-stage">
          <div className="lx-stack">
            <Card product={right} className="lx-card-r" />
            <Card product={left} className="lx-card-l" />
            <Card product={center} className="lx-card-c" />
          </div>
          <div className="lx-chip lx-chip-track" aria-hidden="true">
            <span className="lx-pulse" />
            <span><b>Live order tracking</b><small>Every parcel followed to your door</small></span>
            <span className="lx-route"><i /></span>
          </div>
          <div className="lx-chip lx-chip-verified" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3 4 6v6c0 4.5 3.2 7.8 8 9 4.8-1.2 8-4.5 8-9V6z" /><path d="m9 12 2 2 4-4" /></svg>
            <span><b>Verified sellers</b><small>Approved before they sell</small></span>
          </div>
          {offer ? (
            <div className="lx-chip lx-chip-offer">
              <span><small>Live offer</small><b>{offer.name}</b><small>Up to {percentText(offer.max_discount_percent)} off</small></span>
              <Countdown to={offer.ends_at} />
            </div>
          ) : (
            <div className="lx-chip lx-chip-offer" aria-hidden="true"><span><small>Delivery</small><b>Free shipping</b><small>On every order</small></span></div>
          )}
        </div>
      </div>
      <a href="#collections" className="lx-scroll" aria-label="Scroll to collections"><span /></a>
    </section>
  );
}
