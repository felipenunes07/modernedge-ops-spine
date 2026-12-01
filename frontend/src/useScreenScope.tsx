import { createContext, useContext, useId, useLayoutEffect, useMemo, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import type { Absence, Ref } from "./api";

type Field = string | number | boolean | string[];
export type ScreenFields = Record<string, Field>;
type Selection = Record<string, Field | null | undefined>;
type Entries = Record<string, { section: string; fields: ScreenFields }>;
const Publisher = createContext<Dispatch<SetStateAction<Entries>> | null>(null);
const Snapshot = createContext<Record<string, ScreenFields>>({});

export function ScreenScopeProvider({ children }: { children: ReactNode }) {
  const [entries, setEntries] = useState<Entries>({});
  const scopes = useMemo(() => {
    const active: Record<string, ScreenFields> = {};
    for (const { section, fields } of Object.values(entries)) {
      let name = section;
      for (let index = 2; name in active; index++) name = section + "_" + index;
      active[name] = fields;
    }
    return active;
  }, [entries]);
  return <Publisher.Provider value={setEntries}><Snapshot.Provider value={scopes}>{children}</Snapshot.Provider></Publisher.Provider>;
}

export const useScreenScopes = () => useContext(Snapshot);

export function useScreenScope(section: string, selection: Selection) {
  const publish = useContext(Publisher);
  const owner = useId();
  // The values may be derived during render. Equal selections should cause no provider update.
  const serialized = JSON.stringify(Object.fromEntries(Object.entries(selection).filter(([, value]) =>
    value != null && value !== "" && (typeof value !== "number" || Number.isFinite(value)))));
  useLayoutEffect(() => {
    if (!publish) return;
    publish(previous => ({ ...previous, [owner]: { section, fields: JSON.parse(serialized) } }));
  }, [owner, publish, section, serialized]);
  useLayoutEffect(() => () => {
    publish?.(previous => {
      const next = { ...previous };
      delete next[owner];
      return next;
    });
  }, [owner, publish]);
}

// Loadable render callbacks can publish the exact filtered rows once they are on screen.
export function ScreenScope({ section, fields }: { section: string; fields: Selection }) {
  useScreenScope(section, fields);
  return null;
}

export function caseSelection(a?: Absence) {
  return a ? { case_id: a.id, employee_id: a.employee_id, building: a.building, date: a.date,
    shift: a.shift, code: a.code, decision: a.decision, receipt_status: a.final_status,
    source: a.source, record_ref: a.source_ref } : {};
}

export function searchResults<T>(query: string, rows: T[], field: string, identify: (row: T) => string | undefined | null): Selection {
  if (!query.trim()) return { search_active: false, visible_count: rows.length };
  const ids = rows.slice(0, 12).map(identify).filter((id): id is string => !!id);
  return { search_active: true, visible_count: rows.length, [field]: ids, ids_limited: ids.length < rows.length };
}

export function evidenceRef(record: Ref | undefined) {
  // Exception reference keys end with a narrative. Expose the source and record identifier only.
  return record?.source === "exception" ? record.ref.split("|", 2).join("|") : record?.ref;
}
