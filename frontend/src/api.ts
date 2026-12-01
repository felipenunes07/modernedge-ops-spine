export type Ref = { source: string; ref: string };

export type FigureKey = Exclude<keyof KpiFigures, "building"> | "ar_aging";
export type FinancialProof = (
  | { kind: "coverage"; amount: string | number }
  | { kind: "margin"; revenue: string | number; labor: string | number; pooled?: boolean }) & { metric?: FigureKey; building?: string; scope?: string; selected?: string | number };

export type OperationalProof = { kind: "operations"; metric: "callout_rate" | "fill_rate"; building?: string; figure?: "callout_shifts" | "scheduled_shifts" | "callout_rate"; initial?: "scheduled" | "unfilled" };
export type FigureProof = { kind: "figure"; metric: FigureKey; value: string | number; figures?: KpiFigures; building?: string; scope?: string; tie?: Tie };
export type SourceProof = FinancialProof | FigureProof;
export type MetricProof = SourceProof | OperationalProof;
export type MetricDefinition = { definition: string; formula: string; basis: string; sources: string[]; decision: string; decision_heading: string; decision_url: string; official?: boolean };

export type KpiFigures = {
  building: string;
  contracted_headcount: number;
  active_headcount: number;
  headcount_variance: number;
  scheduled_shifts: number;
  callout_shifts: number;
  callout_rate: string;
  fill_rate: string;
  overtime_hours: string;
  overtime_dollars: string;
  revenue: string;
  labor_cost: string;
  gross_margin: string;
  gross_margin_pct: string;
  unbilled_coverage_count: number;
  unbilled_coverage_dollars: string;
};

export type KpiRow = {
  building: string;
  client: string;
  pricing: string;
  figures: KpiFigures & { filled_postings: number; postings: number };
  refs: Partial<Record<keyof KpiFigures | "filled_postings", Ref[]>>;
};

export function kpiProof(row: KpiRow, key: keyof KpiRow["refs"]): MetricProof | undefined {
  if (key === "callout_rate" || key === "callout_shifts" || key === "scheduled_shifts") {
    return { kind: "operations", metric: "callout_rate", figure: key, building: row.building, initial: key === "scheduled_shifts" ? "scheduled" : undefined };
  }
  if (key === "fill_rate") return { kind: "operations", metric: "fill_rate", building: row.building };
  if (key === "gross_margin" || key === "gross_margin_pct") {
    return { kind: "margin", metric: key, building: row.building, revenue: row.figures.revenue, labor: row.figures.labor_cost };
  }
  if (key === "unbilled_coverage_dollars" || key === "unbilled_coverage_count") {
    return { kind: "coverage", metric: key, selected: row.figures[key], building: row.building, amount: row.figures.unbilled_coverage_dollars };
  }
  if (key !== "building" && key !== "filled_postings") return { kind: "figure", metric: key, value: row.figures[key], building: row.building, figures: row.figures };
}

export type Tie = {
  check: string;
  scope: string;
  left_label: string;
  left: string;
  right_label: string;
  right: string;
  diff: string;
  exact: boolean;
  ok: boolean;
  refs: Ref[];
  wage_variance?: {
    summary: string;
    transfers: { origin: string; destination: string; effective: string; origin_difference: string; destination_difference: string; refs: Ref[] }[];
    ledger_refs: Ref[];
  };
};

export type ArBucket = { bucket: string; open_amount: number; refs: Ref[] };
export type Client = { name: string; contractor: string; entity_code: string | null; buildings: string[]; erp_customers: string[] };

export type Coverage = {
  coverage_billable?: boolean | null;
  posting_id: string;
  absent_employee_id: string | null;
  building: string;
  date: string;
  shift: string;
  reason: string;
  status: string;
  position: string | null;
  covering_name: string | null;
  fill_type: string | null;
  overtime_dollars?: number | null;
  base_rate: number | null;
  burden: number | null;
  billable: number | null;
  invoice_ref: string | null;
  invoiced_amount: number | null;
  on_site_in: string | null;
  on_site_out: string | null;
  backup_note: string | null;
  calculation?: { hours: string; multiplier: string | null; markup: string | null; document: string | null; computed: string | null };
};

export type RunInfo = {
  id: number;
  finished_at: string;
  period: string;
  summary: { absences: number; written: number; held: number; exceptions: number; payroll_mode: string; ties_ok: boolean };
  ties: Tie[];
};

export type RosterRow = {
  employee_id: string | null;
  employee_name: string | null;
  role: "assigned" | "covering" | "open post";
  status: string;
  clock_in: string | null;
  clock_out: string | null;
  code: string | null;
  why: string | null;
  posting_id: string | null;
  refs: Ref[];
};

export type ShiftView = { building: string; date: string; shift: string; contracted: number | null; on_post?: number; rows: RosterRow[] };

export type DaySummary = { date: string; shift: string; contracted: number; on_post: number; absent: number; open_posts: number; no_punch: number };

export type Absence = {
  id: number;
  review_token?: string | null;
  posting_id: string | null;
  source: string;
  source_ref: string;
  employee_id: string | null;
  employee_name: string | null;
  payroll_id: number | null;
  date: string | null;
  shift: string | null;
  building: string | null;
  kind: string | null;
  code: string | null;
  rule: string | null;
  decision: string;
  submission_id: string | null;
  final_status: string | null;
  reason: string;
  confidence: number;
  extraction_confidence?: number | null;
  notice_scenarios?: Record<"on_time"|"late",{received_at:string;code:string|null;rule:string;reason:string|null}> | null;
  received_at: string | null;
  received_basis: string;
  message: string;
  summary: string | null;
  notes: string[];
  actions: { action: string; code: string | null; note: string; result: string; at: string }[] | null;
};

export type ExceptionRow = { id: number; source: string; record_ref: string; issue: string; action_taken: string; confidence: number; refs?: Ref[] | null };

export type SourceRecord = { source: string; ref: string; data: Record<string, unknown>; open_amount?: string | null };

export type CitedValue = {text:string; context:string; refs:Ref[]};
export type ChatAnswer = { answerable: boolean; answer: string; citations: Ref[]; rejected_citations: Ref[]; queries: string[]; method?:"record_lookup"; verified_values?:CitedValue[] };
export type ScreenLookup = "unbilled_postings" | "payroll_receipts";
export type ChatScreen = {page:string; period:string|null; scope:Record<string,Record<string,string|number|boolean|string[]>>};

export class ApiError extends Error {
  readonly detail?: string;

  constructor(public status: number, body: string) {
    super(status + " " + body);
    try {
      const detail = JSON.parse(body)?.detail;
      if (typeof detail === "string") this.detail = detail;
    } catch {
      // Proxies may return plain text instead of an API error object.
    }
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { headers: { "content-type": "application/json" }, ...init });
  if (!res.ok) throw new ApiError(res.status, await res.text());
  return res.json() as Promise<T>;
}

export const api = {
  definitions: () => req<{ document: string; metrics: Partial<Record<FigureKey, MetricDefinition>> }>("/api/definitions"),
  run: () => req<RunInfo>("/api/run"),
  kpis: () => req<{ buildings: KpiRow[]; ar_aging: ArBucket[]; clients: Client[] }>("/api/kpis"),
  coverage: () => req<Coverage[]>("/api/coverage"),
  scheduledShifts: () => req<{building:string; period:string; scheduled_shifts:number; documented_shifts:number;
    reconciled:boolean; employees:{employee_id:string; name:string|null; shift:string|null; counted:boolean; dates:string[]; refs:Ref[]}[]}[]>(
    "/api/kpis/scheduled-shifts"),
  buildings: () => req<{ name: string; client: string; pricing: string; day_posts: number; night_posts: number }[]>("/api/buildings"),
  days: (b: string) => req<DaySummary[]>(`/api/buildings/${encodeURIComponent(b)}/days`),
  shift: (b: string, day: string, shift: string) =>
    req<ShiftView>(`/api/buildings/${encodeURIComponent(b)}/shift?day=${day}&shift=${shift}`),
  sources: (refs: Ref[]) => req<SourceRecord[]>("/api/sources/batch", { method: "POST", body: JSON.stringify({ refs }) }),
  review: () => req<{ absences: Absence[]; low_confidence_exceptions: ExceptionRow[] }>("/api/review"),
  decide: (id: number, reviewToken: string, action: "approve" | "reject", code: string | null, note: string) =>
    req<{ result: string; submission_id?: string; final_status?: string; reason?: string }>(`/api/review/${id}`, {
      method: "POST",
      body: JSON.stringify({ action, code, note, review_token: reviewToken }),
    }),
  absences: () => req<Absence[]>("/api/absences"),
  exceptions: () => req<ExceptionRow[]>("/api/exceptions"),
  chat: (question: string, screen?: ChatScreen, lookup?:ScreenLookup) => req<ChatAnswer>("/api/chat", { method: "POST", body: JSON.stringify({question,screen,lookup}) }),
};

export const isBillableCoverage = (r: Coverage) => Boolean(r.invoice_ref || (r.status === "FILLED" && (r.coverage_billable || r.billable != null)));
export const chargesTotal = (rows: Coverage[]) => rows.some(r => r.billable == null) ? null : rows.reduce((sum,r) => sum + Number(r.billable), 0);
export const money = (v: string | number) =>
  Number(v).toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
export const pct = (v: string | number) => `${(Number(v) * 100).toFixed(1)}%`;
export const hhmm = (v: string | null) => (v ? v.slice(11, 16) : "");
