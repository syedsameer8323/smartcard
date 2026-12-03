import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import Avatar from "../../components/Avatar.jsx";
import DeleteAccountPanel from "../../components/DeleteAccountPanel.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import PasswordStrength from "../../components/PasswordStrength.jsx";
import Spinner from "../../components/Spinner.jsx";
import { useToast } from "../../components/Toast.jsx";
import { PageHeader } from "../../components/ui.jsx";
import { useAuth } from "../../context/AuthContext.jsx";
import { authApi, parseApiError } from "../../services/api.js";
import { compressImage } from "../../utils/image.js";
import "../../styles/phase3b.css";

// Shortcuts differ by role: this page is shared by customers, sellers, admins and delivery partners.
const LINKS = {
  customer: [["/orders", "My orders"], ["/returns", "Returns"], ["/wishlist", "Wishlist"], ["/support", "Help & support"], ["/activity", "Activity history"]],
  seller: [["/seller", "Seller dashboard"], ["/seller/support", "Help & support"], ["/seller/activity", "Activity history"]],
  admin: [["/admin", "Admin console"], ["/admin/activity", "Activity history"]],
  delivery: [["/delivery", "My deliveries"], ["/delivery/activity", "Activity history"]],
};
const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];

export default function Profile() {
  const { user, getCurrentUser } = useAuth();
  const toast = useToast();
  const [name, setName] = useState(user.name);
  const [nameBusy, setNameBusy] = useState(false);
  const [nameError, setNameError] = useState("");
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState("");
  const fileRef = useRef(null);
  const [photoBusy, setPhotoBusy] = useState("");

  const choosePhoto = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = ""; // lets the same file be picked again later
    if (!file) return;
    if (!PHOTO_TYPES.includes(file.type)) { toast.error("Please choose a JPG, PNG or WebP photo."); return; }
    setPhotoBusy("upload");
    try {
      const small = await compressImage(file);
      if (small.size > 5 * 1024 * 1024) { toast.error("That photo is too large. Please choose one under 5 MB."); return; }
      await authApi.uploadAvatar(small);
      await getCurrentUser();
      toast.success("Profile photo updated");
    } catch (err) { toast.error(parseApiError(err).message); } finally { setPhotoBusy(""); }
  };
  const removePhoto = async () => {
    setPhotoBusy("remove");
    try { await authApi.removeAvatar(); await getCurrentUser(); toast.success("Profile photo removed"); }
    catch (err) { toast.error(parseApiError(err).message); } finally { setPhotoBusy(""); }
  };

  const saveName = async (e) => {
    e.preventDefault();
    setNameError("");
    if (name.trim().length < 2) { setNameError("Please enter your name."); return; }
    setNameBusy(true);
    try { await authApi.updateProfile(name); await getCurrentUser(); toast.success("Profile updated"); }
    catch (err) { setNameError(parseApiError(err).message); } finally { setNameBusy(false); }
  };

  const savePassword = async (e) => {
    e.preventDefault();
    setPwError("");
    if (!pw.new_password) { setPwError("Enter a new password."); return; }
    if (pw.new_password !== pw.confirm) { setPwError("The new passwords don't match."); return; }
    setPwBusy(true);
    try {
      const { data } = await authApi.changePassword({ current_password: pw.current_password, new_password: pw.new_password });
      toast.success(data.message);
      setPw({ current_password: "", new_password: "", confirm: "" });
    } catch (err) { setPwError(parseApiError(err).message); } finally { setPwBusy(false); }
  };
  const set = (k) => (e) => setPw((p) => ({ ...p, [k]: e.target.value }));

  return (
    <>
      <PageHeader title="My profile" subtitle="Your account details and security." />
      <div className="profile-grid">
        <section className="panel profile-card">
          <div className="profile-id"><Avatar user={user} size="xl" /><div><b>{user.name}</b><small className="muted block">{user.email}</small></div></div>
          <div className="avatar-edit">
            <input ref={fileRef} id="pf-photo" type="file" accept="image/jpeg,image/png,image/webp" onChange={choosePhoto} aria-label="Choose a profile photo" />
            <div className="btns">
              <button type="button" className="btn btn-outline btn-sm" disabled={!!photoBusy} onClick={() => fileRef.current?.click()}>{photoBusy === "upload" ? <><Spinner /> Uploading…</> : user.avatar_url ? "Change photo" : "Upload photo"}</button>
              {user.avatar_url && <button type="button" className="btn btn-ghost btn-sm" disabled={!!photoBusy} onClick={removePhoto}>{photoBusy === "remove" ? "Removing…" : "Remove"}</button>}
            </div>
            <small className="muted">JPG, PNG or WebP, up to 5 MB.</small>
          </div>
          <form onSubmit={saveName} noValidate>
            <div className="field"><label htmlFor="pf-name">Full name</label>
              <input id="pf-name" className="ctl" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} autoComplete="name" aria-invalid={!!nameError} /></div>
            <div className="field"><label htmlFor="pf-email">Email</label>
              <input id="pf-email" className="ctl" value={user.email} readOnly disabled /><small className="muted">Your email is your sign-in and can't be changed here.</small></div>
            {nameError && <p className="field-error">{nameError}</p>}
            <button className="btn btn-primary" disabled={nameBusy || name.trim() === user.name}>{nameBusy ? <><Spinner /> Saving…</> : "Save changes"}</button>
          </form>
          <nav className="profile-links" aria-label="Shortcuts">
            {(LINKS[user.role] || LINKS.customer).map(([to, label]) => <Link key={to} to={to}>{label}</Link>)}
          </nav>
        </section>

        <section className="panel profile-card">
          <h3>Change password</h3>
          <form onSubmit={savePassword} noValidate>
            <PasswordInput id="current_password" label="Current password" value={pw.current_password} onChange={set("current_password")} autoComplete="current-password" />
            <PasswordInput id="new_password" label="New password" value={pw.new_password} onChange={set("new_password")} autoComplete="new-password"><PasswordStrength password={pw.new_password} /></PasswordInput>
            <PasswordInput id="confirm" label="Confirm new password" value={pw.confirm} onChange={set("confirm")} autoComplete="new-password" />
            {pwError && <p className="field-error">{pwError}</p>}
            <button className="btn btn-primary" disabled={pwBusy}>{pwBusy ? <><Spinner /> Updating…</> : "Update password"}</button>
          </form>
          <small className="muted">Signed up with Google and never set a password? Leave "Current password" empty to create one.</small>
        </section>
        {user.role !== "admin" && <DeleteAccountPanel />}
      </div>
    </>
  );
}
