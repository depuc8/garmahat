/** Reconnecting wrapper around a one-shot subscription. Calls onReconnect after each re-open so callers can refetch. */
export interface Connection { close(): void }
export type OpenFn<T> = (onNext: (v: T) => void, onError: (e: unknown) => void) => Connection;

export interface ResilientOptions {
  onReconnect?: () => void;
  /** Backoff in ms, last value repeats. */
  delaysMs?: number[];
  setTimeoutImpl?: (fn: () => void, ms: number) => unknown;
  clearTimeoutImpl?: (h: unknown) => void;
}

export function resilientSubscribe<T>(open: OpenFn<T>, onNext: (v: T) => void, opts: ResilientOptions = {}): () => void {
  const delays = opts.delaysMs ?? [1000, 2000, 5000, 15000];
  const set = opts.setTimeoutImpl ?? ((fn, ms) => setTimeout(fn, ms));
  const clear = opts.clearTimeoutImpl ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>));
  let stopped = false;
  let attempt = 0;
  let conn: Connection | undefined;
  let timer: unknown;

  const connect = (reconnect: boolean) => {
    if (stopped) return;
    conn = open(
      (v) => { attempt = 0; onNext(v); },
      () => {
        if (stopped) return;
        conn?.close();
        const d = delays[Math.min(attempt, delays.length - 1)] ?? 1000;
        attempt += 1;
        timer = set(() => connect(true), d);
      },
    );
    if (reconnect) opts.onReconnect?.();
  };
  connect(false);
  return () => { stopped = true; clear(timer); conn?.close(); };
}
