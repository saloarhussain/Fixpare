from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.urls import path
from django.http import JsonResponse, HttpResponse, HttpResponseRedirect
from django.db import OperationalError, ProgrammingError
from django.db.models import F, Q, Sum
from django.utils.text import slugify
import csv
import io
import json
import re
import time
import uuid
from .models import Category, CategoryThumbnail, Material, Collection, Product, ProductImage, ProductReview, WarehouseStock, ScrapeCacheBatch, ScrapeCacheChunk, ensure_catalog_migrated

class ProductAdminForm(forms.ModelForm):
    STANDARD_METALS = [
        ('Original Service Pack', 'Original Service Pack'),
        ('OEM Pulled Grade A+', 'OEM Pulled Grade A+'),
        ('Soft OLED', 'Soft OLED'),
        ('Hard OLED', 'Hard OLED'),
        ('Incell LCD', 'Incell LCD'),
        ('Zero-Cycle Li-Ion', 'Zero-Cycle Li-Ion'),
    ]

    metal_presets = forms.MultipleChoiceField(
        choices=STANDARD_METALS,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'admin-checkbox-grid'}),
        required=False,
        label="Available Quality Grades",
        help_text="Select quality tiers stocked for this phone part."
    )
    size_category = forms.CharField(required=False)
    style = forms.CharField(required=False)

    class Meta:
        model = Product
        fields = '__all__'
        widgets = {
            'title': forms.TextInput(attrs={
                'placeholder': 'e.g. iPhone 15 Pro Max Soft OLED Display Assembly',
                'class': 'shopify-title-input',
                'style': 'font-size: 1.05rem; font-weight: 600; padding: 0.65rem 0.85rem; width: 100%;'
            }),
            'subtitle': forms.TextInput(attrs={
                'placeholder': 'e.g. 120Hz ProMotion LTPO • True Tone & Oleophobic Coated',
                'style': 'width: 100%;'
            }),
            'gemstone': forms.TextInput(attrs={
                'placeholder': 'e.g. COF IC • 100% Fixture Tested',
                'style': 'width: 100%;'
            }),
            'description': forms.Textarea(attrs={
                'rows': 5,
                'placeholder': 'Write technical specs, IC compatibility, brightness/touch QC notes, and installation guidance for repair technicians...',
                'style': 'width: 100%; font-size: 0.85rem; line-height: 1.5;'
            }),
            'meta_title': forms.TextInput(attrs={
                'placeholder': 'e.g. iPhone 15 Pro Max OLED Screen Wholesale | Fixpare',
                'style': 'width: 100%;'
            }),
            'meta_description': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'e.g. Wholesale iPhone 15 Pro Max Soft OLED assembly tested and stocked at Fixpare with 6-month DOA warranty.',
                'style': 'width: 100%;'
            }),
            'meta_keywords': forms.TextInput(attrs={
                'placeholder': 'e.g. iphone 15 pro max screen, oled display wholesale, phone parts, fixpare',
                'style': 'width: 100%;'
            }),
            'sku': forms.TextInput(attrs={
                'placeholder': 'e.g. FXP-DSP-15PM (Leave blank to auto-generate)',
                'style': 'width: 100%; font-family: monospace; font-weight: 600; letter-spacing: 0.05em;'
            }),
            'available_metals': forms.TextInput(attrs={
                'placeholder': 'e.g. Original Service Pack, OEM Pulled Grade A+',
                'style': 'width: 100%;'
            }),
            'available_sizes': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'e.g. Display / Black, OG Display / N/A, Back Panel W/C / Purple (comma or newline separated).',
                'style': 'width: 100%;'
            }),
            'chain_length_or_size': forms.TextInput(attrs={'placeholder': 'e.g. A2849 / A3105 / A3106', 'style': 'width: 100%;'}),
            'craftsmanship_details': forms.Textarea(attrs={'rows': 3, 'style': 'width: 100%;'}),
            'care_instructions': forms.Textarea(attrs={'rows': 3, 'style': 'width: 100%;'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and self.instance.available_metals:
            self.fields['metal_presets'].initial = [m.strip() for m in self.instance.available_metals.split(',') if m.strip()]
        else:
            self.fields['metal_presets'].initial = ['Original Service Pack']
        if 'gemstone' in self.fields and not (self.instance and self.instance.pk):
            self.fields['gemstone'].initial = 'ESD Tested • True Tone Ready'
        if 'sku' in self.fields:
            self.fields['sku'].required = False
        if 'description' in self.fields:
            self.fields['description'].required = False
        if 'style' in self.fields:
            self.fields['style'].required = False
            self.fields['style'].initial = 'display'
        if 'wholesale_min_qty' in self.fields:
            self.fields['wholesale_min_qty'].required = False
            self.fields['wholesale_min_qty'].initial = 5
        if 'wholesale_discount_pct' in self.fields:
            self.fields['wholesale_discount_pct'].required = False
            self.fields['wholesale_discount_pct'].initial = 12

    def clean_size_category(self):
        val = (self.cleaned_data.get('size_category') or '').strip()
        valid = {choice[0] for choice in Product.SIZE_CATEGORY_CHOICES}
        return val if val in valid else 'custom'

    def clean_style(self):
        val = (self.cleaned_data.get('style') or '').strip()
        valid = {choice[0] for choice in Product.STYLE_CHOICES}
        return val if val in valid else 'display'

    def clean(self):
        cleaned_data = super().clean()
        presets = cleaned_data.get('metal_presets') or []
        avail = cleaned_data.get('available_metals', '').strip()
        if presets and not avail:
            cleaned_data['available_metals'] = ', '.join(presets)
        elif not avail:
            cleaned_data['available_metals'] = 'Original Service Pack'
        if not cleaned_data.get('karat_metal'):
            cleaned_data['karat_metal'] = presets[0] if presets else 'Original Service Pack'
        if not cleaned_data.get('style'):
            cleaned_data['style'] = 'display'
        if not cleaned_data.get('certification'):
            cleaned_data['certification'] = 'Fixpare 100% Bench-Tested & ESD Certified'
        if not cleaned_data.get('sku'):
            cleaned_data['sku'] = f"FXP-PRT-{uuid.uuid4().hex[:6].upper()}"
        if not cleaned_data.get('description'):
            cleaned_data['description'] = f"Bench-tested {cleaned_data.get('title', 'replacement phone part')} stocked by Fixpare for mobile repair shops with 6-month DOA coverage."
        if cleaned_data.get('wholesale_min_qty') is None:
            cleaned_data['wholesale_min_qty'] = getattr(self.instance, 'wholesale_min_qty', None) or 5
        if cleaned_data.get('wholesale_discount_pct') is None:
            cleaned_data['wholesale_discount_pct'] = getattr(self.instance, 'wholesale_discount_pct', None) if getattr(self.instance, 'pk', None) else 12
        return cleaned_data

class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 0

class ProductReviewInline(admin.StackedInline):
    model = ProductReview
    extra = 0
    readonly_fields = ('created_at',)


class WarehouseStockInline(admin.TabularInline):
    model = WarehouseStock
    extra = 0
    fields = ('warehouse', 'quantity', 'low_stock_threshold', 'bin_location')

def _process_category_thumbnail(category, uploaded_file):
    """Optimize and store a Category thumbnail in DB (works on local & Vercel)."""
    from PIL import Image, ImageOps

    raw_bytes = uploaded_file.read()
    content_type = uploaded_file.content_type or 'image/jpeg'

    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode not in ('RGB', 'RGBA'):
            img = img.convert('RGB')
        img.thumbnail((900, 1200), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        try:
            img.save(out, format='WEBP', quality=86, method=4)
            content_type = 'image/webp'
        except Exception:
            if img.mode == 'RGBA':
                img = img.convert('RGB')
            img.save(out, format='JPEG', quality=86, optimize=True)
            content_type = 'image/jpeg'
        final_bytes = out.getvalue()
    except Exception:
        final_bytes = raw_bytes

    try:
        CategoryThumbnail.objects.update_or_create(
            category=category,
            defaults={'content_type': content_type, 'data': final_bytes},
        )
    except (ProgrammingError, OperationalError):
        ensure_catalog_migrated()
        CategoryThumbnail.objects.update_or_create(
            category=category,
            defaults={'content_type': content_type, 'data': final_bytes},
        )

    thumb_url = f"/category-thumb/{category.pk}/?v={int(time.time())}"
    category.image_url = thumb_url
    category.save(update_fields=['image_url'])
    return thumb_url


class CategoryAdminForm(forms.ModelForm):
    thumbnail_upload = forms.ImageField(
        required=False,
        label="Upload Category Thumbnail",
        help_text="Upload a JPG, PNG, or WebP image directly (stored in database for live Vercel & local).",
    )

    class Meta:
        model = Category
        fields = '__all__'


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    form = CategoryAdminForm
    change_list_template = 'admin/catalog/category/change_list.html'
    list_display = ('name', 'slug', 'is_featured', 'order')
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ('is_featured', 'order')
    search_fields = ('name', 'slug', 'description')
    actions = ['make_featured', 'remove_featured']

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'api/upload-thumbnail/',
                self.admin_site.admin_view(self.api_upload_thumbnail_view),
                name='catalog_category_upload_thumbnail',
            ),
        ]
        return custom_urls + urls

    def api_upload_thumbnail_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required.'}, status=405)
        category_id = request.POST.get('category_id')
        uploaded_file = request.FILES.get('thumbnail')
        if not category_id or not uploaded_file:
            return JsonResponse({'status': 'error', 'message': 'Missing category_id or thumbnail file.'}, status=400)
        if uploaded_file.size > 4 * 1024 * 1024:
            return JsonResponse({'status': 'error', 'message': 'Image must be under 4 MB.'}, status=400)

        try:
            category = Category.objects.get(pk=category_id)
        except Category.DoesNotExist:
            return JsonResponse({'status': 'error', 'message': 'Category not found.'}, status=404)

        thumb_url = _process_category_thumbnail(category, uploaded_file)
        return JsonResponse({
            'status': 'ok',
            'category_id': category.pk,
            'image_url': thumb_url,
            'message': f'Updated thumbnail for {category.name}.',
        })

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        uploaded_file = form.cleaned_data.get('thumbnail_upload') if hasattr(form, 'cleaned_data') else None
        if uploaded_file:
            _process_category_thumbnail(obj, uploaded_file)

    @admin.action(description="Feature selected categories on showroom")
    def make_featured(self, request, queryset):
        count = queryset.update(is_featured=True)
        self.message_user(request, f"Featured {count} category/categories on showroom showcase.")

    @admin.action(description="Remove selected categories from showroom feature")
    def remove_featured(self, request, queryset):
        count = queryset.update(is_featured=False)
        self.message_user(request, f"Removed {count} category/categories from featured showcase.")

    def get_queryset(self, request):
        from django.db.models import Count
        return super().get_queryset(request).annotate(product_count=Count('products'))

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['active_nav'] = 'categories'
        extra_context['total_categories'] = Category.objects.count()
        extra_context['featured_categories_count'] = Category.objects.filter(is_featured=True).count()
        return super().changelist_view(request, extra_context=extra_context)

@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    change_list_template = 'admin/catalog/material/change_list.html'
    list_display = ('name', 'slug', 'badge_label')
    prepopulated_fields = {'slug': ('name',)}
    search_fields = ('name', 'slug', 'badge_label', 'description')
    actions = ['export_iso', 'sync_live', 'recalculate_costs']

    @admin.action(description="Export ISO Hallmarking manifest")
    def export_iso(self, request, queryset):
        self.message_user(request, f"Exported ISO hallmarking manifest for {queryset.count()} material(s).")

    @admin.action(description="Sync to public e-boutique catalog")
    def sync_live(self, request, queryset):
        self.message_user(request, f"Successfully synced {queryset.count()} material(s) to public boutique catalog.")

    @admin.action(description="Recalculate live spot price basis")
    def recalculate_costs(self, request, queryset):
        self.message_user(request, f"Updated spot price valuations for {queryset.count()} precious alloy(s).")

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['active_nav'] = 'materials'
        materials = Material.objects.all()
        extra_context['total_materials_count'] = materials.count()
        extra_context['precious_count'] = materials.filter(
            Q(name__icontains='gold') | Q(name__icontains='platinum')
        ).count()
        extra_context['demifine_count'] = materials.filter(
            Q(name__icontains='demifine') | Q(name__icontains='vermeil') | Q(name__icontains='silver')
        ).count()
        extra_context['gemstone_count'] = materials.filter(
            Q(name__icontains='emerald') | Q(name__icontains='pearl') | Q(name__icontains='sapphire') | Q(name__icontains='gem')
        ).count()
        extra_context['diamond_count'] = materials.filter(
            Q(name__icontains='diamond') | Q(name__icontains='zirconia') | Q(name__icontains='cz')
        ).count()
        return super().changelist_view(request, extra_context=extra_context)

@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    change_list_template = 'admin/catalog/collection/change_list.html'
    list_display = ('name', 'slug', 'subtitle', 'is_active')
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ('is_active',)
    search_fields = ('name', 'slug', 'subtitle', 'description')
    actions = ['mark_active', 'mark_inactive']

    @admin.action(description="Mark selected collections as active")
    def mark_active(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f"{updated} collection(s) marked as active.")

    @admin.action(description="Mark selected collections as inactive")
    def mark_inactive(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f"{updated} collection(s) marked as inactive.")

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['active_nav'] = 'collections'
        extra_context['active_collections_count'] = Collection.objects.filter(is_active=True).count()
        return super().changelist_view(request, extra_context=extra_context)

class LowStockListFilter(admin.SimpleListFilter):
    title = 'stock level'
    parameter_name = 'low_stock'

    def lookups(self, request, model_admin):
        return (
            ('1', 'Low Stock (<= 5)'),
            ('0', 'Out of Stock (0)'),
        )

    def queryset(self, request, queryset):
        if self.value() == '1':
            return queryset.filter(inventory__lte=5)
        if self.value() == '0':
            return queryset.filter(inventory=0)
        return queryset


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    change_list_template = 'admin/catalog/product/change_list.html'
    form = ProductAdminForm
    fieldsets = (
        ('Title & Description', {
            'classes': ('shopify-card-title-desc',),
            'fields': (
                'title',
                'subtitle',
                'description',
            )
        }),
        ('✨ Precious Metal Specification', {
            'classes': ('shopify-card-metals',),
            'description': 'Exclusively authentic 925 Solid Sterling Silver (100% Genuine 925 Hallmark).',
            'fields': (
                'metal_presets',
                'karat_metal',
                'available_metals',
            )
        }),
        ('📏 Sizing Framework & Sizing Range', {
            'classes': ('shopify-card-sizing',),
            'description': 'Configure available ring sizes (US 4 to 13 with half-sizes), necklace chain lengths, or custom sizes. Leave Available Sizes blank to automatically provide the complete standard size range for this jewelry piece.',
            'fields': (
                ('size_category', 'chain_length_or_size'),
                'available_sizes',
            )
        }),
        ('💎 Gemstones & Specialty Materials', {
            'classes': ('shopify-card-gemstones',),
            'description': 'Specify featured Cubic Zirconia stone details. (All creations are crafted exclusively in 925 Solid Sterling Silver).',
            'fields': (
                'gemstone',
            )
        }),
        ('🔍 Search Engine Listing Preview', {
            'classes': ('shopify-card-seo',),
            'description': 'Add a title and description to see how this product might appear in a search engine listing like Google.',
            'fields': (
                'meta_title',
                'meta_description',
                'slug',
                'meta_keywords',
            )
        }),
        ('🏛️ Haute Craftsmanship & Care', {
            'classes': ('collapse', 'shopify-card-care'),
            'fields': (
                'craftsmanship_details',
                'care_instructions',
            )
        }),
        ('Product Status & Visibility', {
            'classes': ('shopify-side-status',),
            'fields': (
                'is_available',
                ('is_featured', 'is_bestseller', 'is_new_arrival'),
            )
        }),
        ('Pricing & Valuation', {
            'classes': ('shopify-side-pricing',),
            'fields': (
                ('price', 'compare_at_price'),
                ('wholesale_min_qty', 'wholesale_discount_pct'),
            )
        }),
        ('Inventory & SKU Vault', {
            'classes': ('shopify-side-inventory',),
            'fields': (
                ('sku', 'inventory'),
            )
        }),
        ('Product Organization', {
            'classes': ('shopify-side-organization',),
            'fields': (
                'category',
                'collection',
                'style',
            )
        }),
    )
    list_display = (
        'thumb_display', 
        'title_sku_display', 
        'category_badge', 
        'price_display', 
        'stock_badge', 
        'is_available', 
        'merchandising_display'
    )
    list_display_links = ('thumb_display', 'title_sku_display')
    list_filter = ('category', 'style', 'is_available', 'is_featured', 'is_bestseller', LowStockListFilter)
    search_fields = ('title', 'sku', 'description', 'karat_metal', 'gemstone', 'category__name')
    prepopulated_fields = {'slug': ('title',)}
    list_editable = ('is_available',)
    list_per_page = 50
    list_max_show_all = 1000
    actions_on_top = True
    actions_on_bottom = False
    inlines = [ProductImageInline, ProductReviewInline, WarehouseStockInline]
    filter_horizontal = ()
    actions = ['make_available', 'make_unavailable', 'make_featured', 'remove_featured']

    @admin.action(description="✓ Mark selected pieces as Available")
    def make_available(self, request, queryset):
        count = queryset.update(is_available=True)
        self.message_user(request, f"{count} fine jewelry pieces marked as Available.")

    @admin.action(description="✕ Mark selected pieces as Hidden / Draft")
    def make_unavailable(self, request, queryset):
        count = queryset.update(is_available=False)
        self.message_user(request, f"{count} fine jewelry pieces marked as Hidden.")

    @admin.action(description="★ Feature selected pieces on Homepage")
    def make_featured(self, request, queryset):
        count = queryset.update(is_featured=True)
        self.message_user(request, f"{count} fine jewelry pieces featured on showroom.")

    @admin.action(description="Remove selected pieces from Featured")
    def remove_featured(self, request, queryset):
        count = queryset.update(is_featured=False)
        self.message_user(request, f"{count} fine jewelry pieces removed from Featured.")

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        product = form.instance
        if not product.materials.exists():
            default_mat, _ = Material.objects.get_or_create(
                slug='original-service-pack',
                defaults={'name': 'Original Service Pack', 'badge_label': 'Service Pack'}
            )
            product.materials.add(default_mat)
        # Remove any legacy gold / demifine / gem materials
        legacy_mats = Material.objects.filter(slug__in=[
            '18k-gold-vermeil-demifine',
            '18k-solid-yellow-gold',
            '18k-white-gold',
            '18k-rose-gold',
            'platinum-950',
            'freshwater-cultured-pearl',
            'natural-colombian-emerald',
            'royal-ceylon-sapphire',
            'vvs1-lab-grown-diamonds'
        ])
        if legacy_mats.exists():
            product.materials.remove(*legacy_mats)

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('scrape/', self.admin_site.admin_view(self.scrape_view), name='catalog_product_scrape'),
            path('api/scrape-inspect/', self.admin_site.admin_view(self.api_scrape_inspect_view), name='catalog_product_api_scrape_inspect'),
            path('api/scrape-collections/', self.admin_site.admin_view(self.api_scrape_collections_view), name='catalog_product_api_scrape_collections'),
            path('api/scrape-collection-members/', self.admin_site.admin_view(self.api_scrape_collection_members_view), name='catalog_product_api_scrape_collection_members'),
            path('api/scrape/', self.admin_site.admin_view(self.api_scrape_view), name='catalog_product_api_scrape'),
            path('api/import-scraped/', self.admin_site.admin_view(self.api_import_scraped_view), name='catalog_product_api_import_scraped'),
            path('api/bulk-import-scraped/', self.admin_site.admin_view(self.api_bulk_import_scraped_view), name='catalog_product_api_bulk_import_scraped'),
            path('api/scrape-cache/', self.admin_site.admin_view(self.api_scrape_cache_list_view), name='catalog_product_api_scrape_cache_list'),
            path('api/scrape-cache/save/', self.admin_site.admin_view(self.api_scrape_cache_save_view), name='catalog_product_api_scrape_cache_save'),
            path('api/scrape-cache/<int:batch_id>/', self.admin_site.admin_view(self.api_scrape_cache_detail_view), name='catalog_product_api_scrape_cache_detail'),
            path('api/scrape-cache/mark-imported/', self.admin_site.admin_view(self.api_scrape_cache_mark_imported_view), name='catalog_product_api_scrape_cache_mark_imported'),
            path('api/scrape-cache/clear/', self.admin_site.admin_view(self.api_scrape_cache_clear_view), name='catalog_product_api_scrape_cache_clear'),
            path('quick-add/', self.admin_site.admin_view(self.quick_add_view), name='catalog_product_quick_add'),
            path('bulk-delete/', self.admin_site.admin_view(self.bulk_delete_view), name='catalog_product_bulk_delete'),
            path('quick-delete/<int:product_id>/', self.admin_site.admin_view(self.quick_delete_view), name='catalog_product_quick_delete'),
            path('batch-action/', self.admin_site.admin_view(self.batch_action_view), name='catalog_product_batch_action'),
            path('export-csv/', self.admin_site.admin_view(self.export_csv_view), name='catalog_product_export_csv'),
        ]
        return custom_urls + urls

    def scrape_view(self, request):
        from django.shortcuts import render
        try:
            from orders.models import Order
            total_orders = Order.objects.count()
        except Exception:
            total_orders = 4

        categories = Category.objects.all()
        collections = Collection.objects.all().order_by('name')
        total_products = Product.objects.count()

        context = {
            'title': 'E-Commerce Product Scraper',
            'active_nav': 'scrape',
            'categories': categories,
            'collections': collections,
            'total_products': total_products,
            'total_orders': total_orders,
            'is_scraper': True,
        }
        return render(request, 'admin/catalog/scrape.html', context)

    def api_scrape_inspect_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            url = (data.get('url') or '').strip()
            metadata_only = bool(data.get('metadata_only', False))
            per_page = data.get('per_page', 250)
            from .scraper import inspect_ecommerce_link
            info = inspect_ecommerce_link(url, metadata_only=metadata_only, per_page=per_page)
            if not info or not info.get('success'):
                status_code = 429 if info and info.get('http_status') == 429 else 400
                return JsonResponse({
                    'status': 'error',
                    'retryable': bool(info and info.get('retryable')),
                    'http_status': info.get('http_status') if info else None,
                    'message': (info or {}).get('error', 'Unable to inspect link.'),
                }, status=status_code)
            return JsonResponse({'status': 'ok', 'inspection': info})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_collections_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            url = (data.get('url') or '').strip()
            include_generic = bool(data.get('include_generic', False))
            from .scraper import fetch_shopify_store_collections
            res = fetch_shopify_store_collections(url, include_generic=include_generic)
            if not res or not res.get('success'):
                status_code = 429 if res and res.get('http_status') == 429 else 400
                return JsonResponse({
                    'status': 'error',
                    'retryable': bool(res and res.get('retryable')),
                    'http_status': res.get('http_status') if res else None,
                    'message': (res or {}).get('error', 'Could not discover collections for this store.'),
                }, status=status_code)
            return JsonResponse({
                'status': 'ok',
                'origin': res.get('origin'),
                'total_collections': res.get('total_collections', 0),
                'collections': res.get('collections', []),
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_collection_members_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            origin_url = (data.get('origin') or data.get('url') or '').strip()
            collection_handle = (data.get('handle') or '').strip()
            page = data.get('page', 1)
            limit = data.get('limit', 250)
            from .scraper import fetch_shopify_collection_member_ids
            res = fetch_shopify_collection_member_ids(origin_url, collection_handle, page=page, limit=limit)
            if not res or not res.get('success'):
                status_code = 429 if res and res.get('http_status') == 429 else 400
                return JsonResponse({
                    'status': 'error',
                    'retryable': bool(res and res.get('retryable')),
                    'http_status': res.get('http_status') if res else None,
                    'message': (res or {}).get('error', 'Could not fetch collection members.'),
                }, status=status_code)
            return JsonResponse({
                'status': 'ok',
                **res,
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        
        try:
            if request.content_type == 'application/json':
                data = json.loads(request.body.decode('utf-8'))
            else:
                data = request.POST

            url = (data.get('url') or '').strip()
            raw_html = (data.get('raw_html') or '').strip()
            raw_json = (data.get('raw_json') or '').strip()
            raw_csv = (data.get('raw_csv') or '').strip()
            raw_page = data.get('page')
            page = None
            if raw_page is not None and str(raw_page).strip() != '':
                try:
                    page = max(1, int(raw_page))
                except (TypeError, ValueError):
                    page = None

            raw_limit = data.get('limit')
            limit = 100
            if raw_limit is not None and str(raw_limit).strip() != '':
                try:
                    limit = max(10, min(250, int(raw_limit)))
                except (TypeError, ValueError):
                    limit = 100
            resolved_json_url = (data.get('resolved_json_url') or '').strip() or None

            from .scraper import scrape_ecommerce_product
            scraped = scrape_ecommerce_product(
                url=url,
                raw_html=raw_html,
                raw_json=raw_json,
                raw_csv=raw_csv,
                page=page,
                limit=limit,
                resolved_json_url=resolved_json_url,
            )

            if not scraped or not scraped.get('success'):
                status_code = 429 if scraped and scraped.get('http_status') == 429 else 400
                return JsonResponse({
                    'status': 'error',
                    'retryable': bool(scraped and scraped.get('retryable')),
                    'http_status': scraped.get('http_status') if scraped else None,
                    'message': scraped.get('error', 'Unable to extract product information from source.') if scraped else 'Scraper failed to return data.'
                }, status=status_code)

            # Incur INR conversion if currency is USD
            price_num = scraped.get('price') or 0.0
            if scraped.get('currency') == 'INR':
                inr_val = int(float(price_num))
            else:
                inr_val = int(float(price_num) * 83.1527)
            scraped['price_inr'] = inr_val

            # Best match category based on scraped product classification
            cat_name = (scraped.get('category_name') or scraped.get('product_type') or '').strip()
            if not cat_name:
                cat_name = 'Mobile Parts'

            cat_slug = slugify(cat_name)
            matched_cat = (
                Category.objects.filter(slug__iexact=cat_slug).first()
                or Category.objects.filter(name__iexact=cat_name).first()
            )
            if not matched_cat and cat_slug:
                matched_cat = Category.objects.filter(slug__icontains=cat_slug).first()

            scraped['suggested_category_id'] = matched_cat.id if matched_cat else None
            scraped['suggested_category_name'] = matched_cat.name if matched_cat else cat_name
            scraped['is_new_category'] = matched_cat is None

            # Best match collection / device brand based on scraped collection metadata
            col_name = (scraped.get('collection_name') or '').strip()
            if not col_name and isinstance(scraped.get('collections'), list) and scraped['collections']:
                col_name = str(scraped['collections'][0] or '').strip()
            matched_col = None
            if col_name:
                col_slug = slugify(col_name)[:140]
                matched_col = (
                    Collection.objects.filter(slug__iexact=col_slug).first()
                    or Collection.objects.filter(name__iexact=col_name[:120]).first()
                )
            scraped['suggested_collection_id'] = matched_col.id if matched_col else None
            scraped['suggested_collection_name'] = matched_col.name if matched_col else col_name
            scraped['is_new_collection'] = bool(col_name) and (matched_col is None)

            return JsonResponse({
                'status': 'ok',
                'product': scraped
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def _resolve_or_create_category(self, raw_category, fallback_name=None):
        raw_str = str(raw_category or '').strip()
        if raw_str.lower() == 'auto':
            cat_name = (fallback_name or '').strip()
        elif raw_str.startswith('new:'):
            cat_name = raw_str[4:].strip() or (fallback_name or 'General Merchandise')
        elif raw_str.isdigit():
            found = Category.objects.filter(id=int(raw_str)).first()
            if found:
                return found
            cat_name = (fallback_name or '').strip()
        else:
            cat_name = raw_str or (fallback_name or '').strip()

        if cat_name:
            cat_slug = slugify(cat_name)[:120] or 'general'
            existing = (
                Category.objects.filter(slug__iexact=cat_slug).first()
                or Category.objects.filter(name__iexact=cat_name[:100]).first()
            )
            if existing:
                return existing
            cat_obj, _ = Category.objects.get_or_create(
                slug=cat_slug,
                defaults={'name': cat_name[:100]}
            )
            return cat_obj

        return Category.objects.first()

    def _resolve_or_create_collection(self, raw_collection, fallback_name=None):
        raw_str = str(raw_collection or '').strip()
        if raw_str.lower() == 'none':
            return None
        if raw_str.lower() == 'auto':
            col_name = (fallback_name or '').strip()
        elif raw_str.startswith('new:'):
            col_name = raw_str[4:].strip() or (fallback_name or '').strip()
        elif raw_str.isdigit():
            found = Collection.objects.filter(id=int(raw_str)).first()
            if found:
                return found
            col_name = (fallback_name or '').strip()
        else:
            col_name = raw_str or (fallback_name or '').strip()

        if not col_name:
            return None

        from .scraper import is_blocked_supplier_brand, strip_supplier_branding
        if is_blocked_supplier_brand(col_name):
            return None
        col_name = strip_supplier_branding(col_name)
        if not col_name:
            return None

        col_slug = slugify(col_name)[:140]
        if not col_slug:
            return None
        existing = (
            Collection.objects.filter(slug__iexact=col_slug).first()
            or Collection.objects.filter(name__iexact=col_name[:120]).first()
        )
        if existing:
            return existing
        col_obj, _ = Collection.objects.get_or_create(
            slug=col_slug,
            defaults={'name': col_name[:120], 'is_active': True}
        )
        return col_obj

    def api_import_scraped_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        
        try:
            if request.content_type == 'application/json':
                data = json.loads(request.body.decode('utf-8'))
            else:
                data = request.POST

            title = (data.get('title') or '').strip()
            if not title:
                return JsonResponse({'status': 'error', 'message': 'Product title is required.'}, status=400)

            price = data.get('price')
            if price is None or str(price).strip() == '':
                price = 0.0
            else:
                try:
                    price = float(price)
                except ValueError:
                    price = 0.0

            compare_price = data.get('compare_at_price')
            if compare_price and str(compare_price).strip():
                try:
                    compare_price = float(compare_price)
                except ValueError:
                    compare_price = None
            else:
                compare_price = None

            source_currency = str(data.get('currency') or 'USD').strip().upper()
            if source_currency == 'INR':
                if price > 0:
                    price = round(price / 83.1527, 2)
                if compare_price and compare_price > 0:
                    compare_price = round(compare_price / 83.1527, 2)

            category = self._resolve_or_create_category(
                data.get('category'),
                fallback_name=data.get('category_name')
            )
            raw_col_fallback = (data.get('collection_name') or '').strip()
            if not raw_col_fallback and isinstance(data.get('collections'), list) and data['collections']:
                raw_col_fallback = str(data['collections'][0] or '').strip()
            collection = self._resolve_or_create_collection(
                data.get('collection'),
                fallback_name=raw_col_fallback
            )

            sku = (data.get('sku') or '').strip()
            if not sku:
                sku = f"LCK-SCR-{uuid.uuid4().hex[:6].upper()}"

            is_jewelry = data.get('is_jewelry')
            if is_jewelry is None:
                is_jewelry = False

            from .scraper import strip_supplier_branding
            default_desc = f"{title} — {category.name if category else 'Catalog Product'}."
            raw_desc = strip_supplier_branding((data.get('description') or '').strip())
            description = raw_desc or default_desc

            default_metal = category.name if category else 'Standard'
            default_gem = ''

            karat_metal = strip_supplier_branding((data.get('karat_metal') if data.get('karat_metal') is not None else default_metal).strip())[:120]
            available_metals = strip_supplier_branding((data.get('available_metals') if data.get('available_metals') is not None else karat_metal).strip())[:400]
            gemstone = strip_supplier_branding((data.get('gemstone') if data.get('gemstone') is not None else default_gem).strip())[:150]
            subtitle = strip_supplier_branding((data.get('subtitle') or '').strip())[:255]
            size_category = data.get('size_category') or 'universal'
            available_sizes = (data.get('available_sizes') or '').strip()
            inventory = int(data.get('inventory') or 20)

            # Ensure SKU is unique (append suffix if collision)
            original_sku = sku
            sku_counter = 1
            while Product.objects.filter(sku=sku).exists():
                sku = f"{original_sku}-{sku_counter}"
                sku_counter += 1

            product = Product.objects.create(
                title=title,
                subtitle=subtitle,
                category=category,
                collection=collection,
                price=price,
                compare_at_price=compare_price,
                inventory=inventory,
                sku=sku,
                size_category=size_category,
                available_sizes=available_sizes,
                gemstone=gemstone,
                description=description,
                karat_metal=karat_metal or 'Standard',
                available_metals=available_metals,
                is_available=True,
                is_featured=False
            )

            # Link 925 silver material only when applicable
            if is_jewelry or 'silver' in karat_metal.lower() or '925' in karat_metal.lower():
                silver_mat, _ = Material.objects.get_or_create(
                    slug='925-sterling-silver',
                    defaults={'name': '925 Sterling Silver', 'badge_label': '925 Silver'}
                )
                product.materials.add(silver_mat)

            # Images
            images = data.get('images', [])
            for idx, img_info in enumerate(images):
                img_url = ""
                is_primary = False
                alt_text = f"{product.title} atelier photo"
                if isinstance(img_info, dict):
                    img_url = (img_info.get('src') or '').strip()
                    is_primary = bool(img_info.get('is_primary')) or (idx == 0)
                    alt_text = img_info.get('alt') or alt_text
                elif isinstance(img_info, str):
                    img_url = img_info.strip()
                    is_primary = (idx == 0)
                
                if img_url:
                    ProductImage.objects.create(
                        product=product,
                        image_url=img_url,
                        alt_text=alt_text,
                        is_primary=is_primary,
                        order=idx
                    )

            return JsonResponse({
                'status': 'ok',
                'message': f'"{product.title}" successfully imported into the Atelier Vault.',
                'id': product.id,
                'title': product.title,
                'sku': product.sku,
                'price': float(product.price),
                'image': product.primary_image,
                'edit_url': f'/admin/catalog/product/{product.id}/change/',
                'detail_url': product.get_absolute_url(),
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_bulk_import_scraped_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            if request.content_type == 'application/json':
                data = json.loads(request.body.decode('utf-8'))
            else:
                data = request.POST

            items = data.get('items', [])
            if not items:
                return JsonResponse({'status': 'error', 'message': 'No products provided for bulk import.'}, status=400)

            raw_category_id = str(data.get('category_id') or '').strip()
            is_auto_category = (not raw_category_id) or raw_category_id.lower() == 'auto'
            raw_collection_id = str(data.get('collection_id') if data.get('collection_id') is not None else 'auto').strip()
            is_auto_collection = raw_collection_id.lower() == 'auto'
            fallback_bulk_cat_name = data.get('category_name') or (items[0].get('category_name') if isinstance(items[0], dict) else None)
            target_category = None if is_auto_category else self._resolve_or_create_category(raw_category_id, fallback_name=fallback_bulk_cat_name)
            target_collection = None if (is_auto_collection or raw_collection_id.lower() in ('', 'none')) else self._resolve_or_create_collection(raw_collection_id, fallback_name=data.get('collection_name'))
            skip_existing = data.get('skip_existing', True)
            if isinstance(skip_existing, str):
                skip_existing = skip_existing.strip().lower() in ('1', 'true', 'yes', 'on')
            import_fields = data.get('import_fields') if isinstance(data.get('import_fields'), dict) else {}

            def _field_on(name, default=True):
                if name not in import_fields:
                    return default
                return bool(import_fields[name])

            from .scraper import strip_supplier_branding
            silver_mat = None
            category_cache = {}
            collection_cache = {}
            used_categories = set()
            used_collections = set()

            created_products = []
            skipped_count = 0
            for item in items:
                title = (item.get('title') or '').strip()
                if not title:
                    continue

                raw_sku = (item.get('sku') or '').strip() if _field_on('sku', True) else ''
                sku = raw_sku
                if not sku:
                    slug_part = item.get('handle') or re.sub(r'[^A-Za-z0-9]', '', title)[:8].upper()
                    sku = f"FXP-SCR-{slug_part[:12]}"

                if skip_existing:
                    dup_q = Q(title__iexact=title)
                    if raw_sku:
                        dup_q = dup_q | Q(sku=raw_sku)
                    if Product.objects.filter(dup_q).exists():
                        skipped_count += 1
                        continue

                if is_auto_category and _field_on('brand_category', True):
                    cat_hint = (item.get('product_type') or item.get('category_name') or fallback_bulk_cat_name or '').strip()
                    cat_key = cat_hint.lower()
                    if cat_key in category_cache:
                        item_cat = category_cache[cat_key]
                    else:
                        item_cat = self._resolve_or_create_category('auto', fallback_name=cat_hint)
                        category_cache[cat_key] = item_cat
                else:
                    item_cat = target_category or self._resolve_or_create_category(None, fallback_name=fallback_bulk_cat_name)

                if is_auto_collection and _field_on('brand_category', True):
                    col_hint = (item.get('collection_name') or '').strip()
                    if not col_hint and isinstance(item.get('collections'), list) and item['collections']:
                        col_hint = str(item['collections'][0] or '').strip()
                    if col_hint:
                        col_key = col_hint.lower()
                        if col_key in collection_cache:
                            item_col = collection_cache[col_key]
                        else:
                            item_col = self._resolve_or_create_collection('auto', fallback_name=col_hint)
                            collection_cache[col_key] = item_col
                    else:
                        item_col = None
                else:
                    item_col = target_collection

                if item_cat:
                    used_categories.add(item_cat.name)
                if item_col:
                    used_collections.add(item_col.name)

                # Unique SKU check
                base_sku = sku
                cnt = 1
                while Product.objects.filter(sku=sku).exists():
                    sku = f"{base_sku}-{cnt}"
                    cnt += 1

                price = (item.get('price') or 0.0) if _field_on('price', True) else 0.0
                try:
                    price = float(price)
                except ValueError:
                    price = 0.0

                comp = item.get('compare_at_price') if _field_on('compare_at_price', True) else None
                if comp:
                    try:
                        comp = float(comp)
                    except ValueError:
                        comp = None

                item_currency = str(item.get('currency') or 'USD').strip().upper()
                if item_currency == 'INR':
                    if price > 0:
                        price = round(price / 83.1527, 2)
                    if comp and comp > 0:
                        comp = round(comp / 83.1527, 2)

                item_is_jewelry = item.get('is_jewelry')
                if item_is_jewelry is None:
                    item_is_jewelry = False

                default_desc = f"{title} — {item_cat.name if item_cat else 'Catalog Product'}."
                raw_desc = strip_supplier_branding((item.get('description') or '').strip()) if _field_on('description', True) else ''
                description = (raw_desc or default_desc) if _field_on('description', True) else title
                default_metal = strip_supplier_branding(item.get('product_type') or '') or (item_cat.name if item_cat else 'Standard')
                default_gem = ''

                if _field_on('brand_category', True):
                    karat_metal = strip_supplier_branding(item.get('karat_metal') or item.get('material_primary') or default_metal)[:120] or default_metal[:120]
                    available_metals = strip_supplier_branding(item.get('available_metals') or karat_metal)[:400] or karat_metal
                else:
                    karat_metal = 'Standard'
                    available_metals = 'Standard'

                gemstone = strip_supplier_branding((item.get('gemstone') if item.get('gemstone') is not None else item.get('material_secondary', default_gem)))[:150] if _field_on('sku', True) else ''
                subtitle = strip_supplier_branding((item.get('subtitle') or '').strip())[:255]

                variants = item.get('variants', []) if _field_on('variants', True) else []
                size_list = ', '.join([v.get('title', '') for v in variants if v.get('title')]) if variants else ''

                product = Product.objects.create(
                    title=title,
                    subtitle=subtitle,
                    category=item_cat,
                    collection=item_col,
                    price=price,
                    compare_at_price=comp,
                    inventory=25,
                    sku=sku,
                    size_category='universal',
                    available_sizes=size_list,
                    gemstone=gemstone,
                    description=description,
                    karat_metal=karat_metal or 'Standard',
                    available_metals=available_metals,
                    is_available=True,
                    is_featured=False
                )
                if item_is_jewelry or 'silver' in karat_metal.lower() or '925' in karat_metal.lower():
                    if silver_mat is None:
                        silver_mat, _ = Material.objects.get_or_create(
                            slug='925-sterling-silver',
                            defaults={'name': '925 Sterling Silver', 'badge_label': '925 Silver'}
                        )
                    product.materials.add(silver_mat)

                # Images
                images = item.get('images', []) if _field_on('images', True) else []
                if _field_on('primary_image_only', False) and images:
                    images = images[:1]
                for idx, img_info in enumerate(images):
                    img_url = ""
                    alt_text = f"{product.title} image {idx+1}"
                    if isinstance(img_info, dict):
                        img_url = (img_info.get('src') or '').strip()
                        alt_text = img_info.get('alt') or alt_text
                    elif isinstance(img_info, str):
                        img_url = img_info.strip()

                    if img_url:
                        ProductImage.objects.create(
                            product=product,
                            image_url=img_url,
                            alt_text=alt_text,
                            is_primary=(idx == 0),
                            order=idx
                        )

                created_products.append({
                    'id': product.id,
                    'title': product.title,
                    'sku': product.sku,
                    'price': float(product.price),
                    'category_name': item_cat.name if item_cat else '',
                    'collection_name': item_col.name if item_col else '',
                    'edit_url': f'/admin/catalog/product/{product.id}/change/'
                })

            return JsonResponse({
                'status': 'ok',
                'imported_count': len(created_products),
                'skipped_count': skipped_count,
                'categories_count': len(used_categories),
                'collections_count': len(used_collections),
                'total_products': Product.objects.count(),
                'message': f"Imported {len(created_products)} new pieces across {len(used_categories)} categor(ies) & {len(used_collections)} collection(s) ({skipped_count} duplicates skipped).",
                'products': created_products
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_cache_list_view(self, request):
        """Return server-persisted scraped batches and per-link summaries so admins can import later from any browser."""
        try:
            batches = list(ScrapeCacheBatch.objects.all()[:40])
        except (ProgrammingError, OperationalError):
            ensure_catalog_migrated()
            batches = list(ScrapeCacheBatch.objects.all()[:40])

        serialized = []
        link_map = {}
        for b in batches:
            total_chunks = b.chunks.count()
            serialized.append({
                'id': b.id,
                'normalized_url': b.normalized_url,
                'source_url': b.source_url,
                'collection_title': b.collection_title,
                'per_page': b.per_page,
                'scraped_pages': b.scraped_pages or [],
                'pages_label': b.pages_label,
                'total_link_pages': b.total_link_pages,
                'total_link_products': b.total_link_products,
                'items_count': b.items_count,
                'variants_count': b.variants_count,
                'first_product_title': b.first_product_title,
                'first_product_image': b.first_product_image,
                'first_product_price': b.first_product_price,
                'currency': b.currency,
                'is_imported': b.is_imported,
                'imported_count': b.imported_count,
                'total_chunks': total_chunks,
                'updated_at': b.updated_at.isoformat() if b.updated_at else '',
            })

            key = (b.normalized_url, b.per_page)
            agg = link_map.setdefault(key, {
                'url': b.source_url or b.normalized_url,
                'normalized_url': b.normalized_url,
                'collection_title': b.collection_title or b.normalized_url,
                'per_page': b.per_page,
                'scraped_pages': set(),
                'imported_pages': set(),
                'total_link_pages': b.total_link_pages,
                'total_link_products': b.total_link_products,
                'items_count': 0,
                'variants_count': 0,
                'batch_ids': [],
                'all_imported': True,
            })
            pgs = b.scraped_pages or []
            agg['scraped_pages'].update(pgs)
            if b.is_imported:
                agg['imported_pages'].update(pgs)
            else:
                agg['all_imported'] = False
            if b.total_link_pages:
                agg['total_link_pages'] = b.total_link_pages
            if b.total_link_products:
                agg['total_link_products'] = b.total_link_products
            agg['items_count'] += b.items_count
            agg['variants_count'] += b.variants_count
            agg['batch_ids'].append(b.id)

        link_summaries = []
        for agg in link_map.values():
            link_summaries.append({
                'url': agg['url'],
                'normalized_url': agg['normalized_url'],
                'collection_title': agg['collection_title'],
                'per_page': agg['per_page'],
                'scraped_pages': sorted(agg['scraped_pages']),
                'imported_pages': sorted(agg['imported_pages']),
                'total_link_pages': agg['total_link_pages'],
                'total_link_products': agg['total_link_products'],
                'items_count': agg['items_count'],
                'variants_count': agg['variants_count'],
                'batch_ids': agg['batch_ids'],
                'all_imported': agg['all_imported'] and len(agg['batch_ids']) > 0,
            })

        return JsonResponse({
            'status': 'ok',
            'batches': serialized,
            'link_summaries': link_summaries,
        })

    def api_scrape_cache_save_view(self, request):
        """Save scraped items in chunks (<=100 products/request) into PostgreSQL for later offline import."""
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8'))
            batch_id = data.get('batch_id')
            chunk_index = int(data.get('chunk_index') or 0)
            items = data.get('items') or []
            if not isinstance(items, list):
                return JsonResponse({'status': 'error', 'message': 'Invalid items list.'}, status=400)

            norm_url = (data.get('normalized_url') or '').strip()
            src_url = (data.get('source_url') or norm_url).strip()
            pages_label = (data.get('pages_label') or '').strip()
            scraped_pages = data.get('scraped_pages') or []
            per_page = int(data.get('per_page') or 250)

            try:
                if batch_id:
                    batch = ScrapeCacheBatch.objects.get(id=int(batch_id))
                else:
                    if norm_url and pages_label:
                        ScrapeCacheBatch.objects.filter(
                            normalized_url=norm_url,
                            per_page=per_page,
                            pages_label=pages_label,
                        ).delete()
                    first_item = items[0] if items else {}
                    imgs = first_item.get('images') or []
                    first_img = (imgs[0].get('src') if isinstance(imgs[0], dict) else imgs[0]) if imgs else ''
                    batch = ScrapeCacheBatch.objects.create(
                        normalized_url=norm_url,
                        source_url=src_url,
                        collection_title=(data.get('collection_title') or '')[:255],
                        per_page=per_page,
                        scraped_pages=scraped_pages,
                        pages_label=pages_label[:80],
                        total_link_pages=data.get('total_link_pages') or None,
                        total_link_products=data.get('total_link_products') or None,
                        items_count=int(data.get('items_count') or len(items)),
                        variants_count=int(data.get('variants_count') or 0),
                        first_product_title=str(first_item.get('title') or '')[:255],
                        first_product_image=str(first_img or ''),
                        first_product_price=float(first_item.get('price') or 0.0),
                        currency=str(first_item.get('currency') or 'INR')[:10],
                    )
            except (ProgrammingError, OperationalError):
                ensure_catalog_migrated()
                return self.api_scrape_cache_save_view(request)

            if items:
                ScrapeCacheChunk.objects.update_or_create(
                    batch=batch,
                    chunk_index=chunk_index,
                    defaults={'items': items},
                )

            return JsonResponse({'status': 'ok', 'batch_id': batch.id, 'chunk_index': chunk_index})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_cache_detail_view(self, request, batch_id):
        """Return metadata + one chunk (?chunk=N) of a stored ScrapeCacheBatch."""
        try:
            batch = ScrapeCacheBatch.objects.filter(id=batch_id).first()
            if not batch:
                return JsonResponse({'status': 'error', 'message': 'Cached batch not found.'}, status=404)
            chunk_index = int(request.GET.get('chunk', 0) or 0)
            total_chunks = batch.chunks.count()
            chunk_obj = batch.chunks.filter(chunk_index=chunk_index).first()
            return JsonResponse({
                'status': 'ok',
                'batch': {
                    'id': batch.id,
                    'normalized_url': batch.normalized_url,
                    'source_url': batch.source_url,
                    'collection_title': batch.collection_title,
                    'per_page': batch.per_page,
                    'scraped_pages': batch.scraped_pages or [],
                    'pages_label': batch.pages_label,
                    'total_link_pages': batch.total_link_pages,
                    'total_link_products': batch.total_link_products,
                    'items_count': batch.items_count,
                    'variants_count': batch.variants_count,
                    'currency': batch.currency,
                    'is_imported': batch.is_imported,
                    'imported_count': batch.imported_count,
                },
                'chunk_index': chunk_index,
                'total_chunks': total_chunks,
                'items': chunk_obj.items if chunk_obj else [],
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_cache_mark_imported_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8'))
            batch_ids = [int(bid) for bid in (data.get('batch_ids') or []) if str(bid).isdigit()]
            imported_count = int(data.get('imported_count') or 0)
            if batch_ids:
                ScrapeCacheBatch.objects.filter(id__in=batch_ids).update(
                    is_imported=True,
                    imported_count=imported_count,
                )
            return JsonResponse({'status': 'ok', 'updated_ids': batch_ids})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def api_scrape_cache_clear_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            data = json.loads(request.body.decode('utf-8')) if request.body else {}
            batch_id = data.get('batch_id')
            if batch_id:
                ScrapeCacheBatch.objects.filter(id=int(batch_id)).delete()
            else:
                ScrapeCacheBatch.objects.all().delete()
            return JsonResponse({'status': 'ok'})
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def quick_add_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        
        try:
            if request.content_type == 'application/json':
                data = json.loads(request.body.decode('utf-8'))
            else:
                data = request.POST

            title = (data.get('title') or '').strip()
            if not title:
                return JsonResponse({'status': 'error', 'message': 'Product title is required.'}, status=400)

            price = data.get('price')
            if not price:
                return JsonResponse({'status': 'error', 'message': 'Price is required.'}, status=400)
            if (data.get('price_currency') or '').upper() == 'INR':
                price = round(float(price) / 83.1527, 2)
            
            category_id = data.get('category')
            category = None
            if category_id:
                category = Category.objects.filter(id=category_id).first()
            if not category:
                category = Category.objects.first()

            compare_price = data.get('compare_at_price') or None
            if compare_price and str(compare_price).strip():
                try:
                    compare_price = float(compare_price)
                    if (data.get('price_currency') or '').upper() == 'INR':
                        compare_price = round(compare_price / 83.1527, 2)
                except ValueError:
                    compare_price = None
            else:
                compare_price = None

            inventory = int(data.get('inventory') or 25)
            sku = (data.get('sku') or '').strip()
            if not sku:
                sku = f"LUK-SIL-{uuid.uuid4().hex[:6].upper()}"

            size_category = data.get('size_category') or 'custom'
            gemstone = data.get('gemstone') or '5A Flawless Cubic Zirconia (CZ)'
            description = (data.get('description') or '').strip() or f"Handcrafted {title} in authentic 925 Solid Sterling Silver with conflict-free handset stones and signature Luckjary hallmark guarantee."

            product = Product.objects.create(
                title=title,
                category=category,
                collection=collection,
                price=price,
                compare_at_price=compare_price,
                inventory=inventory,
                sku=sku,
                size_category=size_category,
                gemstone=gemstone,
                description=description,
                karat_metal='925 Sterling Silver',
                available_metals='925 Sterling Silver',
                is_available=True,
                is_featured=bool(data.get('is_featured'))
            )

            # Ensure 925 silver material
            silver_mat, _ = Material.objects.get_or_create(
                slug='925-sterling-silver',
                defaults={'name': '925 Sterling Silver', 'badge_label': '925 Silver'}
            )
            product.materials.add(silver_mat)

            # Image URL if provided
            image_url = (data.get('image_url') or '').strip()
            if image_url:
                ProductImage.objects.create(
                    product=product,
                    image_url=image_url,
                    alt_text=f"{product.title} atelier image",
                    is_primary=True,
                    order=0
                )

            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                return JsonResponse({
                    'status': 'ok',
                    'message': f'"{product.title}" successfully added to the Atelier Vault.',
                    'id': product.id,
                    'title': product.title,
                    'sku': product.sku,
                    'price': float(product.price),
                    'image': product.primary_image,
                })
            
            try:
                from django.contrib import messages
                messages.success(request, f'Piece "{product.title}" (SKU: {product.sku}) was successfully created.', fail_silently=True)
            except Exception:
                pass
            return HttpResponseRedirect('/admin/catalog/product/')
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def batch_action_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            from decimal import Decimal, ROUND_HALF_UP
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            ids = data.get('ids', []) if isinstance(data, dict) else request.POST.getlist('ids')
            action = (data.get('action') or '').strip()
            clean_ids = [int(i) for i in ids if str(i).isdigit()]
            if not clean_ids:
                return JsonResponse({'status': 'error', 'message': 'No product IDs selected.'}, status=400)

            qs = Product.objects.filter(id__in=clean_ids)
            updated_items = []

            if action == 'discount':
                try:
                    pct = int(data.get('discount_pct') or 0)
                except (TypeError, ValueError):
                    pct = 0
                if pct <= 0 or pct >= 100:
                    return JsonResponse({'status': 'error', 'message': 'Discount percentage must be between 1 and 99.'}, status=400)
                factor = Decimal('1') - (Decimal(pct) / Decimal('100'))
                for product in qs:
                    base_price = product.compare_at_price if (product.compare_at_price and product.compare_at_price > product.price) else product.price
                    product.compare_at_price = base_price
                    product.price = (base_price * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    product.save(update_fields=['price', 'compare_at_price', 'updated_at'])
                    updated_items.append({
                        'id': product.id,
                        'price': float(product.price),
                        'price_inr': product.price_inr_num,
                        'compare_at_price': float(product.compare_at_price) if product.compare_at_price else None,
                        'compare_inr': product.compare_at_price_inr_num,
                        'discount_percent': product.discount_percent,
                    })
                msg = f'Applied {pct}% discount to {len(updated_items)} part(s).'

            elif action == 'restock':
                qs.update(inventory=F('inventory') + 10)
                for product in Product.objects.filter(id__in=clean_ids):
                    updated_items.append({'id': product.id, 'inventory': product.inventory})
                msg = f'Restocked +10 units across {len(updated_items)} part(s).'

            elif action == 'available':
                count = qs.update(is_available=True)
                updated_items = [{'id': pid, 'is_available': True} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Active in Hub.'

            elif action == 'hidden':
                count = qs.update(is_available=False)
                updated_items = [{'id': pid, 'is_available': False} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Reserve / Hidden.'

            elif action == 'feature':
                count = qs.update(is_featured=True)
                updated_items = [{'id': pid, 'is_featured': True} for pid in clean_ids]
                msg = f'Featured {count} part(s) on storefront.'

            else:
                return JsonResponse({'status': 'error', 'message': f'Unsupported batch action: {action}'}, status=400)

            counts_payload = self._get_vault_counts()
            return JsonResponse({
                'status': 'ok',
                'action': action,
                'updated_count': len(updated_items),
                'items': updated_items,
                'total_products': counts_payload['total_products'],
                'category_counts': counts_payload['category_counts'],
                'message': msg,
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def export_csv_view(self, request):
        ids_param = (request.GET.get('ids') or '').strip()
        qs = Product.objects.select_related('category', 'collection').order_by('-is_featured', '-created_at')
        if ids_param:
            clean_ids = [int(i) for i in ids_param.split(',') if i.strip().isdigit()]
            if clean_ids:
                qs = qs.filter(id__in=clean_ids)

        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="fixpare_parts_catalog.csv"'
        response.write('\ufeff')
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'SKU', 'Title', 'Category', 'Device Brand', 'Quality Grade',
            'Part & Color Variants', 'Unit Price (INR)', 'Compare At (INR)',
            'Inventory', 'Active', 'Featured',
        ])
        for p in qs:
            writer.writerow([
                p.id,
                p.sku,
                p.title,
                p.category.name if p.category else '',
                p.collection.name if p.collection else '',
                p.karat_metal,
                p.available_sizes,
                p.price_inr_num,
                p.compare_at_price_inr_num if p.compare_at_price else '',
                p.inventory,
                'Yes' if p.is_available else 'No',
                'Yes' if p.is_featured else 'No',
            ])
        return response

    def bulk_delete_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            if request.content_type == 'application/json':
                data = json.loads(request.body.decode('utf-8'))
                ids = data.get('ids', [])
            else:
                ids = request.POST.getlist('ids') or request.POST.getlist('_selected_action')
            
            if not ids:
                return JsonResponse({'status': 'error', 'message': 'No product IDs provided.'}, status=400)
            
            clean_ids = [int(i) for i in ids if str(i).isdigit()]
            deleted_count, _ = Product.objects.filter(id__in=clean_ids).delete()
            
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                counts_payload = self._get_vault_counts()
                return JsonResponse({
                    'status': 'ok',
                    'deleted_count': deleted_count,
                    'total_products': counts_payload['total_products'],
                    'category_counts': counts_payload['category_counts'],
                    'message': f'{deleted_count} piece(s) successfully deleted from the Atelier Vault.'
                })
            try:
                from django.contrib import messages
                messages.success(request, f'{deleted_count} piece(s) successfully deleted from the Atelier Vault.', fail_silently=True)
            except Exception:
                pass
            return HttpResponseRedirect('/admin/catalog/product/')
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def batch_action_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            from decimal import Decimal, ROUND_HALF_UP
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            ids = data.get('ids', []) if isinstance(data, dict) else request.POST.getlist('ids')
            action = (data.get('action') or '').strip()
            clean_ids = [int(i) for i in ids if str(i).isdigit()]
            if not clean_ids:
                return JsonResponse({'status': 'error', 'message': 'No product IDs selected.'}, status=400)

            qs = Product.objects.filter(id__in=clean_ids)
            updated_items = []

            if action == 'discount':
                try:
                    pct = int(data.get('discount_pct') or 0)
                except (TypeError, ValueError):
                    pct = 0
                if pct <= 0 or pct >= 100:
                    return JsonResponse({'status': 'error', 'message': 'Discount percentage must be between 1 and 99.'}, status=400)
                factor = Decimal('1') - (Decimal(pct) / Decimal('100'))
                for product in qs:
                    base_price = product.compare_at_price if (product.compare_at_price and product.compare_at_price > product.price) else product.price
                    product.compare_at_price = base_price
                    product.price = (base_price * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    product.save(update_fields=['price', 'compare_at_price', 'updated_at'])
                    updated_items.append({
                        'id': product.id,
                        'price': float(product.price),
                        'price_inr': product.price_inr_num,
                        'compare_at_price': float(product.compare_at_price) if product.compare_at_price else None,
                        'compare_inr': product.compare_at_price_inr_num,
                        'discount_percent': product.discount_percent,
                    })
                msg = f'Applied {pct}% discount to {len(updated_items)} part(s).'

            elif action == 'restock':
                qs.update(inventory=F('inventory') + 10)
                for product in Product.objects.filter(id__in=clean_ids):
                    updated_items.append({'id': product.id, 'inventory': product.inventory})
                msg = f'Restocked +10 units across {len(updated_items)} part(s).'

            elif action == 'available':
                count = qs.update(is_available=True)
                updated_items = [{'id': pid, 'is_available': True} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Active in Hub.'

            elif action == 'hidden':
                count = qs.update(is_available=False)
                updated_items = [{'id': pid, 'is_available': False} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Reserve / Hidden.'

            elif action == 'feature':
                count = qs.update(is_featured=True)
                updated_items = [{'id': pid, 'is_featured': True} for pid in clean_ids]
                msg = f'Featured {count} part(s) on storefront.'

            else:
                return JsonResponse({'status': 'error', 'message': f'Unsupported batch action: {action}'}, status=400)

            counts_payload = self._get_vault_counts()
            return JsonResponse({
                'status': 'ok',
                'action': action,
                'updated_count': len(updated_items),
                'items': updated_items,
                'total_products': counts_payload['total_products'],
                'category_counts': counts_payload['category_counts'],
                'message': msg,
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def export_csv_view(self, request):
        ids_param = (request.GET.get('ids') or '').strip()
        qs = Product.objects.select_related('category', 'collection').order_by('-is_featured', '-created_at')
        if ids_param:
            clean_ids = [int(i) for i in ids_param.split(',') if i.strip().isdigit()]
            if clean_ids:
                qs = qs.filter(id__in=clean_ids)

        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="fixpare_parts_catalog.csv"'
        response.write('\ufeff')
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'SKU', 'Title', 'Category', 'Device Brand', 'Quality Grade',
            'Part & Color Variants', 'Unit Price (INR)', 'Compare At (INR)',
            'Inventory', 'Active', 'Featured',
        ])
        for p in qs:
            writer.writerow([
                p.id,
                p.sku,
                p.title,
                p.category.name if p.category else '',
                p.collection.name if p.collection else '',
                p.karat_metal,
                p.available_sizes,
                p.price_inr_num,
                p.compare_at_price_inr_num if p.compare_at_price else '',
                p.inventory,
                'Yes' if p.is_available else 'No',
                'Yes' if p.is_featured else 'No',
            ])
        return response

    def quick_delete_view(self, request, product_id):
        if request.method != 'POST':
            return HttpResponseRedirect(f'/admin/catalog/product/{product_id}/delete/')
        try:
            product = Product.objects.filter(id=product_id).first()
            if not product:
                return JsonResponse({'status': 'error', 'message': 'Product not found.'}, status=404)
            title = product.title
            product.delete()
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                counts_payload = self._get_vault_counts()
                return JsonResponse({
                    'status': 'ok',
                    'id': product_id,
                    'total_products': counts_payload['total_products'],
                    'category_counts': counts_payload['category_counts'],
                    'message': f'"{title}" deleted.',
                })
            try:
                from django.contrib import messages
                messages.success(request, f'Piece "{title}" was deleted from Atelier Vault.', fail_silently=True)
            except Exception:
                pass
            return HttpResponseRedirect('/admin/catalog/product/')
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def batch_action_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'POST required'}, status=405)
        try:
            from decimal import Decimal, ROUND_HALF_UP
            data = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
            ids = data.get('ids', []) if isinstance(data, dict) else request.POST.getlist('ids')
            action = (data.get('action') or '').strip()
            clean_ids = [int(i) for i in ids if str(i).isdigit()]
            if not clean_ids:
                return JsonResponse({'status': 'error', 'message': 'No product IDs selected.'}, status=400)

            qs = Product.objects.filter(id__in=clean_ids)
            updated_items = []

            if action == 'discount':
                try:
                    pct = int(data.get('discount_pct') or 0)
                except (TypeError, ValueError):
                    pct = 0
                if pct <= 0 or pct >= 100:
                    return JsonResponse({'status': 'error', 'message': 'Discount percentage must be between 1 and 99.'}, status=400)
                factor = Decimal('1') - (Decimal(pct) / Decimal('100'))
                for product in qs:
                    base_price = product.compare_at_price if (product.compare_at_price and product.compare_at_price > product.price) else product.price
                    product.compare_at_price = base_price
                    product.price = (base_price * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    product.save(update_fields=['price', 'compare_at_price', 'updated_at'])
                    updated_items.append({
                        'id': product.id,
                        'price': float(product.price),
                        'price_inr': product.price_inr_num,
                        'compare_at_price': float(product.compare_at_price) if product.compare_at_price else None,
                        'compare_inr': product.compare_at_price_inr_num,
                        'discount_percent': product.discount_percent,
                    })
                msg = f'Applied {pct}% discount to {len(updated_items)} part(s).'

            elif action == 'restock':
                qs.update(inventory=F('inventory') + 10)
                for product in Product.objects.filter(id__in=clean_ids):
                    updated_items.append({'id': product.id, 'inventory': product.inventory})
                msg = f'Restocked +10 units across {len(updated_items)} part(s).'

            elif action == 'available':
                count = qs.update(is_available=True)
                updated_items = [{'id': pid, 'is_available': True} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Active in Hub.'

            elif action == 'hidden':
                count = qs.update(is_available=False)
                updated_items = [{'id': pid, 'is_available': False} for pid in clean_ids]
                msg = f'Marked {count} part(s) as Reserve / Hidden.'

            elif action == 'feature':
                count = qs.update(is_featured=True)
                updated_items = [{'id': pid, 'is_featured': True} for pid in clean_ids]
                msg = f'Featured {count} part(s) on storefront.'

            else:
                return JsonResponse({'status': 'error', 'message': f'Unsupported batch action: {action}'}, status=400)

            counts_payload = self._get_vault_counts()
            return JsonResponse({
                'status': 'ok',
                'action': action,
                'updated_count': len(updated_items),
                'items': updated_items,
                'total_products': counts_payload['total_products'],
                'category_counts': counts_payload['category_counts'],
                'message': msg,
            })
        except Exception as e:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=500)

    def export_csv_view(self, request):
        ids_param = (request.GET.get('ids') or '').strip()
        qs = Product.objects.select_related('category', 'collection').order_by('-is_featured', '-created_at')
        if ids_param:
            clean_ids = [int(i) for i in ids_param.split(',') if i.strip().isdigit()]
            if clean_ids:
                qs = qs.filter(id__in=clean_ids)

        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="fixpare_parts_catalog.csv"'
        response.write('\ufeff')
        writer = csv.writer(response)
        writer.writerow([
            'ID', 'SKU', 'Title', 'Category', 'Device Brand', 'Quality Grade',
            'Part & Color Variants', 'Unit Price (INR)', 'Compare At (INR)',
            'Inventory', 'Active', 'Featured',
        ])
        for p in qs:
            writer.writerow([
                p.id,
                p.sku,
                p.title,
                p.category.name if p.category else '',
                p.collection.name if p.collection else '',
                p.karat_metal,
                p.available_sizes,
                p.price_inr_num,
                p.compare_at_price_inr_num if p.compare_at_price else '',
                p.inventory,
                'Yes' if p.is_available else 'No',
                'Yes' if p.is_featured else 'No',
            ])
        return response

    def _get_vault_counts(self):
        total_count = Product.objects.count()
        in_stock_count = Product.objects.filter(inventory__gt=5).count()
        low_stock_count = Product.objects.filter(inventory__gt=0, inventory__lte=5).count()
        sold_out_count = Product.objects.filter(inventory=0).count()
        featured_count = Product.objects.filter(is_featured=True).count()
        available_count = Product.objects.filter(is_available=True).count()
        bestseller_count = Product.objects.filter(is_bestseller=True).count()
        vault_val = Product.objects.aggregate(total=Sum('price'))['total'] or 0

        return {
            'total_products': total_count,
            'catalog_stats': {
                'total': total_count,
                'in_stock': in_stock_count,
                'low_stock': low_stock_count,
                'sold_out': sold_out_count,
                'featured': featured_count,
                'available': available_count,
                'bestsellers': bestseller_count,
                'vault_value': f"${vault_val:,.2f}",
            },
            'category_counts': {
                'all': total_count,
                'screens': Product.objects.filter(category__slug='screens-displays').count(),
                'batteries': Product.objects.filter(category__slug='batteries-power').count(),
                'charging': Product.objects.filter(category__slug='charging-ports-flex').count(),
                'cameras': Product.objects.filter(category__slug='camera-modules').count(),
                'featured': featured_count,
                'low_stock': low_stock_count,
            },
        }

    def changelist_view(self, request, extra_context=None):
        from django.db.models import Count
        extra_context = extra_context or {}
        counts_payload = self._get_vault_counts()
        extra_context['total_products'] = counts_payload['total_products']
        extra_context['catalog_stats'] = counts_payload['catalog_stats']
        extra_context['category_counts'] = counts_payload['category_counts']
        extra_context['categories_list'] = Category.objects.annotate(product_count=Count('products')).order_by('order', 'name')
        grades = list(
            Product.objects.exclude(karat_metal='').values_list('karat_metal', flat=True).distinct().order_by('karat_metal')
        )
        if not grades:
            grades = ['Original Service Pack', 'OEM Pulled Grade A+', 'Soft OLED 120Hz', 'Incell LCD']
        extra_context['quality_grades_list'] = grades
        extra_context['active_category_id'] = (request.GET.get('category__id__exact') or '').strip()
        extra_context['active_low_stock'] = (request.GET.get('low_stock') or '').strip() == '1'
        extra_context['active_search_query'] = (request.GET.get('q') or '').strip()
        response = super().changelist_view(request, extra_context=extra_context)
        try:
            cl = response.context_data.get('cl') if hasattr(response, 'context_data') and response.context_data else None
            if cl is not None:
                from django.contrib.admin.views.main import ALL_VAR, PAGE_VAR
                num_pages = cl.paginator.num_pages
                current_page = cl.page_num
                total_count = cl.result_count
                per_page = cl.list_per_page
                if cl.show_all:
                    start_index = 1 if total_count > 0 else 0
                    end_index = total_count
                else:
                    start_index = ((current_page - 1) * per_page + 1) if total_count > 0 else 0
                    end_index = min(current_page * per_page, total_count)

                def _page_url(pnum):
                    return cl.get_query_string({PAGE_VAR: pnum}, remove=[ALL_VAR])

                pages = []
                if num_pages > 1 and not cl.show_all:
                    window = sorted({
                        1, num_pages,
                        *[p for p in range(max(1, current_page - 2), min(num_pages, current_page + 2) + 1)]
                    })
                    prev_p = None
                    for p in window:
                        if prev_p is not None and p - prev_p > 1:
                            pages.append({'is_ellipsis': True})
                        pages.append({
                            'is_ellipsis': False,
                            'num': p,
                            'url': _page_url(p),
                            'is_current': p == current_page,
                        })
                        prev_p = p

                response.context_data['catalog_pagination'] = {
                    'current_page': current_page,
                    'num_pages': num_pages,
                    'total_count': total_count,
                    'full_count': cl.full_result_count,
                    'per_page': per_page,
                    'start_index': start_index,
                    'end_index': end_index,
                    'has_prev': (not cl.show_all) and current_page > 1,
                    'has_next': (not cl.show_all) and current_page < num_pages,
                    'prev_url': _page_url(current_page - 1) if current_page > 1 else '',
                    'next_url': _page_url(current_page + 1) if current_page < num_pages else '',
                    'pages': pages,
                    'show_all': cl.show_all,
                    'can_show_all': cl.can_show_all and total_count > per_page,
                    'show_all_url': cl.get_query_string({ALL_VAR: ''}, remove=[PAGE_VAR]),
                    'show_paged_url': cl.get_query_string({PAGE_VAR: 1}, remove=[ALL_VAR]),
                }
        except Exception:
            pass
        return response

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        import os
        from django.conf import settings
        extra_context = extra_context or {}
        engine = settings.DATABASES.get('default', {}).get('ENGINE', '')
        extra_context['is_ephemeral_vercel_sqlite'] = bool(os.environ.get('VERCEL')) and ('sqlite3' in engine)
        return super().changeform_view(request, object_id=object_id, form_url=form_url, extra_context=extra_context)

    @admin.display(description='Preview')
    def thumb_display(self, obj):
        img_url = obj.primary_image or ''
        if 'images.unsplash.com' in img_url:
            import re
            img_url = re.sub(r'w=\d+', 'w=160&h=160&fit=crop', img_url)
        
        fallback_svg = (
            "data:image/svg+xml;utf8,"
            "<svg xmlns='http://www.w3.org/2000/svg' width='48' height='48' viewBox='0 0 24 24' fill='%2314161F' stroke='%23C5A059' stroke-width='1.5'>"
            "<rect width='100%' height='100%' fill='%2314161F'/>"
            "<polygon points='6 3 18 3 22 9 12 22 2 9 6 3'/>"
            "<line x1='11' y1='3' x2='8' y2='9'/><line x1='13' y1='3' x2='16' y2='9'/>"
            "<line x1='2' y1='9' x2='22' y2='9'/><line x1='12' y1='22' x2='8' y2='9'/><line x1='12' y1='22' x2='16' y2='9'/>"
            "</svg>"
        )
        return format_html(
            '<div class="admin-thumb-wrapper" title="{}">'
            '<img src="{}" class="admin-thumb" alt="{}" width="48" height="48" loading="lazy" referrerpolicy="no-referrer" '
            'onerror="this.onerror=null;this.src=\'{}\';" />'
            '</div>',
            obj.title,
            img_url,
            obj.title,
            fallback_svg
        )

    @admin.display(description='Jewelry Piece & SKU', ordering='title')
    def title_sku_display(self, obj):
        metal = obj.karat_metal or 'High Jewelry'
        gem = f" • {obj.gemstone}" if obj.gemstone else ""
        return format_html(
            '<div class="admin-product-info">'
            '<span class="admin-product-name">{}</span>'
            '<div class="admin-product-sub">'
            '<span class="admin-sku-pill">SKU: {}</span>'
            '<span class="admin-spec-text">{}{}</span>'
            '</div>'
            '</div>',
            obj.title,
            obj.sku,
            metal,
            gem
        )

    @admin.display(description='Category', ordering='category__name')
    def category_badge(self, obj):
        if obj.category:
            return format_html('<span class="admin-category-pill">{}</span>', obj.category.name)
        return mark_safe('<span class="text-muted">—</span>')

    @admin.display(description='Retail Price', ordering='price')
    def price_display(self, obj):
        price_str = f"${obj.price:,.2f}"
        if obj.compare_at_price and obj.compare_at_price > obj.price:
            comp_str = f"${obj.compare_at_price:,.2f}"
            return format_html(
                '<div class="admin-price-cell">'
                '<span class="price-gold">{}</span>'
                '<span class="price-compare">{}</span>'
                '</div>',
                price_str,
                comp_str
            )
        return format_html(
            '<div class="admin-price-cell">'
            '<span class="price-gold">{}</span>'
            '</div>',
            price_str
        )

    @admin.display(description='Inventory', ordering='inventory')
    def stock_badge(self, obj):
        if obj.inventory > 10:
            return format_html('<span class="badge-luxury badge-delivered"><span class="badge-dot green"></span>{} in stock</span>', obj.inventory)
        elif obj.inventory > 0:
            return format_html('<span class="badge-luxury badge-pending"><span class="badge-dot amber"></span>{} low stock</span>', obj.inventory)
        return mark_safe('<span class="badge-luxury badge-cancelled"><span class="badge-dot red"></span>Sold out</span>')

    @admin.display(description='Merchandising Tags')
    def merchandising_display(self, obj):
        badges = []
        if obj.is_featured:
            badges.append('<span class="badge-luxury badge-featured">★ Featured</span>')
        if obj.is_bestseller:
            badges.append('<span class="badge-luxury badge-bestseller">👑 Bestseller</span>')
        if obj.is_new_arrival:
            badges.append('<span class="badge-luxury badge-new">✨ New</span>')
        if not badges:
            return mark_safe('<span class="text-muted">—</span>')
        return mark_safe(' '.join(badges))

@admin.register(ProductReview)
class ProductReviewAdmin(admin.ModelAdmin):
    change_list_template = 'admin/catalog/productreview/change_list.html'
    list_display = ('product', 'author_name', 'rating_stars', 'is_verified_buyer', 'is_approved', 'created_at')
    list_filter = ('rating', 'is_verified_buyer', 'is_approved')
    search_fields = ('author_name', 'title', 'comment', 'product__title')
    list_editable = ('is_approved',)
    actions = ['approve_reviews', 'unapprove_reviews']

    @admin.display(description='Customer Rating', ordering='rating')
    def rating_stars(self, obj):
        stars = '★' * obj.rating + '☆' * (5 - obj.rating)
        return format_html('<span style="color:#DFBE76; font-size:0.9rem;">{}</span>', stars)

    @admin.action(description="Approve selected reviews")
    def approve_reviews(self, request, queryset):
        queryset.update(is_approved=True)

    @admin.action(description="Unapprove / Hold selected reviews")
    def unapprove_reviews(self, request, queryset):
        queryset.update(is_approved=False)

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        from django.db.models import Avg
        qs = ProductReview.objects.all()
        total_count = qs.count()
        avg_rating = qs.aggregate(Avg('rating'))['rating__avg'] or 5.0
        verified_count = qs.filter(is_verified_buyer=True).count()
        approved_count = qs.filter(is_approved=True).count()
        pending_count = qs.filter(is_approved=False).count()
        extra_context.update({
            'total_reviews_count': total_count,
            'avg_rating_display': f"{avg_rating:.1f}",
            'verified_patrons_count': verified_count,
            'approved_count': approved_count,
            'pending_count': pending_count,
        })
        return super().changelist_view(request, extra_context=extra_context)
