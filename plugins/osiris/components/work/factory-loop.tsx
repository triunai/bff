// The "Factory loop" panel: the ten tiles, the gates line and the next steps, read from the `factoryLoop` RPC (read only, 15 s poll).
// It does NOT use withSnap: gates and CI exist without a Beads tracker. A missing feed reads "not connected", never zero.
import { useReadFeed, type FeedCaller } from "../../hooks/useReadFeed.ts";
import { loopLines, stageLine } from "../../work/factory-loop-text.ts";
import type { LoopSnapshot } from "../../work/loop-contract.ts";

export type FactoryLoopProps = { /** the selected git repo (or the tracker repo), null when none */ repo: string | null; now: number; call?: FeedCaller };

export function FactoryLoop({ repo, call }: FactoryLoopProps) {
  const { value, error } = useReadFeed<LoopSnapshot>(call, "factoryLoop", { repo: repo ?? "" }, !!repo);
  if (!repo) return <div className="oi-wp"><p className="oi-note oi-wp-note">Choose a repository to see its Factory loop.</p></div>;
  if (!value) return <div className="oi-wp"><p className={error ? "oi-alert oi-wp-note" : "oi-note oi-wp-note"} role={error ? "alert" : undefined}>{error ?? "Reading the Factory loop..."}</p></div>;
  const rest = loopLines(value).slice(value.stages.length);
  return <div className="oi-wp oi-fl">
    <ol className="oi-fl-tiles">{value.stages.map(s => <li key={s.id} data-stage={s.id} data-state={s.state}>{stageLine(s)}</li>)}</ol>
    {rest.map((t, i) => <p key={i} className="oi-note oi-fl-line">{t}</p>)}
    {error && <p className="oi-alert oi-wp-note" role="alert">{error}</p>}
  </div>;
}

export const factoryLoopStyles = `
.oi-fl{padding:8px}
.oi-fl-tiles{list-style:none;margin:0 0 8px;padding:0;font-family:var(--oi-mono,monospace);font-size:12px}
.oi-fl-tiles li{padding:2px 0}
.oi-fl-line{margin:2px 0}
`;
