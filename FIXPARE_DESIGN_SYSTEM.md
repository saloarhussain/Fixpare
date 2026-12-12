# Fixpare Precision Lab — Design System Specification

> **STANDARD FOR ALL FIXPARE STOREFRONT & B2B SUPPLY INTERFACES**
> Fixpare is a B2B wholesale smartphone parts & micro-soldering supply platform. Its visual language combines **ESD Cleanroom Precision**, **Diagnostic Telemetry**, and **High-Velocity B2B Procurement**.

---

## 1. Brand Aesthetic & Visual Principles

1. **ESD Matte Carbon Canvas**: High-contrast dark-lab surfaces (`#07090d` -> `#0c1018` -> `#111622`) reduce technician eye fatigue and frame product hardware photography cleanly.
2. **Engineering Precision Over Ornament**: Replace decorative serifs and warm luxury golds with geometric display typography (`Space Grotesk`), crisp `1px` structural borders, subtle PCB dot/hairline grids, and diagnostic color coding.
3. **Tabular Data Clarity**: Every SKU (`FXP-DSP-15PM`), price (`₹` / `$`), inventory count, and dispatch cutoff uses `JetBrains Mono` with `tabular-nums` so quantities and unit economics align vertically.
4. **Zero-Ambiguity Action Hierarchy**: Primary procurement CTAs use high-visibility Signal Emerald (`#10b981`) with pitch-black (`#06090d`) text; technical specifications and telemetry accents use Precision Cyan (`#22d3ee`).

---

## 2. Typography Hierarchy

| Role | Font Family | Weights | Usage | CSS / Tailwind |
| :--- | :--- | :--- | :--- | :--- |
| **Display & Headings** | `Space Grotesk` | 500, 600, 700 | Hero titles, section headings (`h1`–`h3`), modal titles, metric callouts | `font-display tracking-tight text-slate-50` |
| **Interface & Body** | `Plus Jakarta Sans` | 400, 500, 600, 700 | Navigation, buttons, descriptions, form labels, filter lists | `font-sans` |
| **Technical & Telemetry** | `JetBrains Mono` | 400, 500, 600, 700 | SKUs, prices, stock badges, quality grades, compatibility strings, GST tags | `font-mono tabular-nums` |

### Typography Rules
- **Headings (`h1`, `h2`, `h3`)**: Use `Space Grotesk`, tight tracking (`-0.025em`), `#f8fafc` text.
- **Prices & Counters**: Always apply `font-mono tabular-nums`. Default primary currency is Indian Rupee (`₹`) with instant toggle to USD (`$`).

---

## 3. Color Palette & Design Tokens

### Surface Hierarchy (Carbon Slate)
| Token | Hex / Value | Usage |
| :--- | :--- | :--- |
| `--fxp-bg-base` | `#07090d` | Main page backdrop |
| `--fxp-bg-elevated` | `#0c1018` | Top announcement bar, sticky header, footer, modals |
| `--fxp-bg-surface` | `#111622` | Cards, product tiles, comparison panels (`.card-surface`) |
| `--fxp-bg-control` | `#161d2b` | Secondary buttons, filter pills, inactive tabs (hover `#1d2638`) |
| `--fxp-border-subtle` | `rgba(148, 163, 184, 0.12)` | Card & section dividers |
| `--fxp-border-strong` | `rgba(148, 163, 184, 0.24)` | Hover borders, active inputs |

### Semantic & Signal Accents
| Role | Hex | Usage |
| :--- | :--- | :--- |
| **Bench Emerald (Primary CTA)** | `#10b981` (hover `#34d399`) | Primary buttons (`Browse Parts Catalog`, `Add to Cart`, `Checkout`), in-stock dots, live verified badges |
| **Precision Cyan (Tech Signal)** | `#22d3ee` (muted `#06b6d4`) | SKU codes, OLED/Service Pack callouts, active brand/spec highlights, blueprint accents |
| **Diagnostic Amber (Logistics)** | `#fbbf24` (muted `#f59e0b`) | Low-stock warnings, same-day dispatch cutoff timer, bulk discount alerts |
| **Critical / Out-of-Stock** | `#fb7185` (Rose 400) | Out-of-stock status, destructive actions, validation errors |

### Text Scale
- **Primary**: `#f8fafc`
- **Body**: `#cbd5e1`
- **Secondary / Muted**: `#94a3b8`
- **Subtle / Metadata**: `#64748b`

---

## 4. Interactive Controls & Surfaces

### Primary Button (`.btn-primary`)
- **Background**: `#10b981` (hover `#34d399`)
- **Text Color**: `#06090d !important` (Pitch-Black for AAA contrast; never white)
- **Shadow**: `0 0 24px -4px rgba(16, 185, 129, 0.4)` (`.glow-emerald`)
- **Radius**: `0.625rem` (`10px`) or `0.75rem` (`12px`)
- **Font**: `Plus Jakarta Sans`, `font-semibold` (`600`)

### Secondary Button (`.btn-secondary`)
- **Background**: `#161d2b` (hover `#1d2638`)
- **Text Color**: `#e2e8f0` (hover `#ffffff`)
- **Border**: `1px solid rgba(148, 163, 184, 0.2)`

### Card Surface (`.card-surface`)
- **Background**: `linear-gradient(160deg, rgba(20, 27, 41, 0.88) 0%, rgba(12, 16, 24, 0.96) 100%)`
- **Border**: `1px solid rgba(148, 163, 184, 0.13)`
- **Highlight**: `box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04)`
- **Backdrop Blur**: `blur(12px)`

### Glass Input (`.glass-input`)
- **Background**: `#0c1018`
- **Text**: `#f8fafc`
- **Border**: `1px solid rgba(148, 163, 184, 0.18)`
- **Focus**: `border-color: rgba(34, 211, 238, 0.55)`, subtle cyan/emerald ring.

### Zero-Underline Policy
All links (`a`), buttons (`button`), and interactive badges must enforce `text-decoration: none !important` across default, hover, focus, and active states.

---

## 5. Responsive Breakpoints & Layout Standards

- **Container Max Width**: `max-w-7xl` (`1280px`) with `px-4 sm:px-6 lg:px-8`.
- **Mobile Support (`360px`–`480px`)**: Zero horizontal overflow (`overflow-x-clip`), sticky mobile search bar, drawer navigation, single/2-column compact card grids, and thumb-friendly `>= 40px` tap targets.
