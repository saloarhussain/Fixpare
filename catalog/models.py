from django.db import models, OperationalError, ProgrammingError
from django.utils.text import slugify
from django.urls import reverse
from django.conf import settings
from decimal import Decimal
import json
from urllib.parse import urlparse, parse_qs


DEFAULT_PRODUCT_IMAGE_URL = (
    "https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=1000&q=80"
)


def optimize_image_url(url, width=600):
    """Return a width-constrained CDN image URL for Shopify/Unsplash thumbnails."""
    if not url or not isinstance(url, str):
        return url
    trimmed = url.strip()
    lower = trimmed.lower()
    if 'cdn.shopify.com' in lower or '/cdn/shop/' in lower:
        parsed = urlparse(trimmed)
        params = parse_qs(parsed.query, keep_blank_values=True)
        if 'width' not in params:
            sep = '&' if parsed.query else '?'
            return f"{trimmed}{sep}width={int(width)}"
    elif 'images.unsplash.com' in lower and 'w=' not in lower:
        sep = '&' if '?' in trimmed else '?'
        return f"{trimmed}{sep}w={int(width)}"
    return trimmed


def ensure_catalog_migrated():
    """Ensure catalog migrations are applied (needed on Vercel where build skips migrate)."""
    from django.db import connection
    from django.core.management import call_command

    if getattr(connection, 'needs_rollback', False):
        connection.rollback()
    call_command('migrate', 'catalog', verbosity=0, interactive=False)


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    image_url = models.CharField(max_length=500, blank=True)
    meta_title = models.CharField(max_length=150, blank=True)
    meta_description = models.CharField(max_length=255, blank=True)
    is_featured = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ['order', 'name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        if not self.meta_title:
            self.meta_title = f"{self.name} | Wholesale Phone Parts - Fixpare"
        if not self.meta_description:
            self.meta_description = f"Source tested {self.name.lower()} at wholesale B2B pricing from Fixpare. Same-day dispatch and 6-month DOA warranty for mobile repair shops."
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('catalog:category_products', kwargs={'category_slug': self.slug})

    def __str__(self):
        return self.name


class CategoryThumbnail(models.Model):
    """Stores uploaded category thumbnail image bytes in DB for serverless/Vercel persistence."""

    category = models.OneToOneField(Category, on_delete=models.CASCADE, related_name='thumbnail_asset')
    content_type = models.CharField(max_length=80, default='image/webp')
    data = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Thumbnail for {self.category.name}"


class Material(models.Model):
    """Represents Part Quality Grades (e.g., Original Service Pack, OEM Pulled, Soft OLED, Incell LCD)."""
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    badge_label = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = "Quality Grade"
        verbose_name_plural = "Quality Grades"
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        if not self.badge_label:
            self.badge_label = self.name
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Collection(models.Model):
    """Represents Device Brands / Series (e.g., Apple iPhone, Samsung Galaxy, Google Pixel, OnePlus)."""
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    subtitle = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    banner_image = models.URLField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Device Brand"
        verbose_name_plural = "Device Brands"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    STYLE_CHOICES = [
        ('display', 'Display & Digitizer Assembly'),
        ('battery', 'Battery & Power Cell'),
        ('charging', 'Charging Port & Flex Module'),
        ('camera', 'Camera & Sensor Module'),
        ('housing', 'Back Glass & Chassis'),
        ('tools', 'Micro-Soldering & Bench Tools'),
    ]

    SIZE_CATEGORY_CHOICES = [
        ('pack', 'Wholesale Pack Sizes (1 pc / 5 pcs / 10 pcs / 25 pcs)'),
        ('iphone', 'iPhone Model Variants'),
        ('samsung', 'Samsung Galaxy Variants'),
        ('android', 'OnePlus / Pixel / Xiaomi Variants'),
        ('universal', 'Universal Workshop Fit'),
        ('custom', 'Custom Compatibility / Variant List'),
    ]

    title = models.CharField(max_length=220)
    slug = models.SlugField(max_length=240, unique=True, blank=True)
    subtitle = models.CharField(max_length=255, blank=True, help_text="e.g., Genuine Service Pack • 120Hz LTPO ProMotion OLED")
    sku = models.CharField(max_length=60, unique=True)

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='products')
    collection = models.ForeignKey(Collection, on_delete=models.SET_NULL, null=True, blank=True, related_name='products', verbose_name="Device Brand")
    materials = models.ManyToManyField(Material, related_name='products', blank=True, verbose_name="Quality Grades")
    style = models.CharField(max_length=30, choices=STYLE_CHOICES, default='display', verbose_name="Component Type")

    # Pricing (USD base converted to INR in UI; wholesale discount for bulk packs)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    compare_at_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    wholesale_min_qty = models.PositiveIntegerField(default=5, help_text="Minimum units for bulk repair shop tier pricing")
    wholesale_discount_pct = models.PositiveIntegerField(default=12, help_text="Percentage discount for bulk orders")

    # Stock & Merchandising
    inventory = models.PositiveIntegerField(default=50)
    is_available = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False)
    is_bestseller = models.BooleanField(default=False)
    is_new_arrival = models.BooleanField(default=False)

    # Component Technical Specifications
    karat_metal = models.CharField(max_length=120, default='Original Service Pack', verbose_name="Primary Quality Grade")
    available_metals = models.CharField(
        max_length=400,
        blank=True,
        default='Original Service Pack, OEM Pulled Grade A+',
        verbose_name="Available Quality Grades",
        help_text="Comma-separated quality grades available to repair technicians."
    )
    gemstone = models.CharField(max_length=150, blank=True, default='ESD Tested • True Tone Ready', verbose_name="IC / Technical Spec")
    carat_weight = models.CharField(max_length=60, blank=True, default='6 Months DOA Warranty', verbose_name="Warranty Coverage")

    # Compatibility & Pack Options
    size_category = models.CharField(
        max_length=30,
        choices=SIZE_CATEGORY_CHOICES,
        default='pack',
        blank=True,
        help_text="Select pack/variant structure for this phone part."
    )
    available_sizes = models.TextField(
        blank=True,
        verbose_name="Pack / Model Variants",
        help_text="Custom pack sizes or compatible variants (comma or newline separated). Leave blank for default wholesale pack tiers."
    )
    chain_length_or_size = models.CharField(max_length=100, blank=True, default='', verbose_name="Model Compatibility")
    dimensions = models.CharField(max_length=100, blank=True, default='', verbose_name="Connector / Package Spec")
    certification = models.CharField(max_length=120, default='Fixpare 100% Bench-Tested & ESD Certified')

    # Descriptions
    description = models.TextField()
    craftsmanship_details = models.TextField(
        blank=True,
        default="Every unit undergoes multi-point fixture testing for touch response, brightness uniformity, dead pixels, and flex connector continuity before ESD anti-static sealing."
    )
    care_instructions = models.TextField(
        blank=True,
        default="Test display/flex assembly on motherboard before peeling protective film or applying frame adhesive. Ground workspace using an ESD wrist strap. 6-month DOA replacement warranty applies to untested-installed parts without physical or liquid damage."
    )

    # SEO & Organic Growth
    meta_title = models.CharField(max_length=140, blank=True)
    meta_description = models.CharField(max_length=260, blank=True)
    meta_keywords = models.CharField(max_length=255, blank=True, default="phone parts, mobile replacement screen, iphone oled, repair shop wholesale, phone battery, charging flex, fixpare")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_featured', '-created_at']

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.title) or 'phone-part'
            slug = base_slug
            counter = 1
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        elif Product.objects.filter(slug=self.slug).exclude(pk=self.pk).exists():
            base_slug = self.slug
            counter = 1
            while Product.objects.filter(slug=f"{base_slug}-{counter}").exclude(pk=self.pk).exists():
                counter += 1
            self.slug = f"{base_slug}-{counter}"

        if not self.sku:
            import random
            base_sku = f"FXP-PRT-{random.randint(100, 999)}"
            sku = base_sku
            counter = 1
            while Product.objects.filter(sku=sku).exclude(pk=self.pk).exists():
                sku = f"{base_sku}-{counter}"
                counter += 1
            self.sku = sku
        elif Product.objects.filter(sku=self.sku).exclude(pk=self.pk).exists():
            base_sku = self.sku
            counter = 1
            while Product.objects.filter(sku=f"{base_sku}-{counter}").exclude(pk=self.pk).exists():
                counter += 1
            self.sku = f"{base_sku}-{counter}"

        if not self.meta_title:
            self.meta_title = f"{self.title} | Fixpare B2B Phone Parts"
        if not self.meta_description:
            self.meta_description = f"Wholesale {self.title} ({self.karat_metal}). Tested & stocked at Fixpare for mobile repair shops with same-day dispatch."

        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('catalog:product_detail', kwargs={'slug': self.slug})

    @property
    def wholesale_unit_price(self):
        pct = Decimal(str(self.wholesale_discount_pct or 0))
        return round(self.price * (Decimal('1.00') - (pct / Decimal('100.00'))), 2)

    @property
    def wholesale_unit_price_inr_num(self):
        return int(round(float(self.wholesale_unit_price or 0) * 83.1527))

    @property
    def wholesale_unit_price_inr_display(self):
        from core.telemetry import format_indian_number
        return format_indian_number(self.wholesale_unit_price_inr_num)

    @property
    def price_inr_num(self):
        return int(round(float(self.price or 0) * 83.1527))

    @property
    def price_inr_display(self):
        from core.telemetry import format_indian_number
        return format_indian_number(self.price_inr_num)

    @property
    def compare_at_price_inr_num(self):
        if not self.compare_at_price:
            return 0
        return int(round(float(self.compare_at_price) * 83.1527))

    @property
    def compare_at_price_inr_display(self):
        from core.telemetry import format_indian_number
        return format_indian_number(self.compare_at_price_inr_num)

    @property
    def metal_options(self):
        """Returns list of quality grades available for this phone part."""
        if self.available_metals:
            options = [m.strip() for m in self.available_metals.split(',') if m.strip()]
            if options:
                return options
        default_grades = []
        if self.karat_metal:
            default_grades.append(self.karat_metal)
        for m in ['Original Service Pack', 'OEM Pulled Grade A+']:
            if m not in default_grades:
                default_grades.append(m)
        return default_grades

    @property
    def size_options(self):
        """Returns list of pack sizes / compatible variants for dropdown selection."""
        if self.available_sizes:
            custom_list = []
            for line in self.available_sizes.replace('\n', ',').split(','):
                val = line.strip()
                if val:
                    custom_list.append(val)
            if custom_list:
                return custom_list

        return [
            'Single Unit (1 pc)',
            f'Shop Pack ({self.wholesale_min_qty} pcs — {self.wholesale_discount_pct}% Off)',
            'Bulk Tray (10 pcs — Priority Dispatch)',
            'Master Box (25 pcs — Distributor Rate)',
        ]

    @property
    def discount_percent(self):
        if self.compare_at_price and self.compare_at_price > self.price:
            diff = self.compare_at_price - self.price
            return int((diff / self.compare_at_price) * 100)
        return 0

    def _ordered_images(self):
        """Return ordered ProductImage list using self.images.all() so prefetch_related is honored."""
        cached = getattr(self, '_cached_ordered_images', None)
        if cached is None:
            imgs = list(self.images.all())
            imgs.sort(key=lambda img: (not img.is_primary, img.order, img.id or 0))
            cached = imgs
            self._cached_ordered_images = cached
        return cached

    @property
    def primary_image(self):
        for img in self._ordered_images():
            if img.image_url:
                return img.image_url
        return DEFAULT_PRODUCT_IMAGE_URL

    @property
    def secondary_image(self):
        imgs = self._ordered_images()
        for img in imgs:
            if not img.is_primary and img.image_url:
                return img.image_url
        urls = [img.image_url for img in imgs if img.image_url]
        if len(urls) > 1:
            return urls[1]
        return self.primary_image

    @property
    def image_list(self):
        urls = [img.image_url for img in self._ordered_images() if img.image_url]
        if not urls:
            urls.append(self.primary_image)
        return urls

    @property
    def images_json(self):
        return json.dumps(self.image_list)

    @property
    def card_primary_image(self):
        return optimize_image_url(self.primary_image, width=600)

    @property
    def card_secondary_image(self):
        return optimize_image_url(self.secondary_image, width=600)

    @property
    def card_images_json(self):
        return json.dumps([optimize_image_url(u, width=600) for u in self.image_list])

    @property
    def average_rating(self):
        cached_reviews = getattr(self, '_cached_approved_reviews', None)
        if cached_reviews is not None:
            if not cached_reviews:
                return 4.9
            return round(sum(r.rating for r in cached_reviews) / len(cached_reviews), 1)
        approved = self.reviews.filter(is_approved=True)
        if approved.exists():
            avg = approved.aggregate(models.Avg('rating'))['rating__avg']
            return round(avg, 1)
        return 4.9

    @property
    def review_count(self):
        cached_reviews = getattr(self, '_cached_approved_reviews', None)
        if cached_reviews is not None:
            return len(cached_reviews)
        return self.reviews.filter(is_approved=True).count()

    def __str__(self):
        return self.title


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='images')
    image_url = models.TextField(blank=True, default='')
    alt_text = models.CharField(max_length=200, blank=True)
    is_primary = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-is_primary', 'order']

    def __str__(self):
        return f"Image for {self.product.title} (Order: {self.order})"


class ProductReview(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='reviews')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    author_name = models.CharField(max_length=120)
    rating = models.PositiveSmallIntegerField(default=5)
    title = models.CharField(max_length=150)
    comment = models.TextField()
    is_verified_buyer = models.BooleanField(default=True)
    is_approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.rating}★ by {self.author_name} on {self.product.title}"


class WarehouseStock(models.Model):
    """Per-warehouse inventory allocation and ESD bin location for a phone part SKU."""

    warehouse = models.ForeignKey('core.Warehouse', on_delete=models.CASCADE, related_name='stock_items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='warehouse_stocks')
    quantity = models.PositiveIntegerField(default=0)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    bin_location = models.CharField(
        max_length=60,
        blank=True,
        help_text="Rack / ESD bin code (e.g. RACK-A2-04)",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('warehouse', 'product')
        ordering = ['warehouse__display_order', 'product__title']
        verbose_name = "Warehouse Stock"
        verbose_name_plural = "Warehouse Stock"

    @property
    def is_low_stock(self):
        return self.quantity <= self.low_stock_threshold

    def __str__(self):
        return f"{self.warehouse.code} · {self.product.sku}: {self.quantity} pcs"


class ScrapeCacheBatch(models.Model):
    """Persistent server-side cache of scraped collection batches for offline import across sessions."""

    normalized_url = models.CharField(max_length=500, db_index=True)
    source_url = models.CharField(max_length=500)
    collection_title = models.CharField(max_length=255, blank=True, default='')
    per_page = models.PositiveIntegerField(default=250)
    scraped_pages = models.JSONField(default=list)
    pages_label = models.CharField(max_length=80, blank=True, default='')
    total_link_pages = models.PositiveIntegerField(null=True, blank=True)
    total_link_products = models.PositiveIntegerField(null=True, blank=True)
    items_count = models.PositiveIntegerField(default=0)
    variants_count = models.PositiveIntegerField(default=0)
    first_product_title = models.CharField(max_length=255, blank=True, default='')
    first_product_image = models.TextField(blank=True, default='')
    first_product_price = models.FloatField(default=0.0)
    currency = models.CharField(max_length=10, default='INR')
    is_imported = models.BooleanField(default=False)
    imported_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-id']
        verbose_name = "Scrape Cache Batch"
        verbose_name_plural = "Scrape Cache Batches"

    def __str__(self):
        label = f"Pg {self.pages_label}" if self.pages_label else "Batch"
        return f"{self.collection_title or self.normalized_url} ({label} • {self.items_count} items)"


class ScrapeCacheChunk(models.Model):
    """Chunked JSON storage (<=100 products per chunk) to stay safely under serverless payload limits."""

    batch = models.ForeignKey(ScrapeCacheBatch, on_delete=models.CASCADE, related_name='chunks')
    chunk_index = models.PositiveIntegerField(default=0)
    items = models.JSONField(default=list)

    class Meta:
        ordering = ['chunk_index']
        unique_together = ('batch', 'chunk_index')

    def __str__(self):
        return f"Batch #{self.batch_id} chunk {self.chunk_index}"
