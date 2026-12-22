---
status: active
touches: [engine/**/*.py, viewer/gl.js]
title: Mesh stride is 8 floats; change engine + viewer in one commit
---
Why: <1-2 lines: the incident/constraint; cite the BATON GRAVEYARD entry date>.
Rule: <the invariant an agent must respect when editing touched files>.
Graduation: copy a `.blackbox/BATON.md` GRAVEYARD entry to `docs/adr/NNNN-slug.md` once
it has bitten twice or must outlive BATON pruning. Keep <= 15 lines (longer = ignored).
Gate: shown only by `repo_graph.py --impact` when a target matches `touches` (max 2 ADRs);
never loaded globally. Retire with `status: superseded` (or `draft`); never delete history.
