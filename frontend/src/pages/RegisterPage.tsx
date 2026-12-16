import { useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import type { User } from "../types";

export function RegisterPage() {
  const { user, ready, setSession } = useAuth();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  if (ready && user) return <Navigate to={user.role === "admin" ? "/admin" : "/app"} replace />;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      const result = await api<{ access_token: string; user: User }>("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, full_name: fullName, password }),
      });
      setSession(result.access_token, result.user);
      navigate("/app");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the account");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={onSubmit}>
        <p className="eyebrow">Fly</p>
        <h1>Create a customer account</h1>
        <p className="lede">Customer accounts can view published schedules. Inventory stays with admins.</p>
        {error && <p className="banner banner-error">{error}</p>}
        <label>
          Full name
          <input value={fullName} onChange={(event) => setFullName(event.target.value)} required />
        </label>
        <label>
          Email
          <input type="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
        </label>
        <label>
          Password
          <input
            type="password"
            minLength={8}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        <button className="button button-primary" type="submit" disabled={pending}>
          {pending ? "Creating account…" : "Create account"}
        </button>
        <p className="fine-print">
          <Link to="/login">Already have an account</Link> · <Link to="/app">Continue without signing in</Link>
        </p>
      </form>
    </div>
  );
}
