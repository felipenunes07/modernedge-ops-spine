import { ReactNode, useEffect, useId, useRef, useState } from "react";
import { MetricProof, Ref } from "./api";
import { registerAssistantDrawer } from "./assistantHost";

export type OpenRefs = (title: string, refs: Ref[], proof?: MetricProof) => void;

const PATHS: Record<string, string> = {
  search: "M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0z",
  overview: "M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z",
  building: "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v4h2a2 2 0 0 1 2 2v10M4 21h16M8 7h4M8 11h4M8 15h4",
  payroll: "M16 3H8a2 2 0 0 0-2 2v16l3-2 3 2 3-2 3 2V5a2 2 0 0 0-2-2zM9 8h6M9 12h6",
  billing: "M3 7h18M3 7v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V7M3 7l2-4h14l2 4M8 12h3M8 16h6",
  review: "M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9",
  chat: "M21 12a8 8 0 0 1-11.9 7L3 21l2-6A8 8 0 1 1 21 12z",
  quality: "M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7l8-4zM9 12l2 2 4-4",
  alert: "M12 9v4m0 4h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  check: "M5 12l5 5L20 7",
  info: "M12 16v-4m0-4h.01M12 22a10 10 0 1 1 0-20 10 10 0 0 1 0 20z",
  clock: "M12 7v5l3 2m7-2a10 10 0 1 1-20 0 10 10 0 0 1 20 0z",
  arrow: "M5 12h14m-6-6l6 6-6 6",
  x: "M6 6l12 12M18 6L6 18",
  doc: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5zm0 0v5h5",
  sun: "M12 4V2m0 20v-2m8-8h2M2 12h2m13.7-5.7l1.4-1.4M4.9 19.1l1.4-1.4m0-11.4L4.9 4.9m14.2 14.2l-1.4-1.4M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10z",
  moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z",
  spark: "M12 3l1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4L12 3z",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1m-2 6a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
};

export function Icon({ name, size = 16 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.9}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name] ?? PATHS.info} />
    </svg>
  );
}

export const money = (v: string | number | null | undefined) =>
  v === "" ? "Pending allocation" : Number(v ?? 0).toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
export const money0 = (v: string | number | null | undefined) =>
  v === "" ? "Pending allocation" : Number(v ?? 0).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
export const moneyShort = (v: string | number) => {
  const n = Number(v);
  return Math.abs(n) >= 1000 ? `$${(n / 1000).toFixed(n >= 100000 ? 0 : 1)}k` : money0(n);
};
export const pct = (v: string | number | null | undefined, digits = 1) => v === "" ? "Pending allocation" : `${(Number(v ?? 0) * 100).toFixed(digits)}%`;
export const hhmm = (v: string | null | undefined) => (v ? v.slice(11, 16) : "");
export const shortDate = (d: string | null | undefined) => {
  if (!d) return "";
  const dt = new Date(`${d.slice(0, 10)}T12:00:00`);
  return dt.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
};

export const PAID = new Set(["SKP", "CLN", "BRV", "JRY"]);
export const CODE_LABEL: Record<string, string> = {
  SKP: "Sick, paid", SKU: "Sick, unpaid", LTN: "Late notice", CLN: "Clinic day", BRV: "Bereavement",
  JRY: "Jury duty", FEM: "Family emergency", PER: "Personal",
};

export function Code({ code, big }: { code: string | null | undefined; big?: boolean }) {
  if (!code) return <span className="faint">-</span>;
  const cls = PAID.has(code) ? "paid" : code === "LTN" ? "late" : "";
  return <span className={`code ${cls} ${big ? "big" : ""}`} title={`${CODE_LABEL[code] ?? code}${PAID.has(code) ? " (paid)" : " (unpaid)"}`}>{code}</span>;
}

export type Tone = "good" | "warn" | "crit" | "info" | "neutral";
export function Badge({ tone, icon, children }: { tone: Tone; icon?: string; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{icon && <Icon name={icon} size={12} />}{children}</span>;
}

const AVATAR = ["#2a78d6", "#1baf7a", "#6250d6", "#e87ba4", "#008300", "#eb6834", "#256abf", "#c98500"];
export function Avatar({ name }: { name: string | null | undefined }) {
  const n = name ?? "?";
  const initials = n.split(/\s+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  let h = 0;
  for (const ch of n) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return <span className="avatar" style={{ background: AVATAR[h % AVATAR.length] }} aria-hidden="true">{initials}</span>;
}

export function Person({ name, sub }: { name: string | null | undefined; sub?: ReactNode }) {
  return (
    <span className="person">
      <Avatar name={name} />
      <span style={{ minWidth: 0 }}>
        <span className="pname" translate={name ? "no" : undefined}>{name ?? "Unidentified"}</span>
        {sub && <span className="psub" style={{ display: "block" }}>{sub}</span>}
      </span>
    </span>
  );
}

export function Tile({ label, icon, value, sub, tone, onClick, children }: {
  label: string; icon?: string; value: ReactNode; sub?: ReactNode; tone?: "crit" | "warn"; onClick?: () => void; children?: ReactNode;
}) {
  return (
    <button className={`tile ${tone ? `t-${tone}` : ""}`} onClick={onClick} title="Open the records behind this figure">
      <span className="tile-label">{icon && <Icon name={icon} size={14} />}{label}</span>
      <span className="tile-value">{value}</span>
      {sub && <span className="tile-sub">{sub}</span>}
      {children}
    </button>
  );
}

export function Meter({ value, max, tone }: { value: number; max: number; tone?: "warn" | "crit" }) {
  const w = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return <div className={`meter ${tone ?? ""}`} role="img" aria-label={`${value} of ${max}`}><span style={{ width: `${w}%` }} /></div>;
}

export function Card({ title, sub, actions, children, flush, className }: {
  title?: ReactNode; sub?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; className?: string;
}) {
  return (
    <section className={`card ${flush ? "flush" : ""} ${className ?? ""}`}>
      {(title || actions) && (
        <div className="card-head">
          <div>{title && <h2>{title}</h2>}{sub && <div className="sub">{sub}</div>}</div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageHead({ eyebrow, title, children, actions }: { eyebrow?: string; title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {children && <p>{children}</p>}
      </div>
      {actions}
    </div>
  );
}

/** Hover or focus a mark to read its exact value. */
export function useTip<T>() {
  const [tip, setTip] = useState<T | null>(null);
  const bind = (value: T) => ({
    onMouseEnter: () => setTip(value), onMouseLeave: () => setTip(null),
    onFocus: () => setTip(value), onBlur: () => setTip(null),
  });
  return { tip, bind };
}

export function Drawer({ onClose, wide, head, children }: { onClose: () => void; wide?: boolean; head: ReactNode; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const label = useId();
  useEffect(() => {
    const node = dialog.current!;
    const previous = document.activeElement;
    node.showModal();
    const unregister = registerAssistantDrawer(node);
    return () => {
      unregister();
      node.close();
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);
  return (
      <dialog ref={dialog} className={`drawer ${wide ? "wide" : ""}`} aria-labelledby={label}
        onCancel={e => { e.preventDefault(); onClose(); }}
        onKeyDown={e => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onClose();
          }
        }}
        onClick={e => { if (e.target === e.currentTarget && e.clientX < e.currentTarget.getBoundingClientRect().left) onClose(); }}>
        <div className="drawer-head">
          <div id={label} style={{ minWidth: 0 }}>{head}</div>
          <button className="btn ghost sm" onClick={onClose} aria-label="Close"><Icon name="x" size={14} /></button>
        </div>
        <div className="drawer-body">{children}</div>
      </dialog>
  );
}

export function SourcesLink({ title, refs, onOpen, label = "sources" }: { title: string; refs: Ref[]; onOpen: OpenRefs; label?: string }) {
  if (!refs.length) return null;
  return <button className="link small" onClick={(e) => { e.stopPropagation(); onOpen(title, refs); }}><Icon name="link" size={12} />{label}</button>;
}
