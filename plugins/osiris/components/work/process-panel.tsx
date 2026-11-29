// STUB (lane L0). Owned by lane L4b (process-panel): the read-only "Processes" table (PID, name, kind, CPU, memory, age, ports, lane, verdict, a COPY button
// holding `kill <pid>`). There is no control that acts on a process, not even behind a confirm. The props are frozen.
export type ProcessPanelProps = { now: number };

/** Until L4b lands the panel says it is not connected. */
export function ProcessPanel(_p: ProcessPanelProps) {
  return <div className="oi-wp"><p className="oi-note oi-wp-note">Processes: not connected yet.</p></div>;
}

export const processPanelStyles = ``;
