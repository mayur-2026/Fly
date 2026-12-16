import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import type { NoticeList } from "../types";

export function CustomerShell({ title, children }: { title: string; children: ReactNode }) {
  const { user, logout } = useAuth();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    if (!user) return;
    api<NoticeList>("/api/notices")
      .then((data) => setUnread(data.unread))
      .catch(() => setUnread(0));
  }, [title, user]);

  const badgeCount = user ? unread : 0;

  return (
    <div className="catalog">
      <header className="appbar">
        <NavLink className="logo" to="/app">
          Fly
        </NavLink>
        <nav className="appnav">
          <NavLink to="/app" end>
            Search
          </NavLink>
          <NavLink to="/app/tickets">Tickets</NavLink>
          {user && <NavLink to="/app/notices">{badgeCount > 0 ? `Notices ${badgeCount}` : "Notices"}</NavLink>}
        </nav>
        {user ? (
          <button className="button button-ghost button-small" type="button" onClick={logout}>
            Sign out
          </button>
        ) : (
          <Link className="button button-ghost button-small" to="/login">
            Sign in
          </Link>
        )}
      </header>
      <div className="page-intro">
        <h1>{title}</h1>
      </div>
      {children}
    </div>
  );
}
