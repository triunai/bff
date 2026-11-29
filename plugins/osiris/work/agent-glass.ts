// STUB (lane L0). Owned by lane L4c (agent-glass): counts the Agent Glass hook commands in ~/.claude/settings.json, <repo>/.claude/settings.json and
// <repo>/.claude/settings.local.json (walk only `hooks.*[].hooks[].command`, 256 KiB each) and checks a fixed list of app paths.
// COUNTS ONLY: it never returns a string from a settings file and never reads `env`. No network probe. The signature is frozen.
import { NO_AGENT_GLASS, type AgentGlassFs, type AgentGlassInfo } from "./loop-contract.ts";

/** Until L4c lands this answers the valid "unknown" value. */
export async function detectAgentGlass(_repo: string, _fs?: AgentGlassFs): Promise<AgentGlassInfo> { return NO_AGENT_GLASS; }
