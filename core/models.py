import re
from django.db import models, OperationalError, ProgrammingError

class NewsletterSubscriber(models.Model):
    email = models.EmailField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email


class ContactInquiry(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField()
    subject = models.CharField(max_length=200)
    message = models.TextField()
    is_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Contact Inquiries"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.subject} from {self.name}"


class Warehouse(models.Model):
    """Dispatch warehouse / regional parts hub configurable by admin (unlimited)."""

    name = models.CharField(max_length=120, help_text="e.g. Mumbai Central Hub")
    code = models.CharField(
        max_length=32,
        unique=True,
        blank=True,
        help_text="Unique warehouse code (e.g. WH-MUM-01). Auto-generated if left blank.",
    )
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=80, blank=True)
    pincode = models.CharField(max_length=20, db_index=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    manager_name = models.CharField(max_length=120, blank=True, verbose_name="Hub Manager")
    shiprocket_pickup_location = models.CharField(
        max_length=120,
        blank=True,
        help_text="Shiprocket pickup location nickname used when dispatching orders from this hub.",
    )
    supports_60_min_dispatch = models.BooleanField(
        default=True,
        verbose_name="60-Min Rapid Local Dispatch",
        help_text="Offer 60-minute urgent local repair dispatch for matching pincodes.",
    )
    serviceable_pincodes = models.TextField(
        blank=True,
        help_text="Comma-separated pincodes or 3-digit prefixes for 60-min local dispatch (e.g. 400001, 400004, 400).",
    )
    cutoff_time = models.CharField(max_length=40, default='5:00 PM IST', blank=True)
    operating_hours = models.CharField(
        max_length=80,
        default='9:30 AM – 8:30 PM IST',
        blank=True,
        help_text="Hub operating hours for counter pickup & 60-min runner dispatch.",
    )
    gst_number = models.CharField(
        max_length=32,
        blank=True,
        verbose_name="Hub GSTIN",
        help_text="State GSTIN for intrastate/interstate B2B tax invoices.",
    )
    is_primary = models.BooleanField(default=False, verbose_name="Primary Hub")
    is_active = models.BooleanField(default=True, verbose_name="Active")
    display_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Warehouse"
        verbose_name_plural = "Warehouses"
        ordering = ['-is_primary', 'display_order', 'name']

    def save(self, *args, **kwargs):
        if not self.code:
            city_prefix = re.sub(r'[^A-Z0-9]', '', (self.city or self.name or 'HUB').upper())[:3] or 'HUB'
            seq = 1
            while True:
                candidate = f"WH-{city_prefix}-{seq:02d}"
                qs = Warehouse.objects.filter(code=candidate)
                if self.pk:
                    qs = qs.exclude(pk=self.pk)
                if not qs.exists():
                    self.code = candidate
                    break
                seq += 1
        else:
            self.code = self.code.strip().upper()

        super().save(*args, **kwargs)
        if self.is_primary:
            Warehouse.objects.exclude(pk=self.pk).filter(is_primary=True).update(is_primary=False)

    def get_serviceable_tokens(self):
        tokens = [
            t.strip()
            for t in re.split(r'[\s,;]+', self.serviceable_pincodes or '')
            if t.strip()
        ]
        if self.pincode and self.pincode.strip() not in tokens:
            tokens.insert(0, self.pincode.strip())
        return tokens

    def matches_pincode(self, raw_pincode):
        return self._pincode_match_score(raw_pincode) > 0

    def _pincode_match_score(self, raw_pincode):
        pin = re.sub(r'\s+', '', str(raw_pincode or ''))
        if not pin:
            return 0
        best = 0
        for token in self.get_serviceable_tokens():
            if len(token) <= 4:
                if pin.startswith(token):
                    best = max(best, 300 + len(token))
            elif pin == token:
                best = max(best, 400 + len(token))
        return best

    def routing_score(self, raw_pincode='', city='', state=''):
        """Score warehouse fit: exact pin (400+) > prefix pin (300+) > city (200) > state (100)."""
        pin_score = self._pincode_match_score(raw_pincode)
        if pin_score:
            return pin_score, 'pincode'
        c = (city or '').strip().lower()
        if c and self.city and c == self.city.strip().lower():
            return 200, 'city'
        s = (state or '').strip().lower()
        if s and self.state and s == self.state.strip().lower():
            return 100, 'state'
        return 0, ''

    @classmethod
    def match_for_pincode(cls, raw_pincode, city='', state=''):
        """Return the highest-specificity active warehouse matching pincode, city, or state (or None)."""
        active = list(cls.objects.filter(is_active=True))
        best_wh = None
        best_key = None
        for wh in active:
            score, _ = wh.routing_score(raw_pincode, city=city, state=state)
            if score <= 0:
                continue
            rank_key = (
                score,
                1 if wh.supports_60_min_dispatch else 0,
                1 if wh.is_primary else 0,
                -int(wh.display_order or 0),
            )
            if best_key is None or rank_key > best_key:
                best_key = rank_key
                best_wh = wh
        return best_wh

    def has_stock_for(self, required_items):
        """Return True if this warehouse covers all required (product_id, qty) pairs.

        For products that do not yet have any WarehouseStock rows anywhere, falls back
        to global catalog stock (so unallocated SKUs remain dispatchable).
        """
        if not required_items:
            return True
        from catalog.models import WarehouseStock
        product_ids = [pid for pid, _ in required_items if pid]
        if not product_ids:
            return True
        tracked_ids = set(
            WarehouseStock.objects.filter(product_id__in=product_ids)
            .values_list('product_id', flat=True)
            .distinct()
        )
        if not tracked_ids:
            return True
        wh_stocks = dict(
            WarehouseStock.objects.filter(warehouse=self, product_id__in=tracked_ids)
            .values_list('product_id', 'quantity')
        )
        for pid, qty in required_items:
            if pid in tracked_ids and wh_stocks.get(pid, 0) < (qty or 1):
                return False
        return True

    @classmethod
    def resolve_for_order(cls, raw_pincode='', city='', state='', required_items=None):
        """Return (warehouse, match_reason, is_rapid_60_min) with stock check & primary fallback."""
        active = list(cls.objects.filter(is_active=True))
        if not active:
            return None, 'none', False

        candidates = []
        for wh in active:
            score, reason = wh.routing_score(raw_pincode, city=city, state=state)
            if score <= 0:
                continue
            in_stock = wh.has_stock_for(required_items)
            rank_key = (
                1 if in_stock else 0,
                score,
                1 if wh.supports_60_min_dispatch else 0,
                1 if wh.is_primary else 0,
                -int(wh.display_order or 0),
            )
            candidates.append((rank_key, wh, reason, score))

        if candidates:
            candidates.sort(key=lambda item: item[0], reverse=True)
            best_key, best_wh, best_reason, best_score = candidates[0]
            if best_key[0] == 1:
                is_rapid = bool(best_wh.supports_60_min_dispatch and best_score >= 200)
                return best_wh, best_reason, is_rapid
            in_stock_active = [w for w in active if w.has_stock_for(required_items)]
            if in_stock_active:
                fallback_wh = next((w for w in in_stock_active if w.is_primary), None) or in_stock_active[0]
                return fallback_wh, 'stock_fallback', False
            is_rapid = bool(best_wh.supports_60_min_dispatch and best_score >= 200)
            return best_wh, best_reason, is_rapid

        in_stock_active = [w for w in active if w.has_stock_for(required_items)]
        pool = in_stock_active or active
        primary = next((w for w in pool if w.is_primary), None) or pool[0]
        return primary, 'primary_fallback', False

    def __str__(self):
        return f"{self.name} ({self.code})"


def ensure_core_migrated():
    """Ensure core migrations are applied (needed on Vercel where build skips migrate)."""
    from django.db import connection
    from django.core.management import call_command

    if getattr(connection, 'needs_rollback', False):
        connection.rollback()
    call_command('migrate', 'core', verbosity=0, interactive=False)


class HeroVideoAsset(models.Model):
    """Stores metadata for an uploaded hero render video persisted in DB."""

    CHUNK_SIZE = 1536 * 1024  # 1.5 MiB (safely below Vercel 4.5 MB payload limit)

    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, default='video/mp4')
    total_size = models.PositiveBigIntegerField(default=0)
    total_chunks = models.PositiveIntegerField(default=0)
    is_complete = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.filename} ({self.total_size} bytes)"


class HeroVideoChunk(models.Model):
    """Binary slice of a HeroVideoAsset."""

    asset = models.ForeignKey(HeroVideoAsset, on_delete=models.CASCADE, related_name='chunks')
    index = models.PositiveIntegerField()
    data = models.BinaryField()

    class Meta:
        unique_together = ('asset', 'index')
        ordering = ['index']


class SiteImageAsset(models.Model):
    """Stores uploaded storefront images (Bento cards, Hero poster) in DB for Vercel persistence."""

    key = models.SlugField(max_length=80, unique=True)
    content_type = models.CharField(max_length=80, default='image/webp')
    data = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key


class StorefrontThemeSettings(models.Model):
    """Singleton configuration for homepage scroll-video hero and storefront theme customization."""

    PLAYBACK_MODE_CHOICES = [
        ('scrub', 'Apple-Style Scroll Scrub'),
        ('autoplay', 'Autoplay While Visible'),
    ]

    # Hero Video & Scroll Playback
    hero_video_enabled = models.BooleanField(default=True)
    hero_video_mode = models.CharField(max_length=20, choices=PLAYBACK_MODE_CHOICES, default='scrub')
    hero_video_url = models.CharField(max_length=500, blank=True, default='/static/videos/hero-render.mp4')
    hero_video_webm_url = models.CharField(max_length=500, blank=True, default='/static/videos/hero-render.webm')
    hero_poster_url = models.CharField(
        max_length=500,
        blank=True,
        default='https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=2000&q=85',
    )

    # Scroll Choreography & Visual Tuning
    hero_scroll_height_vh = models.PositiveIntegerField(default=280)
    hero_scrub_smoothing = models.FloatField(default=0.16)
    hero_video_opacity = models.PositiveIntegerField(default=90)
    hero_vignette_strength = models.PositiveIntegerField(default=45)
    hero_fade_overlay_on_scroll = models.BooleanField(default=True)
    hero_overlay_fade_start = models.PositiveIntegerField(default=70)
    hero_show_scroll_cue = models.BooleanField(default=True)
    hero_show_progress_bar = models.BooleanField(default=True)

    # Hero Editorial Copy & CTAs
    hero_badge_text = models.CharField(max_length=120, default='B2B Wholesale Phone Parts & Components')
    hero_title_line1 = models.CharField(max_length=120, default='Quality is our identity.')
    hero_title_line2 = models.CharField(max_length=120, default='Delivery in 60 minutes.')
    hero_subtitle = models.TextField(
        default='100% Bench-Fixture & ESD Tested — Rapid Local Dispatch for Urgent Repairs. OLED displays, zero-cycle Li-Ion batteries, charging flex assemblies, and micro-soldering tools.'
    )
    hero_primary_cta_text = models.CharField(max_length=80, default='Browse Parts Catalog')
    hero_secondary_cta_text = models.CharField(max_length=80, default='Open Repair Shop Account')

    # Design Tokens JSON (accent, typography, radius, spotlight_bento)
    design_tokens_json = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    DEFAULT_SPOTLIGHT_BENTO = {
        'enabled': True,
        'height_px': 672,
        'gap_px': 16,
        'radius_px': 16,
        'scrim_strength': 75,
        'left': {
            'eyebrow': 'FIXPARE • DISPLAYS & DIGITIZERS',
            'title': 'ProMotion OLED & Service Packs',
            'subtitle': '120Hz LTPO OLED panels, True Tone programmable screens, and OEM pulled assemblies tested on fixture benches.',
            'cta': 'Shop Display Assemblies',
            'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=1200&q=85',
            'link_url': '/shop/?category=screens-displays',
        },
        'top_right': {
            'eyebrow': 'POWER & CHARGING',
            'title': 'Zero-Cycle Li-Ion Batteries',
            'subtitle': 'High-density cells with TI protection ICs & pre-cut adhesives',
            'image_url': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=1200&q=85',
            'link_url': '/shop/?category=batteries-power',
        },
        'bottom_right': {
            'eyebrow': 'BENCH & BOARD LEVEL',
            'title': 'Micro-Soldering & Flex Modules',
            'subtitle': 'USB-C charging ports, PMICs, BGA stencils, and precision ESD tools.',
            'image_url': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=1200&q=85',
            'link_url': '/shop/?category=micro-soldering-tools',
        },
    }

    DEFAULT_PRICE_CARDS = {
        'enabled': True,
        'eyebrow': 'WHOLESALE BUDGET TIERS',
        'heading': 'Shop Parts by Budget',
        'cards': [
            {
                'badge': 'Flex & Connectors',
                'title': 'Under ₹999',
                'price_cap': '999',
                'subtitle': 'Charging ports, proximity flex cables, earpieces & adhesive kits.',
                'cta': 'Shop Under ₹999',
                'link_url': '/shop/?max_price=999',
            },
            {
                'badge': 'Batteries & Lenses',
                'title': 'Under ₹2,499',
                'price_cap': '2499',
                'subtitle': 'Zero-cycle batteries, rear glass housings & camera replacements.',
                'cta': 'Shop Under ₹2,499',
                'link_url': '/shop/?max_price=2499',
            },
            {
                'badge': 'Displays & Stations',
                'title': 'Under ₹6,999',
                'price_cap': '6999',
                'subtitle': 'AMOLED & Soft OLED assemblies, hot-air stations & microscopes.',
                'cta': 'Shop Under ₹6,999',
                'link_url': '/shop/?max_price=6999',
            },
        ],
    }

    DEFAULT_PERSONALISED_SECTION = {
        'enabled': True,
        'eyebrow': 'B2B PARTNER PROGRAM • BULK SUPPLY',
        'title': 'Wholesale Accounts for Repair Shops',
        'subtitle': 'Unlock tiered bulk pricing on 5+, 10+, and 25+ unit trays, GST-compliant tax invoicing, dedicated RMAs with 6-month DOA coverage, and same-day dispatch for orders before 5 PM.',
        'tag1': 'Tiered Bulk Discounts',
        'tag2': '6-Month DOA Warranty',
        'tag3': 'GST Tax Invoices',
        'cta_text': 'Request Bulk Quote',
        'cta_url': '/contact/?subject=bulk-quote',
        'secondary_cta_text': 'Browse All Parts',
        'secondary_cta_url': '/shop/',
        'image_url': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=1200&q=85',
    }

    DEFAULT_HOMEPAGE_CONTENT = {
        'announcement': {
            'enabled': True,
            'text': 'Fixpare B2B Wholesale Dispatch is LIVE:',
            'link_text': 'Shop Parts!',
            'link_url': '/shop/',
            'secondary_text': 'Same-Day Express Dispatch Before 5 PM · 6-Month DOA Warranty',
            'brand_name': 'FIXPARE',
            'brand_sub': 'PHONE PARTS SUPPLY',
        },
        'hero': {
            'enabled': True,
            'autoplay': True,
            'autoplay_interval': 5,
            'transition_style': 'fade',
            'show_arrows': True,
            'show_dots': True,
            'pause_on_hover': True,
            'eyebrow': 'FIXPARE B2B Supply',
            'title': 'OEM Screens & Phone Parts',
            'offer_badge': 'Repair Shop Pricing',
            'offer_highlight': 'Up to 18% Off',
            'offer_subtitle': 'On Bulk 5+ & 10+ Trays · iPhone, Samsung & Pixel',
            'cta_text': 'Browse Parts Catalog',
            'cta_url': '/shop/',
            'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=2000&q=85',
            'slides': [
                {
                    'enabled': True,
                    'eyebrow': 'FIXPARE B2B Supply',
                    'title': 'OEM Screens & Phone Parts',
                    'offer_badge': 'Repair Shop Pricing',
                    'offer_highlight': 'Up to 18% Off',
                    'offer_subtitle': 'On Bulk 5+ & 10+ Trays · iPhone, Samsung & Pixel',
                    'cta_text': 'Browse Parts Catalog',
                    'cta_url': '/shop/',
                    'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=2000&q=85',
                },
                {
                    'enabled': True,
                    'eyebrow': '100% Bench-Tested',
                    'title': 'Zero-Cycle Batteries & Flex',
                    'offer_badge': 'TI IC Protected',
                    'offer_highlight': '6-Mo Warranty',
                    'offer_subtitle': 'Pre-Applied Adhesives · ESD Anti-Static Packaging',
                    'cta_text': 'Shop Batteries',
                    'cta_url': '/shop/?category=batteries-power',
                    'image_url': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=2000&q=85',
                },
                {
                    'enabled': True,
                    'eyebrow': 'Micro-Soldering Lab',
                    'title': 'IC Chips, Stencils & Stations',
                    'offer_badge': 'Pro Workshop Gear',
                    'offer_highlight': 'Flat 15% Off',
                    'offer_subtitle': 'PMICs, Tristar/Hydra ICs, Hot-Air & Flux Consumables',
                    'cta_text': 'Shop Tools & ICs',
                    'cta_url': '/shop/?category=micro-soldering-tools',
                    'image_url': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=2000&q=85',
                },
            ],
            'strip_enabled': True,
            'strip_icon': 'credit_card',
            'strip_text_primary': 'GST Tax Invoice & Instant Bulk Rebate on Orders Over ₹15,000',
            'strip_text_secondary': 'Same-Day Express Air Dispatch · 100% Bench QC Verified',
        },
        'carousel': {
            'enabled': True,
            'eyebrow': 'FIXPARE Fast-Moving SKUs',
            'title': 'Top Wholesale Displays & Batteries',
            'subtitle': 'Starting at ₹450',
            'header_cta_text': 'Shop Now',
            'header_cta_url': '#bento-grid',
            'bottom_cta_text': 'View All Parts',
            'bottom_cta_url': '/shop/',
            'bg_image_url': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=2000&q=85',
            'source_mode': 'auto',
            'cards': [
                {
                    'title': 'iPhone 15 Pro Max Soft OLED',
                    'price': '$89',
                    'compare_price': '$115',
                    'link_url': '/shop/?category=screens-displays',
                    'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=900&q=80',
                },
                {
                    'title': 'Galaxy S24 Ultra Service Pack',
                    'price': '$135',
                    'compare_price': '$165',
                    'link_url': '/shop/?category=screens-displays',
                    'image_url': 'https://images.unsplash.com/photo-1610945415295-d9bbf067e59c?auto=format&fit=crop&w=900&q=80',
                },
                {
                    'title': 'iPhone 14 Pro Zero-Cycle Cell',
                    'price': '$24',
                    'compare_price': '$32',
                    'link_url': '/shop/?category=batteries-power',
                    'image_url': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=900&q=80',
                },
            ],
        },
        'bento': {
            'enabled': True,
            'left': {
                'brand_label': 'FIXPARE · OEM',
                'pill_badge': 'Service Pack',
                'eyebrow': 'FIXPARE Display Lab',
                'title': 'Factory Calibrated OLED Panels',
                'cta_badge': 'Bulk Tier Ready',
                'link_url': '/shop/?category=screens-displays',
                'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=1200&q=85',
            },
            'top_right': {
                'eyebrow': 'High-Cycle Power · FIXPARE',
                'title': 'Zero-Cycle Diagnostic Batteries',
                'subtitle': 'BMS-matched cells with pre-cut OEM waterproof adhesive strips.',
                'cta_text': 'Shop Now',
                'link_url': '/shop/?category=batteries-power',
                'image_url': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=1200&q=85',
            },
            'bottom_right': {
                'eyebrow': 'Board Level Repair',
                'title': 'USB-C Flex & Charging Modules',
                'subtitle': 'Original board-to-board FPC connectors & fast-charge ports.',
                'link_url': '/shop/?category=charging-ports-flex',
                'image_url': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=1200&q=85',
            },
        },
        'wrapped': {
            'enabled': True,
            'icon': 'memory',
            'title': 'Shop by Component Category',
            'items': [
                {
                    'label': 'OLED Screens',
                    'link_url': '/category/screens-displays/',
                    'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=600&q=80',
                },
                {
                    'label': 'Batteries',
                    'link_url': '/category/batteries-power/',
                    'image_url': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=600&q=80',
                },
                {
                    'label': 'Charging Flex',
                    'link_url': '/category/charging-ports-flex/',
                    'image_url': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=600&q=80',
                },
                {
                    'label': 'Camera Modules',
                    'link_url': '/category/camera-modules/',
                    'image_url': 'https://images.unsplash.com/photo-1516035069371-29a1b244cc32?auto=format&fit=crop&w=600&q=80',
                },
                {
                    'label': 'Back Glass',
                    'link_url': '/category/back-glass-housings/',
                    'image_url': 'https://images.unsplash.com/photo-1610945415295-d9bbf067e59c?auto=format&fit=crop&w=600&q=80',
                },
                {
                    'label': 'Bench Tools',
                    'link_url': '/category/micro-soldering-tools/',
                    'image_url': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=600&q=80',
                },
            ],
        },
        'price_and_personalised': {
            'enabled': True,
            'price_cards': [
                {
                    'eyebrow': 'Shop by Budget',
                    'title': 'Under ₹999',
                    'cta_text': 'Explore',
                    'link_url': '/shop/?max_price=12',
                },
                {
                    'eyebrow': 'Shop by Budget',
                    'title': 'Under ₹2,999',
                    'cta_text': 'Explore',
                    'link_url': '/shop/?max_price=36',
                },
            ],
            'personalised': {
                'enabled': True,
                'eyebrow': 'Partner Wholesale',
                'title': 'Custom Shop Tray & Bulk Orders',
                'subtitle': 'Lock in monthly allocation for high-volume iPhone & Samsung repairs.',
                'cta_text': 'Request Bulk Quote',
                'link_url': '/contact/?subject=bulk-quote',
                'image_url': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=1200&q=80',
            },
        },
        'trust_guarantees': {
            'enabled': True,
            'items': [
                {'icon': 'verified', 'label': '100% Bench Tested'},
                {'icon': 'local_shipping', 'label': 'Same-Day Dispatch'},
                {'icon': 'autorenew', 'label': 'Easy DOA RMA'},
                {'icon': 'workspace_premium', 'label': '6-Month Warranty'},
            ],
        },
        'vault_atelier': {
            'enabled': True,
            'vault': {
                'eyebrow': 'FIXPARE Pro Partner',
                'title': 'Net-15 Credit & Priority Stock Hold',
                'subtitle': 'Verified repair chains receive guaranteed screen allocation and instant RMA credit.',
                'link_url': '/contact/?subject=pro-partner',
                'image_url': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=1200&q=80',
            },
            'top_right': {
                'eyebrow': 'ESD Safe Packaging',
                'title': 'Shockproof Foam & Anti-Static Sleeves',
                'subtitle': 'Zero transit breakage across air & surface couriers.',
                'link_url': '/shop/',
                'image_url': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=1200&q=80',
            },
            'bottom_right': {
                'eyebrow': 'Distribution Hubs',
                'title': 'Mumbai · Delhi · Bengaluru Warehouses',
                'subtitle': 'Same-day local runner & pan-India express air dispatch.',
                'link_url': '/about/',
                'image_url': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=1200&q=80',
            },
        },
        'concierge': {
            'enabled': True,
            'eyebrow': 'B2B Parts Desk',
            'title': 'Bulk Sourcing & Technician Support',
            'subtitle': 'Need hard-to-find motherboard ICs, bulk display trays, or GST proforma invoices? Message our dedicated parts specialists.',
            'badge_1': '2-Hour Wholesale Quote',
            'badge_2': 'GST Billing & E-Way Ready',
            'badge_3': 'Mumbai · Delhi · Bengaluru Hubs',
            'form_heading': 'Request Parts / Bulk Quote',
            'button_text': 'Submit Request',
        },
        'footer': {
            'enabled': True,
            'brand_name': 'FIXPARE',
            'tagline': 'Precision OEM & aftermarket smartphone parts supplied to repair shops nationwide.',
            'col1_heading': 'Parts & Grades',
            'col1_links': [
                {'label': 'OLED vs Incell Guide', 'url': '/faq/'},
                {'label': 'QC Testing Standards', 'url': '/about/'},
                {'label': 'Warranty & RMA Policy', 'url': '/faq/#warranty'},
            ],
            'col2_heading': 'Repair Shop Care',
            'col2_links': [
                {'label': 'DOA Replacement', 'url': '/faq/'},
                {'label': 'Track Dispatch', 'url': '/track/'},
                {'label': 'Wholesale Desk', 'url': '/contact/'},
            ],
            'newsletter_heading': 'Restock & Price Alerts',
            'newsletter_placeholder': 'tech@yourrepairshop.com',
            'newsletter_button': 'Subscribe',
            'newsletter_note': 'Weekly price drops and new flagship screen arrivals.',
        },
        'layout': {
            'section_order': [
                'hero',
                'carousel',
                'bento',
                'wrapped',
                'price_and_personalised',
                'trust_guarantees',
                'vault_atelier',
                'concierge',
            ],
            'section_gap': 32,
            'sections': {
                'hero': {'width_mode': 'full', 'max_width': 1440, 'min_height': 460, 'pad_y': 0, 'radius': 0},
                'carousel': {'width_mode': 'full', 'max_width': 1440, 'min_height': 340, 'pad_y': 0, 'radius': 12, 'columns': 3, 'flip_columns': False},
                'bento': {'width_mode': 'full', 'max_width': 1440, 'min_height': 480, 'pad_y': 0, 'radius': 12, 'flip_columns': False},
                'wrapped': {'width_mode': 'full', 'max_width': 1440, 'min_height': 0, 'pad_y': 32, 'radius': 12, 'columns': 6},
                'price_and_personalised': {'width_mode': 'full', 'max_width': 1440, 'min_height': 220, 'pad_y': 0, 'radius': 12, 'flip_columns': False},
                'trust_guarantees': {'width_mode': 'full', 'max_width': 1440, 'min_height': 0, 'pad_y': 16, 'radius': 12},
                'vault_atelier': {'width_mode': 'full', 'max_width': 1440, 'min_height': 360, 'pad_y': 0, 'radius': 12, 'flip_columns': False},
                'concierge': {'width_mode': 'full', 'max_width': 1440, 'min_height': 0, 'pad_y': 32, 'radius': 12, 'split': '5-7', 'flip_columns': False},
            },
            'element_styles': {},
            'card_styles': {},
        },
    }

    DEFAULT_SITE_SETTINGS = {
        'general': {
            'site_title': 'Fixpare',
            'site_tagline': 'B2B Phone Parts & Repair Shop Wholesale Supply',
            'site_logo_url': '',
            'site_logo_dark_url': '',
            'site_favicon_url': '',
            'site_logo_height_px': 36,
            'wordpress_address': 'https://www.fixpare.com',
            'site_address': 'https://www.fixpare.com',
            'admin_email': 'orders@fixpare.com',
            'anyone_can_register': True,
            'new_user_default_role': 'subscriber',
            'site_language': 'en-US',
            'timezone': 'Asia/Kolkata',
            'date_format': 'F j, Y',
            'date_format_custom': 'F j, Y',
            'time_format': 'g:i a',
            'time_format_custom': 'g:i a',
            'week_starts_on': 'Monday',
        },
        'writing': {
            'default_post_category': 'Uncategorized',
            'default_post_format': 'standard',
            'mail_server': 'mail.example.com',
            'mail_port': 110,
            'mail_login_name': '',
            'mail_password': '',
            'default_mail_category': 'Uncategorized',
            'update_services': 'http://rpc.pingomatic.com/',
        },
        'reading': {
            'homepage_displays': 'latest_posts',
            'homepage_page': 'Home',
            'posts_page': 'Journal',
            'posts_per_page': 10,
            'feeds_show_most_recent': 10,
            'feed_include': 'full_text',
            'discourage_search_engines': False,
        },
        'discussion': {
            'attempt_notify_blogs': True,
            'allow_link_notifications': True,
            'allow_comments_on_new_posts': True,
            'require_name_email': True,
            'require_login_to_comment': False,
            'auto_close_comments': False,
            'auto_close_days': 14,
            'show_comments_cookies_opt_in': True,
            'enable_threaded_comments': True,
            'threaded_depth': 5,
            'break_comments_into_pages': False,
            'comments_per_page': 50,
            'comments_page_display': 'last',
            'comments_order': 'asc',
            'email_on_comment': True,
            'email_on_moderation': True,
            'manual_approval_required': False,
            'prior_approved_auto_approve': True,
            'moderation_max_links': 2,
            'moderation_keys': '',
            'disallowed_keys': '',
            'show_avatars': True,
            'avatar_max_rating': 'G',
            'default_avatar': 'mystery',
        },
        'media': {
            'thumbnail_width': 150,
            'thumbnail_height': 150,
            'thumbnail_crop': True,
            'medium_max_width': 300,
            'medium_max_height': 300,
            'large_max_width': 1024,
            'large_max_height': 1024,
            'organize_uploads_by_month_year': True,
        },
        'permalinks': {
            'permalink_structure': 'post_name',
            'custom_structure': '/%postname%/',
            'category_base': '/category/',
            'tag_base': '/tag/',
        },
    }

    class Meta:
        verbose_name = "Storefront Theme Customize"
        verbose_name_plural = "Storefront Theme Customize"

    def __str__(self):
        return "Fixpare Storefront Theme & Hero Render Settings"

    @classmethod
    def get_solo(cls):
        try:
            obj, _ = cls.objects.get_or_create(pk=1)
            return obj
        except (ProgrammingError, OperationalError):
            try:
                ensure_core_migrated()
                obj, _ = cls.objects.get_or_create(pk=1)
                return obj
            except Exception:
                return cls()

    def hero_vignette_alpha(self):
        return f"{self.hero_vignette_strength / 100:.2f}"

    def get_hero_pin_on_scroll(self):
        saved = self.design_tokens_json or {}
        return bool(saved.get('hero_pin_on_scroll', False))

    def get_spotlight_bento(self):
        saved = (self.design_tokens_json or {}).get('spotlight_bento')
        merged = {}
        for slot in ('left', 'top_right', 'bottom_right'):
            base = dict(self.DEFAULT_SPOTLIGHT_BENTO[slot])
            if isinstance(saved, dict) and isinstance(saved.get(slot), dict):
                for k, v in saved[slot].items():
                    if v is not None and str(v).strip() != '':
                        base[k] = str(v).strip()
            merged[slot] = base

        def _int_val(key, lo, hi, default):
            if not isinstance(saved, dict):
                return default
            try:
                return max(lo, min(hi, int(saved.get(key, default))))
            except (TypeError, ValueError):
                return default

        height_px = _int_val('height_px', 400, 950, self.DEFAULT_SPOTLIGHT_BENTO['height_px'])
        gap_px = _int_val('gap_px', 8, 36, self.DEFAULT_SPOTLIGHT_BENTO['gap_px'])
        radius_px = _int_val('radius_px', 0, 32, self.DEFAULT_SPOTLIGHT_BENTO['radius_px'])
        scrim_strength = _int_val('scrim_strength', 0, 90, self.DEFAULT_SPOTLIGHT_BENTO['scrim_strength'])

        merged['enabled'] = bool(saved.get('enabled', True)) if isinstance(saved, dict) else True
        merged['height_px'] = height_px
        merged['gap_px'] = gap_px
        merged['right_card_height_px'] = max(180, (height_px - gap_px) // 2)
        merged['radius_px'] = radius_px
        merged['scrim_strength'] = scrim_strength
        merged['scrim_alpha'] = f"{scrim_strength / 100:.2f}"
        return merged

    def get_price_cards(self):
        saved = (self.design_tokens_json or {}).get('price_cards')
        base = {
            'enabled': bool(saved.get('enabled', True)) if isinstance(saved, dict) else True,
            'eyebrow': str((saved or {}).get('eyebrow') or self.DEFAULT_PRICE_CARDS['eyebrow']).strip(),
            'heading': str((saved or {}).get('heading') or self.DEFAULT_PRICE_CARDS['heading']).strip(),
            'cards': [],
        }
        saved_cards = saved.get('cards') if isinstance(saved, dict) and isinstance(saved.get('cards'), list) else []
        for idx, default_card in enumerate(self.DEFAULT_PRICE_CARDS['cards']):
            merged_card = dict(default_card)
            if idx < len(saved_cards) and isinstance(saved_cards[idx], dict):
                for k, v in saved_cards[idx].items():
                    if v is not None and str(v).strip() != '':
                        merged_card[k] = str(v).strip()
            base['cards'].append(merged_card)
        return base

    def get_personalised_section(self):
        saved = (self.design_tokens_json or {}).get('personalised_section')
        merged = dict(self.DEFAULT_PERSONALISED_SECTION)
        if isinstance(saved, dict):
            for k, v in saved.items():
                if k == 'enabled':
                    merged['enabled'] = bool(v)
                elif v is not None and str(v).strip() != '':
                    merged[k] = str(v).strip()
        return merged

    @classmethod
    def _merge_homepage_node(cls, default_val, saved_val, key_name=''):
        if isinstance(default_val, dict):
            result = {}
            saved_dict = saved_val if isinstance(saved_val, dict) else {}
            for k, dv in default_val.items():
                result[k] = cls._merge_homepage_node(dv, saved_dict.get(k), k)
            return result
        if isinstance(default_val, list):
            saved_list = saved_val if isinstance(saved_val, list) else []
            if key_name == 'slides' and default_val:
                if not saved_list:
                    return [cls._merge_homepage_node(dv, None, key_name) for dv in default_val]
                template = default_val[0]
                return [
                    cls._merge_homepage_node(template, sv, key_name)
                    for sv in saved_list[:10]
                    if isinstance(sv, dict)
                ] or [cls._merge_homepage_node(dv, None, key_name) for dv in default_val]
            merged_list = []
            for idx, dv in enumerate(default_val):
                sv = saved_list[idx] if idx < len(saved_list) else None
                merged_list.append(cls._merge_homepage_node(dv, sv, key_name))
            return merged_list
        if isinstance(default_val, bool):
            return bool(saved_val) if isinstance(saved_val, bool) else default_val
        if isinstance(default_val, int):
            if isinstance(saved_val, bool):
                return default_val
            try:
                return int(saved_val)
            except (TypeError, ValueError):
                return default_val
        if saved_val is None:
            return default_val
        text = str(saved_val).strip()
        if text == '' and ('image_url' in key_name or key_name in ('link_url', 'cta_url', 'url', 'source_mode')):
            return default_val
        return text

    @classmethod
    def merge_homepage_content(cls, saved_val):
        merged = cls._merge_homepage_node(cls.DEFAULT_HOMEPAGE_CONTENT, saved_val)
        hero = merged.get('hero') or {}
        saved_hero = saved_val.get('hero') if isinstance(saved_val, dict) and isinstance(saved_val.get('hero'), dict) else {}

        # Clamp slider playback settings
        try:
            interval = int(hero.get('autoplay_interval', 5))
        except (TypeError, ValueError):
            interval = 5
        hero['autoplay_interval'] = max(2, min(20, interval))
        if hero.get('transition_style') not in ('fade', 'slide'):
            hero['transition_style'] = 'fade'

        # Preserve legacy single-hero edits as Slide 1 if saved before slides existed
        slides = hero.get('slides') or []
        legacy_slide_keys = (
            'eyebrow', 'title', 'offer_badge', 'offer_highlight',
            'offer_subtitle', 'cta_text', 'cta_url', 'image_url',
        )
        if 'slides' not in saved_hero and slides and any(k in saved_hero for k in legacy_slide_keys):
            for k in legacy_slide_keys:
                if k in saved_hero:
                    slides[0][k] = hero[k]
        elif slides:
            # Mirror Slide 1 onto legacy top-level hero keys for backwards compatibility
            for k in legacy_slide_keys:
                hero[k] = slides[0].get(k, hero.get(k, ''))

        merged['hero'] = hero

        # Sanitize Elementor-style layout, section ordering, dimensions, and element_styles
        default_layout = cls.DEFAULT_HOMEPAGE_CONTENT['layout']
        default_order = list(default_layout['section_order'])
        saved_layout = saved_val.get('layout') if isinstance(saved_val, dict) and isinstance(saved_val.get('layout'), dict) else {}
        layout = merged.get('layout') or {}

        raw_order = saved_layout.get('section_order') if isinstance(saved_layout.get('section_order'), list) else layout.get('section_order', default_order)
        clean_order = []
        for k in raw_order:
            if k in default_order and k not in clean_order:
                clean_order.append(k)
        for k in default_order:
            if k not in clean_order:
                clean_order.append(k)
        layout['section_order'] = clean_order

        def _clamp(val, lo, hi, fallback):
            if isinstance(val, bool):
                return fallback
            try:
                return max(lo, min(hi, int(val)))
            except (TypeError, ValueError):
                return fallback

        layout['section_gap'] = _clamp(layout.get('section_gap'), 8, 96, default_layout['section_gap'])
        for dev in ('tablet', 'mobile'):
            gap_key = f'section_gap_{dev}'
            if gap_key in saved_layout and saved_layout.get(gap_key) not in (None, ''):
                layout[gap_key] = _clamp(saved_layout.get(gap_key), 8, 96, layout['section_gap'])
            else:
                layout.pop(gap_key, None)

        def _sanitize_section_overrides(raw_sec, sec_def):
            if not isinstance(raw_sec, dict):
                return {}
            out = {}
            if raw_sec.get('width_mode') in ('full', 'boxed'):
                out['width_mode'] = raw_sec['width_mode']
            if 'max_width' in raw_sec and raw_sec['max_width'] not in (None, ''):
                out['max_width'] = _clamp(raw_sec['max_width'], 320, 1680, sec_def['max_width'])
            if 'min_height' in raw_sec and raw_sec['min_height'] not in (None, ''):
                out['min_height'] = _clamp(raw_sec['min_height'], 0, 820, sec_def['min_height'])
            if raw_sec.get('height_unit') in ('px', 'vh'):
                out['height_unit'] = raw_sec['height_unit']
            if 'min_height_vh' in raw_sec and raw_sec['min_height_vh'] not in (None, ''):
                out['min_height_vh'] = _clamp(raw_sec['min_height_vh'], 0, 100, 50)
            if 'pad_y' in raw_sec and raw_sec['pad_y'] not in (None, ''):
                out['pad_y'] = _clamp(raw_sec['pad_y'], 0, 96, sec_def['pad_y'])
            if 'radius' in raw_sec and raw_sec['radius'] not in (None, ''):
                out['radius'] = _clamp(raw_sec['radius'], 0, 36, sec_def['radius'])
            if 'columns' in sec_def and 'columns' in raw_sec and raw_sec['columns'] not in (None, ''):
                allowed_cols = (2, 3, 4) if sec_def.get('_sec_key') == 'carousel' else (1, 2, 3, 4, 6)
                col_val = _clamp(raw_sec['columns'], min(allowed_cols), max(allowed_cols), sec_def['columns'])
                if col_val in allowed_cols:
                    out['columns'] = col_val
            if 'flip_columns' in sec_def and 'flip_columns' in raw_sec:
                out['flip_columns'] = bool(raw_sec.get('flip_columns', False))
            if 'split' in sec_def and raw_sec.get('split') in ('5-7', '6-6', '12-12'):
                out['split'] = raw_sec['split']
            return out

        sections_cfg = layout.get('sections') if isinstance(layout.get('sections'), dict) else {}
        saved_sections_cfg = saved_layout.get('sections') if isinstance(saved_layout.get('sections'), dict) else {}
        for sec_key, sec_def in default_layout['sections'].items():
            sc = sections_cfg.get(sec_key) if isinstance(sections_cfg.get(sec_key), dict) else dict(sec_def)
            saved_sc = saved_sections_cfg.get(sec_key) if isinstance(saved_sections_cfg.get(sec_key), dict) else {}
            if sc.get('width_mode') not in ('full', 'boxed'):
                sc['width_mode'] = sec_def['width_mode']
            sc['max_width'] = _clamp(sc.get('max_width'), 900, 1680, sec_def['max_width'])
            sc['min_height'] = _clamp(sc.get('min_height'), 0, 820, sec_def['min_height'])
            if saved_sc.get('height_unit') in ('px', 'vh'):
                sc['height_unit'] = saved_sc['height_unit']
            else:
                sc.pop('height_unit', None)
            if 'min_height_vh' in saved_sc and saved_sc.get('min_height_vh') not in (None, ''):
                sc['min_height_vh'] = _clamp(saved_sc.get('min_height_vh'), 0, 100, 50)
            else:
                sc.pop('min_height_vh', None)
            sc['pad_y'] = _clamp(sc.get('pad_y'), 0, 96, sec_def['pad_y'])
            sc['radius'] = _clamp(sc.get('radius'), 0, 36, sec_def['radius'])
            if 'columns' in sec_def:
                allowed_cols = (2, 3, 4) if sec_key == 'carousel' else (3, 4, 6)
                col_val = _clamp(sc.get('columns'), min(allowed_cols), max(allowed_cols), sec_def['columns'])
                sc['columns'] = col_val if col_val in allowed_cols else sec_def['columns']
            if 'flip_columns' in sec_def:
                sc['flip_columns'] = bool(sc.get('flip_columns', False))
            if 'split' in sec_def and sc.get('split') not in ('5-7', '6-6', '12-12'):
                sc['split'] = sec_def['split']

            raw_resp = saved_sc.get('responsive') if isinstance(saved_sc.get('responsive'), dict) else {}
            clean_resp = {}
            sec_def_with_key = dict(sec_def, _sec_key=sec_key)
            for dev in ('tablet', 'mobile'):
                dev_clean = _sanitize_section_overrides(raw_resp.get(dev), sec_def_with_key)
                if dev_clean:
                    clean_resp[dev] = dev_clean
            if clean_resp:
                sc['responsive'] = clean_resp
            else:
                sc.pop('responsive', None)
            sections_cfg[sec_key] = sc
        layout['sections'] = sections_cfg

        def _sanitize_element_style(st):
            if not isinstance(st, dict):
                return {}
            entry = {}
            if 'font_size' in st and st['font_size'] not in (None, ''):
                entry['font_size'] = _clamp(st['font_size'], 10, 96, 16)
            if st.get('text_align') in ('left', 'center', 'right'):
                entry['text_align'] = st['text_align']
            if 'pad_x' in st and st['pad_x'] not in (None, ''):
                entry['pad_x'] = _clamp(st['pad_x'], 0, 80, 24)
            if 'pad_y' in st and st['pad_y'] not in (None, ''):
                entry['pad_y'] = _clamp(st['pad_y'], 0, 64, 12)
            if 'radius' in st and st['radius'] not in (None, ''):
                entry['radius'] = _clamp(st['radius'], 0, 48, 4)
            return entry

        raw_el_styles = saved_layout.get('element_styles') if isinstance(saved_layout.get('element_styles'), dict) else {}
        clean_el_styles = {}
        for path_key, st in list(raw_el_styles.items())[:120]:
            if not isinstance(path_key, str) or not isinstance(st, dict) or not path_key.strip():
                continue
            entry = _sanitize_element_style(st)
            raw_el_resp = st.get('responsive') if isinstance(st.get('responsive'), dict) else {}
            clean_el_resp = {}
            for dev in ('tablet', 'mobile'):
                dev_st = _sanitize_element_style(raw_el_resp.get(dev))
                if dev_st:
                    clean_el_resp[dev] = dev_st
            if clean_el_resp:
                entry['responsive'] = clean_el_resp
            if entry:
                clean_el_styles[path_key[:120]] = entry
        layout['element_styles'] = clean_el_styles

        def _sanitize_card_style(cs):
            if not isinstance(cs, dict):
                return {}
            c_entry = {}
            if 'width_pct' in cs and cs['width_pct'] not in (None, ''):
                c_entry['width_pct'] = _clamp(cs['width_pct'], 25, 100, 100)
            if 'split_pct' in cs and cs['split_pct'] not in (None, ''):
                c_entry['split_pct'] = _clamp(cs['split_pct'], 25, 75, 50)
            if 'col_span' in cs and cs['col_span'] not in (None, ''):
                c_entry['col_span'] = _clamp(cs['col_span'], 2, 12, 6)
            if 'height' in cs and cs['height'] not in (None, ''):
                c_entry['height'] = _clamp(cs['height'], 0, 900, 0)
            if cs.get('height_unit') in ('px', 'vh'):
                c_entry['height_unit'] = cs['height_unit']
            if 'height_vh' in cs and cs['height_vh'] not in (None, ''):
                c_entry['height_vh'] = _clamp(cs['height_vh'], 0, 100, 45)
            if 'pad' in cs and cs['pad'] not in (None, ''):
                c_entry['pad'] = _clamp(cs['pad'], 0, 64, 24)
            if 'radius' in cs and cs['radius'] not in (None, ''):
                c_entry['radius'] = _clamp(cs['radius'], 0, 48, 12)
            return c_entry

        raw_card_styles = saved_layout.get('card_styles') if isinstance(saved_layout.get('card_styles'), dict) else {}
        clean_card_styles = {}
        for card_key, cs in list(raw_card_styles.items())[:80]:
            if not isinstance(card_key, str) or not isinstance(cs, dict) or not re.match(r'^[a-zA-Z0-9_.\-]+$', card_key):
                continue
            c_entry = _sanitize_card_style(cs)
            raw_cs_resp = cs.get('responsive') if isinstance(cs.get('responsive'), dict) else {}
            clean_cs_resp = {}
            for dev in ('tablet', 'mobile'):
                dev_cs = _sanitize_card_style(raw_cs_resp.get(dev))
                if dev_cs:
                    clean_cs_resp[dev] = dev_cs
            if clean_cs_resp:
                c_entry['responsive'] = clean_cs_resp
            if c_entry:
                clean_card_styles[card_key[:100]] = c_entry
        layout['card_styles'] = clean_card_styles

        merged['layout'] = layout
        return merged

    def get_homepage_content(self):
        saved = (self.design_tokens_json or {}).get('homepage_content')
        return self.merge_homepage_content(saved)

    @classmethod
    def merge_site_settings(cls, saved_val):
        """Merge persisted site settings with strict defaults, enums, and bounds."""
        saved = saved_val if isinstance(saved_val, dict) else {}
        merged = {}
        for section, defaults in cls.DEFAULT_SITE_SETTINGS.items():
            sec_saved = saved.get(section) if isinstance(saved.get(section), dict) else {}
            sec_out = {}
            for key, dv in defaults.items():
                sv = sec_saved.get(key, dv)
                if isinstance(dv, bool):
                    if isinstance(sv, bool):
                        sec_out[key] = sv
                    elif isinstance(sv, str):
                        sec_out[key] = sv.strip().lower() in ('1', 'true', 'yes', 'on')
                    else:
                        sec_out[key] = dv
                elif isinstance(dv, int):
                    if isinstance(sv, bool):
                        sec_out[key] = dv
                    else:
                        try:
                            sec_out[key] = int(sv)
                        except (TypeError, ValueError):
                            sec_out[key] = dv
                else:
                    sec_out[key] = dv if sv is None else str(sv).strip()[:2000]
            merged[section] = sec_out

        def _clamp(val, lo, hi, fallback):
            return max(lo, min(hi, val if isinstance(val, int) else fallback))

        # Enum & range sanitization
        def _sanitize_brand_url(val):
            raw = str(val or '').strip()
            if not raw:
                return ''
            lower = raw.lower()
            if lower.startswith(('http://', 'https://')) or (raw.startswith('/') and not raw.startswith('//')):
                return raw[:1000]
            return ''

        g = merged['general']
        g['site_logo_url'] = _sanitize_brand_url(g.get('site_logo_url'))
        g['site_logo_dark_url'] = _sanitize_brand_url(g.get('site_logo_dark_url'))
        g['site_favicon_url'] = _sanitize_brand_url(g.get('site_favicon_url'))
        g['site_logo_height_px'] = _clamp(g.get('site_logo_height_px'), 16, 96, 36)
        if g['new_user_default_role'] not in ('subscriber', 'contributor', 'author', 'editor', 'administrator'):
            g['new_user_default_role'] = 'subscriber'
        if not g['site_title']:
            g['site_title'] = cls.DEFAULT_SITE_SETTINGS['general']['site_title']
        if g['week_starts_on'] not in ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'):
            g['week_starts_on'] = 'Monday'

        w = merged['writing']
        if w['default_post_format'] not in ('standard', 'aside', 'chat', 'gallery', 'link', 'image', 'quote', 'status', 'video', 'audio'):
            w['default_post_format'] = 'standard'
        w['mail_port'] = _clamp(w['mail_port'], 1, 65535, 110)

        r = merged['reading']
        if r['homepage_displays'] not in ('latest_posts', 'static_page'):
            r['homepage_displays'] = 'latest_posts'
        r['posts_per_page'] = _clamp(r['posts_per_page'], 1, 100, 10)
        r['feeds_show_most_recent'] = _clamp(r['feeds_show_most_recent'], 1, 100, 10)
        if r['feed_include'] not in ('full_text', 'excerpt'):
            r['feed_include'] = 'full_text'

        d = merged['discussion']
        d['auto_close_days'] = _clamp(d['auto_close_days'], 1, 3650, 14)
        d['threaded_depth'] = _clamp(d['threaded_depth'], 2, 10, 5)
        d['comments_per_page'] = _clamp(d['comments_per_page'], 1, 500, 50)
        if d['comments_page_display'] not in ('last', 'first'):
            d['comments_page_display'] = 'last'
        if d['comments_order'] not in ('asc', 'desc'):
            d['comments_order'] = 'asc'
        d['moderation_max_links'] = _clamp(d['moderation_max_links'], 0, 100, 2)
        if d['avatar_max_rating'] not in ('G', 'PG', 'R', 'X'):
            d['avatar_max_rating'] = 'G'
        if d['default_avatar'] not in ('mystery', 'blank', 'gravatar_default', 'identicon', 'wavatar', 'monsterid', 'retro', 'robohash'):
            d['default_avatar'] = 'mystery'

        m = merged['media']
        m['thumbnail_width'] = _clamp(m['thumbnail_width'], 0, 4000, 150)
        m['thumbnail_height'] = _clamp(m['thumbnail_height'], 0, 4000, 150)
        m['medium_max_width'] = _clamp(m['medium_max_width'], 0, 6000, 300)
        m['medium_max_height'] = _clamp(m['medium_max_height'], 0, 6000, 300)
        m['large_max_width'] = _clamp(m['large_max_width'], 0, 8000, 1024)
        m['large_max_height'] = _clamp(m['large_max_height'], 0, 8000, 1024)

        p = merged['permalinks']
        if p['permalink_structure'] not in ('plain', 'day_and_name', 'month_and_name', 'numeric', 'post_name', 'custom'):
            p['permalink_structure'] = 'post_name'
        if not p['custom_structure']:
            p['custom_structure'] = '/%postname%/'

        return merged

    def get_site_settings(self):
        saved = (self.design_tokens_json or {}).get('site_settings')
        return self.merge_site_settings(saved)

    def to_dict(self):
        tokens = dict(self.design_tokens_json or {})
        tokens.pop('spotlight_bento', None)
        tokens.pop('hero_pin_on_scroll', None)
        tokens.pop('price_cards', None)
        tokens.pop('personalised_section', None)
        tokens.pop('homepage_content', None)
        tokens.pop('site_settings', None)
        return {
            'hero_video_enabled': self.hero_video_enabled,
            'hero_video_mode': self.hero_video_mode,
            'hero_video_url': self.hero_video_url,
            'hero_video_webm_url': self.hero_video_webm_url,
            'hero_poster_url': self.hero_poster_url,
            'hero_scroll_height_vh': self.hero_scroll_height_vh,
            'hero_scrub_smoothing': self.hero_scrub_smoothing,
            'hero_video_opacity': self.hero_video_opacity,
            'hero_vignette_strength': self.hero_vignette_strength,
            'hero_vignette_alpha': f"{self.hero_vignette_strength / 100:.2f}",
            'hero_fade_overlay_on_scroll': self.hero_fade_overlay_on_scroll,
            'hero_overlay_fade_start': self.hero_overlay_fade_start,
            'hero_show_scroll_cue': self.hero_show_scroll_cue,
            'hero_show_progress_bar': self.hero_show_progress_bar,
            'hero_pin_on_scroll': self.get_hero_pin_on_scroll(),
            'hero_badge_text': self.hero_badge_text,
            'hero_title_line1': self.hero_title_line1,
            'hero_title_line2': self.hero_title_line2,
            'hero_subtitle': self.hero_subtitle,
            'hero_primary_cta_text': self.hero_primary_cta_text,
            'hero_secondary_cta_text': self.hero_secondary_cta_text,
            'spotlight_bento': self.get_spotlight_bento(),
            'price_cards': self.get_price_cards(),
            'personalised_section': self.get_personalised_section(),
            'homepage_content': self.get_homepage_content(),
            'site_settings': self.get_site_settings(),
            'design_tokens': tokens,
        }
