import { useEffect, useState } from "react";

export type FeedCaller = (name: string, input: unknown) => Promise<unknown>;
export type FeedState<T> = { value: T | null; error: string | null };

/** Polls one read-only RPC every `everyMs` (default 15 s), paused while the tab is hidden. Null until the first answer: the UI then says "reading", never 0.
 *  An older answer never overwrites a newer one. */
export function useReadFeed<T>(call: FeedCaller | undefined, name: string, input: unknown, enabled: boolean, everyMs = 15_000): FeedState<T> {
  const [state, setState] = useState<FeedState<T>>({ value: null, error: null });
  const key = JSON.stringify(input);
  useEffect(() => {
    setState({ value: null, error: null });
    if (!enabled || !call) return;
    let off = false, n = 0, latest = 0;
    const load = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      const id = ++n;
      call(name, JSON.parse(key)).then(r => { if (!off && id > latest) { latest = id; setState({ value: r as T, error: null }); } },
        e => { if (!off && id > latest) { latest = id; setState(p => ({ value: p.value, error: String((e as Error)?.message ?? e) })); } });
    };
    load();
    const t = setInterval(load, everyMs);
    return () => { off = true; clearInterval(t); };
  }, [call, name, key, enabled, everyMs]);
  return state;
}
