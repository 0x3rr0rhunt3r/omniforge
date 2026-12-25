# ADR-006 — Upgrade to Next.js 16 during Phase 1

- **Status:** Accepted (2026-10-20)
- **Supersedes:** the "Next.js 15" line in PLAN.md §4.1

## Context

The Phase 1 web build was implemented on Next.js 15.5.x as planned. `npm audit --omit=dev`
reported two advisories (one high) in the PostCSS copy bundled by Next
(`GHSA-r28c-9q8g-f849`, source-map path traversal). The advisory range covers every Next release
up to `16.3.0-preview.10`; the only patched version is **16.4.2**. There is no 15.x fix.

## Decision

Upgrade `next` and `eslint-config-next` to `^16.4.2` now, while the project has a single page and
no Next-specific abstractions to migrate.

## Consequences

- `npm audit --omit=dev` reports **0 vulnerabilities**.
- `eslint-config-next` 16 ships native flat configs, so `eslint.config.mjs` now imports
  `eslint-config-next/core-web-vitals` and `eslint-config-next/typescript` directly instead of
  going through `FlatCompat`. `@eslint/eslintrc` is no longer needed.
- Next changed `tsconfig.json` to `"jsx": "react-jsx"` (automatic runtime). Accepted.
- `react-hooks` v7 flags `setState` inside an effect, so `ThemeToggle` now swaps icons with CSS
  (`dark:`) instead of a mounted flag — which also removes the hydration-mismatch risk.
- Future upgrades must re-run: `npm run lint`, `typecheck`, `test`, `build`, `npm audit`.

## Verification

Run on 2026-10-20 after the upgrade: lint ✅, typecheck ✅, 8 Vitest tests ✅, production build ✅,
`npm audit --omit=dev` ✅ (0 vulnerabilities).
