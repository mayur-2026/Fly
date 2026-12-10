import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth";

const links = [
  { to: "/admin", label: "Overview", end: true },
  { to: "/admin/flights", label: "Flights", end: false },
  { to: "/admin/buses", label: "Buses", end: false },
  { to: "/admin/bookings", label: "Bookings", end: false },
  { to: "/admin/activity", label: "Activity", end: false },
  { to: "/admin/cities", label: "Cities", end: false },
];

export function AdminLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">Fly</span>
          <span className="brand-sub">Admin</span>
        </div>
        <nav className="side-nav">
          {links.map((link) => (
            <NavLink key={link.to} to={link.to} end={link.end} className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}>
              {link.label}
            </NavLink>
          ))}
        </nav>
        <div className="aside-foot">
          <span>{user?.full_name}</span>
          <button
            className="button button-ghost button-small"
            type="button"
            onClick={() => {
              logout();
              navigate("/login");
            }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
