# AGENTS.md — Developer & AI Instructions for Fixpare

This file defines project rules for developers and AI assistants working inside the `fixpare/` B2B Phone Parts Supply platform.

## 1. Fixpare Precision Lab Design System

All storefront templates, components, and styling changes inside `fixpare/` should adhere to [FIXPARE_DESIGN_SYSTEM.md](file:///c:/Users/Asusr/.gemini/antigravity/scratch/cad-management-app/fixpare/FIXPARE_DESIGN_SYSTEM.md):

- **Display & Headings (`h1`, `h2`, `h3`)**: Use `Space Grotesk` (`font-display`) in `#f8fafc` with tight tracking (`tracking-tight`).
- **UI & Interface**: Use `Plus Jakarta Sans` (`font-sans`).
- **SKUs, Prices (`₹`/`$`), Stock & Specs**: Use `JetBrains Mono` (`font-mono tabular-nums`).
- **Canvas**: ESD Matte Carbon (`#07090d` base, `#0c1018` elevated, `#111622` cards).
- **Primary Buttons**: Bench Emerald `#10b981` (hover `#34d399`) with `#06090d !important` pitch-black text and `.glow-emerald`.
- **Technical Signal Accent**: Precision Cyan `#22d3ee` for SKUs, quality grade badges, and hardware telemetry.
- **Secondary Buttons**: `#161d2b` surface with `#e2e8f0` text and `1px solid rgba(148, 163, 184, 0.2)` border.
- **Zero Underline Policy**: No link or button underlines (`text-decoration: none !important;`).

## 2. Verification Before Finishing

- Run `python manage.py check` inside `fixpare/` to verify Django configuration and templates.
- Verify homepage and storefront routes render cleanly without template errors and remain responsive from `360px` to `1440px`.
