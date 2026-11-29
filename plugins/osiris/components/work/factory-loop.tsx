// STUB (lane L0). Owned by lane L3a (loop-panel): the "Factory loop" panel (Dex-shape tiles, gates table, CI block, Agent Glass card, "Next" line).
// It does NOT use withSnap: gates and CI exist without a Beads tracker. Colours come only from ui-tokens. The props are frozen.
export type FactoryLoopProps = { /** the selected git repo (or the tracker repo), null when none */ repo: string | null; now: number };

/** Until L3a lands the panel says it is not connected (never a zero). */
export function FactoryLoop({ repo }: FactoryLoopProps) {
  return <div className="oi-wp"><p className="oi-note oi-wp-note">{repo ? "Factory loop: not connected yet." : "Choose a repository to see its Factory loop."}</p></div>;
}

export const factoryLoopStyles = ``;
