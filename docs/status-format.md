# `bff status` format v1

`bff status [--repo P]... [--all] [--json]` is one cross-repo status that works **without Beadboard (BB)**. It asks Osiris's terminal app for each repo's Factory loop and ranks what to do next.
Status: frozen by lane L0 (amendment A1). `bff/status.py` fills `collect`, `render` and `repo_list`.

## What it runs

Per repo, through `bff.trusted_bin` with Node, the same way `bff osiris factory` launches the TUI:

```
node <installed plugin>/bin/osiris-tui.mjs loop --once --json --repo <path>
```

The command prints ONE line: a `LoopSnapshot` (`work/loop-contract.ts`: `{v:1, repo, at, stages[10], gates, pairs, coverage}`) and exits 0. A repo that cannot be read exits 1 with the reason on stderr.
`tests/fixtures/status/demo-loop.json` is that output for the demo repo (byte-identical to Osiris `work/__tests__/fixtures/status/demo-loop.json`); tests use it through a fake runner.

## The report

```json
{"v":1,"at":1795953600000,
 "repos":[{"repo":"/abs/path","source":"loop",
           "worst":{"stage":"testing","state":"fail","next":"Run `bff gates ci`"},
           "stages":[{"id":"inputs","state":"fail"}],
           "gates":{"pass":0,"fail":0,"running":0,"not_wired":0}}],
 "next":[{"repo":"/abs/path","stage":"testing","state":"fail","next":"Run `bff gates ci`"}]}
```

- `stages` has the 10 stage ids and their states, in `STAGES` order.
- `gates` counts the repo's gate states (`not_wired` counts gates whose state is `not-wired`) and carries `state` (`ok`, `missing` or `invalid`). When `state` is not `ok` the four counts are `null` and a `hint` names the command to run: a repo with no gates manifest is "not scanned", never a row of zeros.
- `next` ranks every stage that has a `next` phrase: state `fail > running > warn > unknown`, then stage order (`inputs, todo, orchestration, harness, sandbox, model, testing, review, ship, hygiene`), then repo order. States `ok` and `not-connected` are not listed.
- `worst` is the first entry of that ranking for the repo, or `null` when nothing needs attention.

## Fallback

With no Node, no installed plugin, or a failing TUI, a repo gets a gates-only entry: `"source": "gates-only"`, `stages: []`, `worst: null`, and `gates` counted from `bff.gates_log.reduce` over the repo's `G/manifest.json`, `runs.jsonl` and `ci.json`
(see `docs/gates-format.md`), plus a `note` saying why. The command still exits 0.

With the Factory off (the default; `bff config set factory.enabled on` turns it on) no Node loop runs at all: every repo gets the same gates-only entry with `"factory": "disabled"` and a note saying so, which is different from a loop that failed.

## Where the repo list comes from (`--all`)

Osiris keeps two lists. Neither is readable by a command line tool, so `--all` uses the third source:

| Osiris source | Where it lives | Readable by bff? |
|---|---|---|
| BB projects (`bb.sdk.projects.list()`) | inside BB | no (plugin API only) |
| Pinned repos (`repos.pinned.v1`, `work/repo-allow.ts`) | BB plugin key-value storage | no |
| Discovered repos (`discoverRepos` in `git-feed.ts`) | the filesystem | **yes** |

`repo_list()` repeats the discovery rule: every directory with a `.git` that sits one or two levels under `~/Repos` (`~/Repos/<a>` and `~/Repos/<a>/<b>`; hidden folders and `node_modules` are skipped),
sorted, at most 60. Project spines (`~/.local/share/osiris/projects/*.spine.json`, `readProjects` in `projects-feed.ts`) describe projects, not repo paths, so they are not used.
With no `--repo` and no `--all`, `bff status` covers the repo it runs in.
