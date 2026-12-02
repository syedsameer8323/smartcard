import { Link } from "react-router-dom";
import Reveal from "../Reveal.jsx";
import Tilt from "../Tilt.jsx";
import { ArrowUpRight } from "../Glyphs.jsx";
import { hasImage } from "../../utils/storefront.js";
import "../../styles/landing.css";

const SHOP = ["Browse products from vetted sellers", "Free, tracked delivery", "Easy returns and replacements"];
const SELL = ["Your own store dashboard", "Earnings, commission and payouts", "Packing slips, labels and bulk upload"];

function Photos({ items }) {
  const shots = items.filter(hasImage).slice(0, 2);
  if (!shots.length) return <span className="lx-panel-art" aria-hidden="true" />;
  return (
    <span className="lx-panel-art" aria-hidden="true">
      {shots.map((p, i) => <img key={p.id} src={p.image_url} alt="" loading="lazy" className={`lx-pa-${i}`} />)}
    </span>
  );
}

/** Two clear doors: shoppers and sellers. Signing in stays one form, because the account already knows its role. */
export default function EntryPanels({ products = [], shopTo, sellTo, signedIn }) {
  const withImg = products.filter(hasImage);
  return (
    <section className="sec lx-paths" id="get-started" aria-labelledby="lx-paths-h">
      <div className="container">
        <Reveal>
          <div className="lx-paths-head">
            <span className="kicker">Choose your path</span>
            <h2 id="lx-paths-h">One marketplace, <span className="grad-text">two ways in.</span></h2>
          </div>
        </Reveal>
        <div className="lx-paths-grid">
          <Reveal>
            <Tilt className="lx-panel-tilt" max={4}>
              <article className="lx-panel lx-panel-shop">
                <Photos items={withImg.slice(0, 2)} />
                <span className="lx-tag">For shoppers</span>
                <h3>Find something you'll love.</h3>
                <ul>{SHOP.map((t) => <li key={t}>{t}</li>)}</ul>
                <div className="lx-panel-actions">
                  <Link to={shopTo} className="btn btn-primary">{signedIn ? "Open the store" : "Start shopping"}<ArrowUpRight size={16} /></Link>
                </div>
              </article>
            </Tilt>
          </Reveal>
          <Reveal delay={90}>
            <Tilt className="lx-panel-tilt" max={4}>
              <article className="lx-panel lx-panel-sell">
                <Photos items={withImg.slice(2, 4)} />
                <span className="lx-tag">For sellers</span>
                <h3>Turn your products into a store.</h3>
                <ul>{SELL.map((t) => <li key={t}>{t}</li>)}</ul>
                <div className="lx-panel-actions">
                  <Link to={sellTo} className="btn btn-primary">{signedIn ? "Seller dashboard" : "Start selling"}<ArrowUpRight size={16} /></Link>
                </div>
              </article>
            </Tilt>
          </Reveal>
        </div>
        {!signedIn && <p className="lx-paths-note">Already have an account? <Link to="/login">Log in</Link>. One sign-in works for shoppers and sellers alike.</p>}
      </div>
    </section>
  );
}
