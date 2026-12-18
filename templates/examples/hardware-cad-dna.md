# ForgeLab CAD — Curated Founder DNA Cartridge
> **Curated & hand-pruned ONLY.** NEVER auto-append one-off preferences — keep under 15 lines.

- **Context & Shell:** Read `PROJECT_CONTEXT.md` and run `python scripts/sdk_info.py` on cold start. Shell: `bash` / `PowerShell`.
- **Market & Hardware ROI:** Low-BOM manufacturable parts; eliminate hard-to-source COTS fasteners where printable snap-fits or standard stock suffice; optimize multi-part batch throughput.
- **Target Machines & Physics:** Document your active hardware profiles, material tolerances, thermal/clearance limits, and minimum safety margins here.
- **Craft & Visual Taste:** Keep core geometry/physics engines strictly acyclic and decoupled from UI; never ship coarse misleading proxy previews when a 60 FPS GPU representation exists; respect existing CI contract tests.
- **Protected Local Items:** Never kill running local CAD/preview servers, modify fixture profiles permanently, or commit scratch exports.
