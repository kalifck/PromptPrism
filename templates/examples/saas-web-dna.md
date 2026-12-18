# Acme SaaS — Curated Founder DNA Cartridge
> **Curated & hand-pruned ONLY.** NEVER auto-append one-off preferences — keep under 15 lines.

- **Context & Shell:** Read `docs/ARCHITECTURE.md` on cold start; run `npm run schema:dump` for live DB/API contracts. Shell: `bash`.
- **Business & User ROI:** Bootstrapped B2B SMBs — prioritize < 200 ms p95 page loads, zero paid third-party bloat, and dead-simple onboarding over enterprise RBAC edge cases.
- **Core Tech & Budgets:** Next.js App Router + Postgres (Drizzle) + Stripe webhooks. Zero new npm deps without justifying bundle-size impact (< 15 KB gzipped).
- **Taste & Invariants:** Never ship fake optimistic UI that hides failed writes; every API schema change updates shared Zod types in `packages/contracts/` first; respect existing Playwright & Vitest suites.
- **Protected Local Items:** Never touch running local Postgres (`:5432`), `.env.local`, or `supabase/seed.local.sql`.
