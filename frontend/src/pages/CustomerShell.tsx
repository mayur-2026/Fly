import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import type { NoticeList } from "../types";

export function CustomerShell({ title, children }: { title: string; children: ReactNode }) {
  const { logout } = useAuth();
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    api<NoticeList>("/api/notices")
      .then((data) => setUnread(data.unread))
      .catch(() => setUnread(0));
  }, [title]);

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
          <NavLink to="/app/notices">{unread > 0 ? `Notices ${unread}` : "Notices"}</NavLink>
        </nav>
        <button className="button button-ghost button-small" type="button" onClick={logout}>
          Sign out
        </button>
      </header>
      <div className="page-intro">
        <h1>{title}</h1>
      </div>
      {children}
    </div>
  );
}
