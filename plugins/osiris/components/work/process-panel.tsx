// The read-only "Processes" table: your own dev servers, test hosts and containers with a stop / check / keep verdict. There is NO control that acts on a
// process, not even behind a confirm; the only action is copying a command string.
import { useReadFeed, type FeedCaller } from "../../hooks/useReadFeed.ts";
import { procLines } from "../../work/factory-loop-text.ts";
import type { ProcessSnapshot } from "../../work/loop-contract.ts";

export type ProcessPanelProps = { now: number; call?: FeedCaller };

export function ProcessPanel({ call }: ProcessPanelProps) {
  const { value, error } = useReadFeed<ProcessSnapshot>(call, "processSnapshot", {}, true, 10_000);
  if (!value) return <div className="oi-wp"><p className={error ? "oi-alert oi-wp-note" : "oi-note oi-wp-note"} role={error ? "alert" : undefined}>{error ?? "Reading processes..."}</p></div>;
  if (value.state !== "ok") return <div className="oi-wp"><p className="oi-note oi-wp-note">{procLines(value)[0]}</p></div>;
  return <div className="oi-wp oi-pp"><ul className="oi-pp-rows">{value.rows.map((r, i) => <li key={r.pid} data-verdict={r.verdict}>
    <span>{procLines(value)[i]}</span> <button type="button" className="oi-pp-copy" title="Copy the command; nothing runs it" onClick={() => { try { void navigator.clipboard.writeText(r.stopCommand); } catch { /* clipboard unavailable */ } }}>COPY</button></li>)}</ul>
    <p className="oi-note oi-pp-foot">{procLines(value)[value.rows.length]}</p></div>;
}

export const processPanelStyles = `
.oi-pp{padding:8px}
.oi-pp-rows{list-style:none;margin:0 0 8px;padding:0;font-family:var(--oi-mono,monospace);font-size:12px;white-space:pre}
.oi-pp-rows li{padding:2px 0}
`;
