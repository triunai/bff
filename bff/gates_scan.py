"""STUB (lane L0). Owned by lane L1a (gates-scan): `scan(repo)` lists the gates a repo declares, as the manifest v1 of docs/gates-format.md.

Standard library only (no PyYAML): an indentation-scoped reader of the few lefthook / workflow keys the spec names. It never stores a lefthook `run:` text
(it only checks it for the `bff gates mark` marker), never crashes on YAML it does not understand (it adds a warning), and never runs anything.
The signature is frozen. Until L1a lands this answers a valid, empty manifest.
"""

import time


def scan(repo):
    """repo: pathlib.Path of a git work tree. Returns the manifest v1 dict (not written to disk; the CLI writes it)."""
    return {"v": 1, "scanned_at": int(time.time() * 1000), "sources": [], "gates": [], "warnings": ["gates scan is not connected yet"]}
