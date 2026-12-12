# Fixpare — B2B Wholesale Phone Spare Parts Design System

> **STANDARD FOR ALL FIXPARE STOREFRONT INTERFACES**  
> Built on a high-contrast **Light Industrial Material** palette, engineered for repair technicians and wholesale procurement desks with `Syne` display headlines, `Commissioner` interface typography, `Source Code Pro` tabular SKUs/pricing, and `Material Symbols Outlined` iconography.

---

## 1. Typography & Font Scale

| Role | Font Family | Weights | Usage |
| :--- | :--- | :--- | :--- |
| **Display & Headline** | `Syne` | 600, 700 | Hero display titles, section headings, brand wordmark, KPI callouts |
| **Title, Body & Label** | `Commissioner` | 400, 500, 600 | Navigation, card titles, descriptions, buttons, filter pills, form inputs |
| **Technical Monospace** | `Source Code Pro` | 500, 600 | SKUs (`FXP-DSP-15PM`), prices (`₹`), stock counts, discount badges, warranty tags |

### Type Tokens
- `display-lg`: `48px / 54px`, `-1px` tracking, weight `700` (`display-lg-mobile`: `32px / 38px`)
- `headline-lg`: `34px / 40px`, `-0.5px` tracking, weight `700` (`headline-lg-mobile`: `26px / 32px`)
- `headline-md`: `24px / 30px`, `-0.25px` tracking, weight `600`
- `title-lg`: `18px / 24px`, weight `600` | `title-md`: `16px / 22px`, weight `600`
- `body-lg`: `16px / 24px`, weight `400` | `body-md`: `14px / 20px`, weight `400` | `body-sm`: `12px / 18px`, weight `400`
- `label-lg`: `14px / 20px`, weight `600` | `label-md`: `12px / 16px`, weight `600` | `label-sm`: `11px / 14px`, weight `600`
- `mono-md`: `13px / 18px`, weight `600` | `mono-sm`: `11px / 16px`, weight `500`

---

## 2. Color Tokens (Light Surface System)

### Surfaces & Ink
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `light-surface` / `light-background` | `#F7F9FB` | Page canvas and category strip |
| `light-surface-container-lowest` | `#FFFFFF` | Header, footer, product cards, category cards, hero section |
| `light-surface-container-low` | `#F2F4F6` | Search bar, hero showcase card, brand filter strip, stat tiles |
| `light-surface-container` | `#ECEEF0` | Subtle section dividers and borders |
| `light-on-surface` | `#191C1E` | Primary headings, body titles, prices |
| `light-on-surface-variant` | `#434655` | Secondary descriptions, muted labels, SKUs |
| `light-outline-variant` | `#C4C5D7` | `1px` crisp structural borders |
| `light-inverse-surface` / `on-surface` | `#2D3133` / `#EFF1F3` | Top dispatch announcement bar |

### Brand, Status & Semantic Accents
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `light-primary` / `container` | `#0037B0` / `#1D4ED8` | Primary buttons (`Find Part`, `Add to Cart`, `Browse Parts Catalog`), active brand pill, brand mark |
| `light-secondary-container` / `on` | `#DCE1FF` / `#1D2C63` | Eyebrow badges, `FAST MOVER` pills |
| `light-tertiary` / `container` | `#6B3700` / `#FFEDE3` | Bulk tier badges (`5+ pcs: -12%`), `NEW STOCK`, `5 PM` cutoff |
| `accent` / `on-accent` | `#D97707` / `#2A2A2A` | Live dispatch dot & `SHOP10` promo highlight |
| `success` / `success-container` | `#047857` / `#D1FAE5` | Stock count pills (`120 pcs`), `6 Mo` DOA warranty, `0.4%` RMA stat |
| `warning-container` / `on` | `#FEF3C7` / `#78350F` | Discount pills (`-24%`, `-20%`) |

---

## 3. Spacing, Radii & Motion

- **Radii**: `sm: 4px`, `DEFAULT: 8px`, `md: 12px`, `lg: 16px`, `xl: 24px`, `full: 9999px`
- **Gutters**: `gutter-xs: 4px`, `gutter-sm: 8px`, `gutter-md: 16px`, `gutter-lg: 24px`, `gutter-xl: 32px`, `section: 56px`, `page-margin: 24px`
- **Transitions**: `duration-state-change` (`120ms ease-out`) on buttons, cards, inputs, and filter pills.
