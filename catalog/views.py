from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponse, Http404
from django.db import OperationalError, ProgrammingError
from django.db.models import Q, Avg
from django.contrib import messages
from django.core.paginator import Paginator
from core.cache_utils import (
    get_cached_active_collections,
    get_cached_categories,
    get_cached_materials,
    mark_public_edge_cache,
)
from .models import Product, Category, CategoryThumbnail, Material, Collection, ProductReview, ensure_catalog_migrated
import json


def _find_by_slug_or_404(items, slug, label):
    match = next((item for item in items if item.slug == slug), None)
    if match is None:
        raise Http404(f"No {label} matches the given query.")
    return match


def product_list(request):
    products = (
        Product.objects.filter(is_available=True)
        .select_related('collection', 'category')
        .prefetch_related('images')
    )

    all_categories = get_cached_categories()
    all_materials = get_cached_materials()
    all_collections = get_cached_active_collections()

    # 1. Category Filter (Part Category: Screens, Batteries, Flex, Cameras, Tools)
    category_slug = request.GET.get('category')
    selected_category = None
    if category_slug:
        selected_category = _find_by_slug_or_404(all_categories, category_slug, 'Category')
        products = products.filter(category=selected_category)

    # 2. Material / Quality Grade Filter
    material_slug = request.GET.get('material')
    selected_material = None
    if material_slug:
        selected_material = _find_by_slug_or_404(all_materials, material_slug, 'Material')
        products = products.filter(materials=selected_material)

    # 3. Component Style / Type Filter
    style = request.GET.get('style')
    if style:
        products = products.filter(style=style)

    # 4. Collection / Device Brand Filter
    collection_slug = request.GET.get('collection')
    selected_collection = None
    if collection_slug:
        selected_collection = _find_by_slug_or_404(all_collections, collection_slug, 'Collection')
        products = products.filter(collection=selected_collection)

    # 5. Price Range Filter
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')
    if min_price:
        try:
            products = products.filter(price__gte=float(min_price))
        except ValueError:
            pass
    if max_price:
        try:
            products = products.filter(price__lte=float(max_price))
        except ValueError:
            pass

    # 6. Search Query (SKU, Model Compatibility, Part Name, Grade)
    search_query = request.GET.get('q', '').strip()
    if search_query:
        products = products.filter(
            Q(title__icontains=search_query) |
            Q(subtitle__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(karat_metal__icontains=search_query) |
            Q(gemstone__icontains=search_query) |
            Q(chain_length_or_size__icontains=search_query) |
            Q(sku__icontains=search_query)
        )

    # 7. Sorting
    sort_by = request.GET.get('sort', 'featured')
    if sort_by == 'price_asc':
        products = products.order_by('price')
    elif sort_by == 'price_desc':
        products = products.order_by('-price')
    elif sort_by == 'newest':
        products = products.order_by('-created_at')
    elif sort_by == 'rating':
        products = products.annotate(avg_rate=Avg('reviews__rating')).order_by('-avg_rate')
    else:
        products = products.order_by('-is_featured', '-created_at')

    paginator = Paginator(products, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    page_title = "Wholesale Phone Parts & Components"
    page_desc = "Browse OEM screens, zero-cycle batteries, charging flex cables, and micro-soldering tools for mobile repair shops."
    if selected_category:
        page_title = f"{selected_category.name} — Wholesale Parts"
        page_desc = selected_category.description or page_desc
    elif selected_material:
        page_title = f"{selected_material.name} Grade Parts"
    elif selected_collection:
        page_title = f"{selected_collection.name} Replacement Parts"
        page_desc = selected_collection.description or page_desc

    context = {
        'products': page_obj,
        'page_obj': page_obj,
        'total_count': page_obj.paginator.count,
        'all_categories': all_categories,
        'all_materials': all_materials,
        'all_collections': all_collections,
        'selected_category': selected_category,
        'selected_material': selected_material,
        'selected_collection': selected_collection,
        'selected_style': style,
        'selected_sort': sort_by,
        'min_price': min_price or '',
        'max_price': max_price or '',
        'search_query': search_query,
        'meta_title': f"{page_title} | Fixpare B2B Supply",
        'meta_description': page_desc[:160],
    }
    resp = render(request, 'catalog/product_list.html', context)
    return mark_public_edge_cache(request, resp, s_maxage=60, swr=300)


def category_products(request, category_slug):
    all_categories = get_cached_categories()
    category = _find_by_slug_or_404(all_categories, category_slug, 'Category')
    products = (
        Product.objects.filter(category=category, is_available=True)
        .select_related('collection', 'category')
        .prefetch_related('images')
    )

    sort_by = request.GET.get('sort', 'featured')
    if sort_by == 'price_asc':
        products = products.order_by('price')
    elif sort_by == 'price_desc':
        products = products.order_by('-price')
    elif sort_by == 'newest':
        products = products.order_by('-created_at')
    else:
        products = products.order_by('-is_featured', '-created_at')

    paginator = Paginator(products, 12)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        'category': category,
        'products': page_obj,
        'page_obj': page_obj,
        'total_count': page_obj.paginator.count,
        'selected_category': category,
        'all_categories': all_categories,
        'all_materials': get_cached_materials(),
        'all_collections': get_cached_active_collections(),
        'selected_sort': sort_by,
        'meta_title': category.meta_title or f"{category.name} | Fixpare B2B Supply",
        'meta_description': category.meta_description or f"Wholesale {category.name.lower()} for mobile repair shops with 6-month DOA warranty.",
    }
    resp = render(request, 'catalog/product_list.html', context)
    return mark_public_edge_cache(request, resp, s_maxage=60, swr=300)


def product_detail(request, slug):
    base_qs = Product.objects.select_related('collection', 'category').prefetch_related('images')
    if request.user.is_authenticated and request.user.is_staff:
        product = get_object_or_404(base_qs, slug=slug)
    else:
        product = get_object_or_404(base_qs, slug=slug, is_available=True)
    images = product._ordered_images()
    reviews = list(product.reviews.filter(is_approved=True))
    product._cached_approved_reviews = reviews
    related_products = list(
        Product.objects.filter(category=product.category, is_available=True)
        .exclude(id=product.id)
        .select_related('collection', 'category')
        .prefetch_related('images')[:4]
    )

    if request.method == 'POST' and 'submit_review' in request.POST:
        author_name = request.POST.get('author_name', '').strip()
        rating = request.POST.get('rating', '5')
        title = request.POST.get('title', '').strip()
        comment = request.POST.get('comment', '').strip()

        if author_name and title and comment:
            try:
                r_val = int(rating)
                if 1 <= r_val <= 5:
                    ProductReview.objects.create(
                        product=product,
                        user=request.user if request.user.is_authenticated else None,
                        author_name=author_name,
                        rating=r_val,
                        title=title,
                        comment=comment,
                        is_verified_buyer=request.user.is_authenticated,
                        is_approved=True
                    )
                    messages.success(request, "Thank you! Your technician feedback has been published.")
                    return redirect('catalog:product_detail', slug=product.slug)
            except ValueError:
                pass
        messages.error(request, "Please fill in all review fields.")

    image_urls = [img.image_url for img in images if img.image_url] or [product.primary_image]
    schema_data = {
        "@context": "https://schema.org/",
        "@type": "Product",
        "name": product.title,
        "image": image_urls,
        "description": product.meta_description or product.description[:200],
        "sku": product.sku,
        "mpn": product.sku,
        "brand": {
            "@type": "Brand",
            "name": product.collection.name if product.collection else "Fixpare"
        },
        "offers": {
            "@type": "Offer",
            "url": request.build_absolute_uri(product.get_absolute_url()),
            "priceCurrency": "USD",
            "price": str(product.price),
            "priceValidUntil": "2027-12-31",
            "itemCondition": "https://schema.org/NewCondition",
            "availability": "https://schema.org/InStock" if product.inventory > 0 else "https://schema.org/OutOfStock",
        },
        "aggregateRating": {
            "@type": "AggregateRating",
            "ratingValue": str(product.average_rating),
            "reviewCount": str(max(1, product.review_count))
        }
    }

    context = {
        'product': product,
        'images': images,
        'reviews': reviews,
        'related_products': related_products,
        'schema_json': json.dumps(schema_data),
        'meta_title': product.meta_title or f"{product.title} | Fixpare",
        'meta_description': product.meta_description or product.description[:160],
        'og_image': product.primary_image,
    }
    resp = render(request, 'catalog/product_detail.html', context)
    return mark_public_edge_cache(request, resp, s_maxage=60, swr=300)


def serve_category_thumbnail(request, category_id):
    """Serve DB-stored category thumbnail bytes cleanly for Vercel & local."""
    try:
        thumb = get_object_or_404(CategoryThumbnail, category_id=category_id)
    except (ProgrammingError, OperationalError):
        ensure_catalog_migrated()
        thumb = get_object_or_404(CategoryThumbnail, category_id=category_id)

    resp = HttpResponse(bytes(thumb.data), content_type=thumb.content_type or 'image/webp')
    resp['Cache-Control'] = 'public, max-age=86400, s-maxage=86400'
    return resp
