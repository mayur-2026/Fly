export type Role = "admin" | "customer";

export type User = {
  id: number;
  email: string;
  full_name: string;
  role: Role;
};

export type City = {
  id: number;
  name: string;
  code: string;
  timezone: string;
};

export type StopPoint = {
  name: string;
  time_local: string | null;
};

export type ScheduleStatus = "draft" | "published" | "cancelled";
export type ScheduleType = "flight" | "bus";
export type BusType = "seater" | "sleeper" | "seater_sleeper";

export type ScheduleListItem = {
  id: number;
  schedule_type: ScheduleType;
  status: ScheduleStatus;
  origin_city: City;
  destination_city: City;
  departure_local: string;
  arrival_local: string;
  origin_timezone: string;
  destination_timezone: string;
  flight_number: string | null;
  airline_name: string | null;
  operator_name: string | null;
  bus_type: BusType | null;
  boarding_points: StopPoint[];
  drop_points: StopPoint[];
  prices: Record<string, string>;
  capacity: Record<string, number>;
  seats_available?: number;
};

export type Seat = {
  id: number;
  seat_number: string;
  row_number: number;
  column_label: string;
  column_index: number;
  seat_class: string;
};

export type ScheduleDetail = ScheduleListItem & {
  layout: {
    rows: number;
    columns: string[];
    sections: { seat_class: string; from_row: number; to_row: number }[];
  };
  seats: Seat[];
};

export type Ticket = {
  booking_code: string;
  status: "confirmed" | "cancelled" | "refunded";
  total: string;
  seats: { seat_id: number | null; seat_number: string; seat_class: string; price: string }[];
  boarding_point: string | null;
  drop_point: string | null;
  guest_name?: string | null;
  guest_email?: string | null;
  trip: Hold["trip"];
  qr_token: string;
  refund_status: "none" | "requested" | "pending" | "succeeded" | "failed";
  refund_amount: string;
  refund_provider_ref: string | null;
};

export type CancellationQuote = {
  allowed: boolean;
  refund_percent: number;
  refund_amount: string;
  total: string;
  message: string;
};

export type NoticeList = {
  unread: number;
  items: { id: number; title: string; body: string; created_at: string; read: boolean }[];
};

export type RefundPolicy = {
  full_hours: number;
  partial_hours: number;
  partial_percent: number;
};

export type AdminBooking = {
  booking_code: string;
  booking_status: string;
  customer_name: string;
  customer_email: string;
  schedule_type: "flight" | "bus";
  origin_code: string;
  destination_code: string;
  departure_local: string;
  seats: string;
  total: string;
  payment_status: string;
  refund_status: string;
};

export type AuditEvent = {
  id: number;
  action: string;
  actor_name: string;
  booking_code: string | null;
  summary: string;
  created_at: string;
};

export type PaymentResult = {
  status: "succeeded" | "failed";
  booking_code: string;
  ticket: Ticket | null;
};

export type Checkout = {
  provider_ref: string;
  amount: string;
  currency: string;
  booking_code: string;
  expires_at: string;
  checkout_url: string | null;
};

export type PaymentStatus = {
  provider_ref: string;
  status: "pending" | "succeeded" | "failed" | "expired" | "cancelled";
  booking_code: string;
  booking_status: string;
};

export type Hold = {
  id: number;
  booking_code: string;
  status: "hold" | "pending_payment" | "cancelled" | "expired";
  expires_at: string;
  boarding_point: string | null;
  drop_point: string | null;
  guest_token?: string | null;
  total: string;
  seats: { seat_id: number | null; seat_number: string; seat_class: string; price: string }[];
  trip: {
    id: number;
    schedule_type: ScheduleType;
    origin_city: City;
    destination_city: City;
    departure_local: string;
    arrival_local: string;
    flight_number: string | null;
    airline_name: string | null;
    operator_name: string | null;
    bus_type: BusType | null;
  };
};

export type SeatState = Seat & {
  state: "available" | "held" | "yours" | "booked";
  price: string;
};

export type SeatMap = {
  schedule_id: number;
  seats: SeatState[];
  your_hold: Hold | null;
};

export type Summary = {
  cities: number;
  flights: number;
  buses: number;
  by_status: Record<ScheduleStatus, number>;
};

export type SectionInput = {
  seat_class: string;
  from_row: string;
  to_row: string;
};

export type StopInput = {
  name: string;
  time_local: string;
};

export type ScheduleFormState = {
  origin_city_id: string;
  destination_city_id: string;
  departure_local: string;
  arrival_local: string;
  flight_number: string;
  airline_name: string;
  operator_name: string;
  bus_type: BusType;
  boarding_points: StopInput[];
  drop_points: StopInput[];
  prices: Record<string, string>;
  rows: string;
  columns: string;
  sections: SectionInput[];
};
