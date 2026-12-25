# ADR-004 — Downloader deferred and disabled by default

- **Status:** Accepted (2026-10-20)

## Decision

The URL downloader is **not part of the MVP**. In Phase 1 it appears in the capability document
only as `features.downloader.enabled: false` with an explicit reason and no adapters.

## Rationale

- Legality and platform terms are unresolved and platform-specific; a self-hosted operator takes
  on that responsibility.
- Extractor reliability changes weekly; a broken adapter must not affect conversion.
- Shipping it disabled-by-default makes the security work (SSRF, DNS rebinding, redirect
  re-validation, egress allowlists) a deliberate, reviewable phase rather than an afterthought.

## Consequences

- `OMNIFORGE_DOWNLOADER_ENABLED=true` **fails startup** until the capability document also
  advertises the downloader. The two sources of truth cannot disagree.
- Phase 4 must add: adapter protocol, consent gate, SSRF-hardened HTTP client, per-platform
  capability notes, and an egress-restricted container.
- The UI must not advertise downloading until it is enabled.

## Explicitly out of scope, permanently

DRM circumvention, paywall bypass, private/authenticated content without authorisation.
