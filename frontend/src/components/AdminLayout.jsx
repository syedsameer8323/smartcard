import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import Icon from "./Icon.jsx";
import Avatar from "./Avatar.jsx";
import Logo from "./Logo.jsx";
import NotificationBell from "./NotificationBell.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { adminApi } from "../services/admin.js";
import "../styles/admin.css";

// [path, icon, label, end?, superOnly?] : support staff only see the entries that are not super-only.
const NAV = [
  ["/admin", "chart", "Dashboard", true],
  ["/admin/analytics", "chart", "Analytics"],
  ["/admin/orders", "truck", "Orders"],
  ["/admin/delivery", "truck", "Delivery"],
  ["/admin/products", "box", "Products"],
  ["/admin/categories", "list", "Categories"],
  ["/admin/returns", "box", "Returns"],
  ["/admin/return-pickups", "truck", "Return pickups"],
  ["/admin/reviews", "star", "Reviews"],
  ["/admin/service-areas", "truck", "Delivery areas"],
  ["/admin/sellers", "store", "Sellers"],
  ["/admin/users", "user", "Users"],
  ["/admin/support", "shield", "Support"],
  ["/admin/payments", "dollar", "Payments", false, true],
  ["/admin/finance", "dollar", "Finance", false, true],
  ["/admin/promotions", "percent", "Promotions", false, true],
  ["/admin/reports", "list", "Reports", false, true],
  ["/admin/settings", "edit", "Settings", false, true],
  ["/admin/staff", "user", "Staff", false, true],
  ["/admin/audit", "shield", "Audit log", false, true],
  ["/admin/activity", "list", "My activity"],
  ["/admin/account", "user", "My account"],
];

export default function AdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const [level, setLevel] = useState(null);
  useEffect(() => { setOpen(false); window.scrollTo(0, 0); }, [pathname]);
  useEffect(() => { adminApi.me().then(({ data }) => setLevel(data.level)).catch(() => setLevel("support")); }, []);
  const isSuper = level === "super";

  return <div className="seller">
    {open && <div className="scrim" onClick={() => setOpen(false)} />}
    <aside className={`sidebar ${open ? "open" : ""}`}>
      <div className="sidebar-top"><Logo light /><span className="role-chip">{isSuper ? "Admin" : "Support"}</span></div>
      <nav className="side-nav" aria-label="Admin">{NAV.filter(([, , , , superOnly]) => !superOnly || isSuper).map(([to, icon, label, end]) => <NavLink key={to} to={to} end={end}><Icon name={icon} size={19} />{label}</NavLink>)}</nav>
      <div className="side-user"><Avatar user={user} size="sm" tag="div" /><div><b>{user.name}</b><small>{user.email}</small></div><button className="icon-btn light" aria-label="Sign out" onClick={async () => { await logout(); navigate("/login"); }}><Icon name="logout" size={18} /></button></div>
    </aside>
    <div className="seller-body">
      <header className="seller-top"><button className="icon-btn" onClick={() => setOpen(true)} aria-label="Open menu"><Icon name="menu" /></button><Logo /><div style={{ marginLeft: "auto" }}><NotificationBell /></div></header>
      <div className="seller-page-topbar"><div><b>Admin console</b><small>{isSuper ? "Full access" : "Support access: view and answer tickets"}</small></div><NotificationBell /></div>
      <main className="seller-main"><Outlet context={{ level, isSuper }} /></main>
    </div>
  </div>;
}
