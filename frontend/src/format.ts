const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatWhen(localIso: string): string {
  const [date, time = ""] = localIso.split("T");
  const [year, month, day] = date.split("-");
  const monthName = MONTHS[Number(month) - 1] ?? month;
  return `${Number(day)} ${monthName} ${year}, ${time.slice(0, 5)}`;
}

export function formatMoney(amount: string): string {
  const value = Number(amount);
  if (Number.isNaN(value)) return amount;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: value % 1 === 0 ? 0 : 2,
  }).format(value);
}

export function classLabel(seatClass: string): string {
  if (seatClass === "seater_sleeper") return "Seater and sleeper";
  return seatClass.charAt(0).toUpperCase() + seatClass.slice(1);
}

export function describeCapacity(capacity: Record<string, number>): string {
  const parts = Object.entries(capacity).map(([seatClass, count]) => `${count} ${classLabel(seatClass).toLowerCase()}`);
  return parts.join(" · ");
}

export function describePrices(prices: Record<string, string>): string {
  return Object.entries(prices)
    .map(([seatClass, amount]) => `${classLabel(seatClass)} ${formatMoney(amount)}`)
    .join(" · ");
}

export function routeLabel(originCode: string, destinationCode: string): string {
  return `${originCode} → ${destinationCode}`;
}

export function seatsOpen(count: number): string {
  return count === 1 ? "1 seat open" : `${count} seats open`;
}

export function formatRemaining(expiresAt: string, now: number): string {
  const seconds = Math.max(0, Math.ceil((new Date(expiresAt).getTime() - now) / 1000));
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${rest.toString().padStart(2, "0")}`;
}
