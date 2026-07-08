# GridSim Research Notes

This folder is the GridSim research workspace. It holds editable templates,
bot folders, sweep configs, sweep result databases, and generated run evidence.

## Sweep Evidence

- Sweep configs live in `workspace/research/gridsim/sweeps/`.
- Generated sweeprun folders live in `workspace/research/gridsim/sweepruns/`.
- Sweep status and compact result summaries live in
  `workspace/research/gridsim/sweeps.db`.
- To understand why a sweep exists, what parameters it varied, and what the
  current result summary says, read
  `workspace/research/gridsim/sweeps/AGENTS.md`.

## Analysis Loop

Sweep result storage should support both human visual exploration and
LLM-driven research loops. The intended loop is:

```text
query results -> identify patterns/hotspots -> propose remix sweep ->
run sweep -> query again
```

Do not design result storage only for fixed reports. Preserve rich JSON
artifacts, but make fields discoverable and queryable enough that an LLM can
inspect parameters, metrics, tags, regimes, custom signalers, custom
executors, and arbitrary parameter combinations to suggest the next useful
sweep.

## Quick Commands

```bash
./gridsim.sh sweep list
./gridsim.sh sweep summary 1 --limit 12
./gridsim.sh sweep summary 1 --executor 1 --limit 12
```

Use `--executor 1` when comparing the primary executor without any mirror or
opposite-side executor.
