import "../styles/phase5.css";

export const initialsOf = (name = "") => name.split(" ").filter(Boolean).map((w) => w[0]).slice(0, 2).join("").toUpperCase() || "?";

/** The inside of an avatar: the person's photo if they uploaded one, otherwise their initials. */
export function AvatarFace({ user }) {
  return user?.avatar_url
    ? <img src={user.avatar_url} alt="" loading="lazy" referrerPolicy="no-referrer" />
    : initialsOf(user?.name);
}

/** Round profile picture. `size`: "" (38px), "sm" or "lg". */
export default function Avatar({ user, size = "", tag: Tag = "span", className = "" }) {
  return <Tag className={`avatar ${size} ${user?.avatar_url ? "has-img" : ""} ${className}`.replace(/\s+/g, " ").trim()} aria-hidden="true"><AvatarFace user={user} /></Tag>;
}
