import { ReactNode, useCallback, useEffect, useRef, useState } from "react";

/** Load once; a failure is shown as a failure, never as an empty list. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);
  const reload = useCallback(() => {
    const request = ++generation.current;
    setLoading(true);
    setError(null);
    fn().then(result => {
      if (generation.current !== request) return;
      setData(result);
      setLoading(false);
    }, error => {
      if (generation.current !== request) return;
      setError(String(error));
      setLoading(false);
    });
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    reload();
    return () => { generation.current++; };
  }, [reload]);
  return { data, error, loading, reload };
}

export function Loadable<T>({ state, what, children }: { state: { data: T | null; error: string | null; loading: boolean; reload: () => void }; what: string; children: (data: T) => ReactNode }) {
  if (state.error) {
    return (
      <div className="card load-error" role="alert">
        <strong>Could not load {what}.</strong> <span className="muted">{state.error}</span>
        <div className="small muted">The API answers at /api. If it is not running, start it (docker compose up) and retry.</div>
        <button className="ghost" onClick={state.reload}>Retry</button>
      </div>
    );
  }
  if (state.loading || state.data === null) return <p className="muted">Loading {what}…</p>;
  return <>{children(state.data)}</>;
}
