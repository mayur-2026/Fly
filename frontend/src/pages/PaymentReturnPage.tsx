import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import type { PaymentStatus } from "../types";
import { CustomerShell } from "./CustomerShell";

export function PaymentReturnPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const ref = params.get("ref") ?? "";
  const [status, setStatus] = useState<PaymentStatus | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!ref) {
      setError("This payment link is missing its reference.");
      return;
    }
    let stop = false;
    let finished = false;
    async function poll() {
      if (stop || finished) return;
      try {
        const next = await api<PaymentStatus>(`/api/payments/${encodeURIComponent(ref)}`);
        if (stop || finished) return;
        setStatus(next);
        if (next.status !== "pending") finished = true;
        if (next.status === "succeeded") navigate(`/app/tickets/${next.booking_code}`, { replace: true });
      } catch (err: unknown) {
        finished = true;
        if (!stop) setError(err instanceof Error ? err.message : "Could not check this payment");
      }
    }
    poll();
    const timer = window.setInterval(poll, 2000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [navigate, ref]);

  const waiting = status === null || status.status === "pending";
  const message =
    status?.status === "expired"
      ? "The hold ended before Stripe confirmed the payment. If the card was charged, the charge is refunded."
      : status?.status === "failed" || status?.status === "cancelled"
        ? "This payment was not completed. The seats stay on hold until the timer ends."
        : "Checking this payment with Stripe.";

  return (
    <CustomerShell title="Payment">
      {error && <p className="banner banner-error">{error}</p>}
      {!error && waiting && <p className="muted">{message}</p>}
      {!error && status && status.status !== "pending" && status.status !== "succeeded" && (
        <section className="panel hold-panel">
          <p>{message}</p>
          {status.booking_code && <p className="muted">{status.booking_code}</p>}
        </section>
      )}
    </CustomerShell>
  );
}