"""
Luckjary Atelier - E-Commerce Product & Collection Scraper Engine
Extracts product titles, descriptions, pricing, SKUs, variants, and high-res images
from Shopify stores, collections, WooCommerce, Schema.org JSON-LD, OpenGraph metadata, and custom HTML.
Zero mandatory external dependencies - uses standard library urllib with requests fallback.
"""

import json
import re
import urllib.parse
from html.parser import HTMLParser

# Safe import of requests (optional enhancement; standard library works independently)
try:
    import requests
except ImportError:
    requests = None

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,application/json,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Sec-Ch-Ua': '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    'Sec-Ch-Ua-Mobile': '?0',
    'Sec-Ch-Ua-Platform': '"Windows"',
}


JSON_HEADERS = {
    'User-Agent': HEADERS['User-Agent'],
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
}


def http_get(url, timeout=12, accept_json=False):
    """
    Robust HTTP GET with automatic fallback to Python standard library urllib.
    Ensures zero dependency crashes on Vercel / Serverless environments.
    """
    is_json_req = accept_json or '.json' in (url or '').lower()
    req_headers = JSON_HEADERS if is_json_req else HEADERS

    if requests is not None:
        try:
            session = requests.Session()
            resp = session.get(url, headers=req_headers, timeout=timeout)
            if resp.status_code == 200:
                if not resp.encoding or resp.encoding.lower() == 'iso-8859-1':
                    resp.encoding = resp.apparent_encoding or 'utf-8'
                return resp.text, 200
            elif resp.status_code == 429:
                # Never hammer a rate-limited endpoint a second time with urllib
                return "", 429
            elif resp.status_code in (403, 404, 430, 503):
                # Try urllib fallback before giving up
                pass
        except Exception:
            pass

    # Standard library fallback (zero external dependencies)
    import urllib.request
    import ssl
    import gzip
    import zlib
    import io

    req = urllib.request.Request(url, headers=req_headers)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            code = r.status
            raw = r.read()
            enc = (r.headers.get('Content-Encoding') or '').lower()
            if 'gzip' in enc:
                try:
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                except Exception:
                    pass
            elif 'deflate' in enc:
                try:
                    raw = zlib.decompress(raw)
                except Exception:
                    pass
            charset = r.headers.get_content_charset() or 'utf-8'
            try:
                text = raw.decode(charset)
            except Exception:
                text = raw.decode('utf-8', errors='ignore')
            return text, code
    except Exception as e:
        return "", getattr(e, 'code', 500)


class FastMetaHTMLParser(HTMLParser):
    """
    Lightweight HTML parser to extract:
    - <title> and <h1>
    - <meta> tags (og:*, twitter:*, product:*, description)
    - <script type="application/ld+json"> blocks
    - <img> tags with src, data-src, srcset
    - Breadcrumb navigation labels (categories/collections)
    """
    def __init__(self):
        super().__init__()
        self.title = ""
        self.in_title = False
        self.in_h1 = False
        self.h1 = ""
        self.meta_tags = {}
        self.json_ld_scripts = []
        self.in_json_ld = False
        self.current_json_ld = []
        self.images = []
        self.breadcrumbs = []
        self._breadcrumb_depth = 0
        self._in_breadcrumb_link = False
        self._current_breadcrumb = []

    def handle_starttag(self, tag, attrs):
        attr_dict = {k.lower(): v for k, v in attrs if v is not None}

        if self._breadcrumb_depth > 0:
            self._breadcrumb_depth += 1
            if tag == 'a':
                self._in_breadcrumb_link = True
                self._current_breadcrumb = []
        else:
            cls = (attr_dict.get('class') or '').lower()
            aria = (attr_dict.get('aria-label') or '').lower()
            role = (attr_dict.get('role') or '').lower()
            if (tag in ('nav', 'ol', 'ul', 'div') and (
                'breadcrumb' in aria or re.search(r'\bbreadcrumbs?\b', cls)
                or (role == 'navigation' and 'crumb' in aria)
            )):
                self._breadcrumb_depth = 1

        if tag == 'title' and not self.title:
            self.in_title = True
        elif tag == 'h1' and not self.h1:
            self.in_h1 = True
        elif tag == 'meta':
            prop = attr_dict.get('property', '').lower() or attr_dict.get('name', '').lower()
            content = attr_dict.get('content', '')
            if prop and content:
                if prop not in self.meta_tags:
                    self.meta_tags[prop] = content
                elif isinstance(self.meta_tags[prop], list):
                    self.meta_tags[prop].append(content)
                else:
                    self.meta_tags[prop] = [self.meta_tags[prop], content]
        elif tag == 'script':
            script_type = attr_dict.get('type', '').lower().strip()
            if script_type == 'application/ld+json':
                self.in_json_ld = True
                self.current_json_ld = []
        elif tag == 'img':
            src = attr_dict.get('data-zoom-image') or attr_dict.get('data-highres') or attr_dict.get('data-large-image') or attr_dict.get('data-src') or attr_dict.get('src')
            srcset = attr_dict.get('srcset')
            alt = attr_dict.get('alt', '')
            if srcset:
                candidates = [s.strip().split() for s in srcset.split(',') if s.strip()]
                if candidates:
                    src = candidates[-1][0]
            if src and not src.startswith('data:') and not src.endswith('.svg') and not src.endswith('.gif'):
                self.images.append({'src': src, 'alt': alt})

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        elif tag == 'h1':
            self.in_h1 = False
        elif tag == 'script' and self.in_json_ld:
            self.in_json_ld = False
            raw = "".join(self.current_json_ld).strip()
            if raw:
                self.json_ld_scripts.append(raw)

        if self._breadcrumb_depth > 0:
            if tag == 'a' and self._in_breadcrumb_link:
                self._in_breadcrumb_link = False
                label = re.sub(r'\s+', ' ', ''.join(self._current_breadcrumb)).strip()
                if label:
                    self.breadcrumbs.append(label)
                self._current_breadcrumb = []
            self._breadcrumb_depth = max(0, self._breadcrumb_depth - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self.in_h1:
            self.h1 += data
        elif self.in_json_ld:
            self.current_json_ld.append(data)
        if self._in_breadcrumb_link and data:
            self._current_breadcrumb.append(data)


def clean_price(val):
    """Parses numeric price from various string formats (e.g. '$1,299.00', '₹ 95,000')"""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    val_str = str(val).strip()
    match = re.search(r'[\d,]+(?:\.\d+)?', val_str)
    if match:
        num_str = match.group(0).replace(',', '')
        try:
            return float(num_str)
        except ValueError:
            return None
    return None


BLOCKED_SUPPLIER_BRAND_RE = re.compile(
    r'(?:https?://)?(?:www\.)?spare\s*lelo(?:\.(?:shop|com|in|net|org))?',
    re.IGNORECASE,
)


def is_blocked_supplier_brand(value):
    """Returns True if a brand/vendor/collection name matches a blocked source storefront (e.g. Spare Lelo)."""
    if not value:
        return False
    return bool(BLOCKED_SUPPLIER_BRAND_RE.search(str(value)))


def strip_supplier_branding(text):
    """Removes source storefront branding (e.g. 'Spare Lelo', 'sparelelo.shop', 'Curated from Spare Lelo')."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = re.sub(
        r'\b(?:curated|sourced|imported|by)\s+(?:from\s+)?spare\s*lelo(?:\.(?:shop|com|in|net|org))?\b\.?',
        '',
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = BLOCKED_SUPPLIER_BRAND_RE.sub('', cleaned)
    cleaned = re.sub(r'\(\s*\)', '', cleaned)
    cleaned = re.sub(r'\s+([.,;:])', r'\1', cleaned)
    cleaned = re.sub(r'\s+[\|\-–—•·]\s*$', '', cleaned)
    cleaned = re.sub(r'^\s*[\|\-–—•·]\s+', '', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    return cleaned


def clean_html_text(html_text):
    """Strips HTML tags and normalizes whitespace."""
    if not html_text:
        return ""
    text = re.sub(r'<[^>]+>', ' ', html_text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def absolute_url(base_url, link):
    """Resolves relative URLs against base URL."""
    if not link:
        return ""
    if link.startswith('//'):
        return 'https:' + link
    if link.startswith(('http://', 'https://')):
        return link
    if base_url:
        return urllib.parse.urljoin(base_url, link)
    return link


JEWELRY_KEYWORDS_RE = re.compile(
    r'\b(rings?|necklaces?|pendants?|chains?|bracelets?|bangles?|cuffs?|earrings?|studs?|huggies?|hoops?|'
    r'chokers?|anklets?|jewelry|jewellery|joaillerie|solitaire|pav[eé]|bridal|wedding\s*band|'
    r'sterling\s*silver|925\s*silver|karat|14k|18k|22k|24k|vermeil|platinum|diamond|moissanite|'
    r'cubic\s*zirconia|zirconia|sapphire|emerald|ruby|amethyst|opal|pearl|topaz|garnet|carat)\b',
    re.IGNORECASE,
)

NON_JEWELRY_KEYWORDS_RE = re.compile(
    r'\b(mobile|phones?|smartphones?|spares?|spare\s*parts?|display|lcd|amoled|oled|touchscreen|'
    r'touch\s*screen|digitizer|battery|batteries|charging\s*port|flex\s*cable|pcb|motherboard|'
    r'logic\s*board|speaker|buzzer|ringer|earpiece|mic|microphone|sim\s*tray|back\s*panel|back\s*cover|'
    r'housing|bezel|camera\s*lens|camera\s*module|fingerprint|repair|tools?|charger|adapter|cable|usb|'
    r'type-c|power\s*bank|earbuds|headphones?|laptop|tablet|ipad|macbook|tempered\s*glass|screen\s*guard|'
    r'vivo|samsung|oppo|realme|xiaomi|redmi|poco|iphone|oneplus|motorola|nokia|pixel|infinix|tecno|itel|'
    r'all\s*parts|replacement\s*parts?)\b',
    re.IGNORECASE,
)


def infer_product_classification(
    title='',
    product_type='',
    tags=None,
    description='',
    brand='',
    options=None,
    variants=None,
    source_url='',
    raw_material='',
):
    """
    Infers product domain (jewelry vs non-jewelry), category name, and appropriate
    specification labels/values from scraped product metadata.
    """
    tags_list = tags if isinstance(tags, list) else ([tags] if tags else [])
    tags_text = ' '.join(str(t) for t in tags_list)
    primary_text = f"{title} {product_type} {tags_text} {source_url}".strip()
    secondary_text = f"{primary_text} {description[:500]}".strip()

    has_non_jewelry_primary = bool(NON_JEWELRY_KEYWORDS_RE.search(primary_text))
    has_jewelry_primary = bool(JEWELRY_KEYWORDS_RE.search(primary_text))
    has_non_jewelry_any = has_non_jewelry_primary or bool(NON_JEWELRY_KEYWORDS_RE.search(secondary_text))
    has_jewelry_any = has_jewelry_primary or bool(JEWELRY_KEYWORDS_RE.search(secondary_text))

    is_jewelry = has_jewelry_any and not has_non_jewelry_primary and not (has_non_jewelry_any and not has_jewelry_primary)

    clean_prod_type = re.sub(r'\s+', ' ', str(product_type or '')).strip()
    lower_primary = primary_text.lower()
    lower_all = secondary_text.lower()

    if is_jewelry:
        if any(k in lower_primary for k in ('necklace', 'pendant', 'chain', 'choker')):
            category_name = 'Necklaces'
        elif any(k in lower_primary for k in ('bracelet', 'bangle', 'cuff', 'anklet')):
            category_name = 'Bracelets'
        elif any(k in lower_primary for k in ('earring', 'stud', 'huggie', 'hoop')):
            category_name = 'Earrings'
        elif any(k in lower_primary for k in ('ring', 'band', 'solitaire')):
            category_name = 'Rings'
        elif clean_prod_type:
            category_name = clean_prod_type.title()
        else:
            category_name = 'Rings'

        metal_source = f"{raw_material} {lower_all}"
        if 'platinum' in metal_source:
            material_primary = 'Platinum'
        elif '18k' in metal_source and 'rose gold' in metal_source:
            material_primary = '18K Rose Gold'
        elif '18k' in metal_source and 'white gold' in metal_source:
            material_primary = '18K White Gold'
        elif '18k' in metal_source:
            material_primary = '18K Solid Gold'
        elif '14k' in metal_source and 'rose gold' in metal_source:
            material_primary = '14K Rose Gold'
        elif '14k' in metal_source and 'white gold' in metal_source:
            material_primary = '14K White Gold'
        elif '14k' in metal_source:
            material_primary = '14K Solid Gold'
        elif 'vermeil' in metal_source:
            material_primary = '18K Gold Vermeil on 925 Silver'
        elif 'titanium' in metal_source:
            material_primary = 'Titanium'
        elif 'stainless steel' in metal_source:
            material_primary = 'Stainless Steel'
        elif raw_material and str(raw_material).strip():
            material_primary = str(raw_material).strip()[:120]
        else:
            material_primary = '925 Sterling Silver'

        if 'moissanite' in lower_all:
            material_secondary = 'Moissanite'
        elif 'lab' in lower_all and 'diamond' in lower_all:
            material_secondary = 'Lab-Grown Diamond'
        elif 'diamond' in lower_all:
            material_secondary = 'Diamond'
        elif 'sapphire' in lower_all:
            material_secondary = 'Sapphire'
        elif 'emerald' in lower_all:
            material_secondary = 'Emerald'
        elif 'ruby' in lower_all:
            material_secondary = 'Ruby'
        elif 'pearl' in lower_all:
            material_secondary = 'Freshwater Pearl'
        elif 'opal' in lower_all:
            material_secondary = 'Opal'
        elif 'amethyst' in lower_all:
            material_secondary = 'Amethyst'
        else:
            material_secondary = '5A Flawless Cubic Zirconia (CZ)'

        spec_primary_label = 'Precious Metal'
        spec_secondary_label = 'Gemstone Specification'
    else:
        if clean_prod_type:
            category_name = clean_prod_type.title()
        elif re.search(r'\b(case|cover|tempered\s*glass|screen\s*guard|charger|adapter|cable|earbuds|headphone|power\s*bank)\b', lower_all):
            category_name = 'Mobile Accessories'
        elif re.search(r'\b(mobile|phone|smartphone|spare|parts?|display|lcd|amoled|battery|flex|repair|vivo|samsung|oppo|realme|xiaomi|redmi|iphone|oneplus)\b', lower_all):
            category_name = 'Mobile Parts'
        elif re.search(r'\b(laptop|tablet|computer|electronics|pcb|motherboard)\b', lower_all):
            category_name = 'Electronics'
        else:
            category_name = 'General Merchandise'

        if clean_prod_type:
            material_primary = clean_prod_type[:120]
        elif brand and not is_blocked_supplier_brand(brand):
            material_primary = f"{brand} ({category_name})"[:120]
        else:
            material_primary = category_name[:120]

        opt_summary = []
        if isinstance(options, list):
            for opt in options:
                vals = opt.get('values') if isinstance(opt, dict) else None
                if isinstance(vals, list) and vals:
                    opt_summary.extend(str(v).strip() for v in vals[:4] if str(v).strip() and str(v).strip().lower() != 'default title')
        if not opt_summary and isinstance(variants, list):
            opt_summary = [
                str(v.get('title')).strip()
                for v in variants[:4]
                if isinstance(v, dict) and v.get('title') and str(v.get('title')).strip().lower() != 'default title'
            ]

        if opt_summary:
            deduped = list(dict.fromkeys(opt_summary))
            spec_text = f"{title} — {', '.join(deduped[:4])}" if title else ', '.join(deduped[:4])
            material_secondary = spec_text[:150]
        elif title:
            material_secondary = f"{title} Compatible"[:150]
        else:
            material_secondary = ''

        spec_primary_label = 'Product Type / Build'
        spec_secondary_label = 'Compatibility / Specs'

    return {
        'is_jewelry': is_jewelry,
        'category_name': category_name,
        'material_primary': material_primary,
        'material_secondary': material_secondary,
        'spec_primary_label': spec_primary_label,
        'spec_secondary_label': spec_secondary_label,
    }


GENERIC_COLLECTION_HANDLES = {
    'all', 'all-products', 'frontpage', 'home', 'shop', 'shop-all', 'products',
    'catalog', 'catalogue', 'store', 'collection', 'pasted-collection',
    'shopify-csv-export', 'featured', 'featured-products', 'best-sellers',
    'bestsellers', 'new-arrivals',
}

GENERIC_BREADCRUMB_LABELS = {
    'home', 'shop', 'store', 'all', 'all products', 'products', 'catalog',
    'catalogue', 'collections', 'categories', 'frontpage',
}


def _slug_handle(name):
    return re.sub(r'[^a-z0-9]+', '-', str(name or '').lower()).strip('-')


def _clean_breadcrumb_items(raw_items, product_title=''):
    """Deduplicates and removes generic nav labels & the product's own title from breadcrumbs."""
    title_norm = re.sub(r'\s+', ' ', str(product_title or '')).strip().lower()
    cleaned = []
    seen = set()
    for item in (raw_items or []):
        label = re.sub(r'\s+', ' ', str(item or '')).strip()
        if not label:
            continue
        low = label.lower()
        if low in GENERIC_BREADCRUMB_LABELS:
            continue
        if title_norm and (low == title_norm or (len(title_norm) > 8 and title_norm in low)):
            continue
        if low in seen:
            continue
        seen.add(low)
        cleaned.append(label)
    return cleaned


def _extract_json_ld_breadcrumbs(scripts_list):
    """Extracts breadcrumb label names from Schema.org BreadcrumbList JSON-LD blocks."""
    labels = []
    for raw in (scripts_list or []):
        try:
            data = json.loads(raw)
        except Exception:
            continue
        nodes = data if isinstance(data, list) else (
            data.get('@graph', []) if isinstance(data, dict) and isinstance(data.get('@graph'), list) else [data]
        )
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get('@type') == 'BreadcrumbList' and isinstance(node.get('itemListElement'), list):
                sorted_els = sorted(
                    [el for el in node['itemListElement'] if isinstance(el, dict)],
                    key=lambda el: el.get('position') if isinstance(el.get('position'), (int, float)) else 999,
                )
                for el in sorted_els:
                    item_obj = el.get('item')
                    name = el.get('name') or (item_obj.get('name') if isinstance(item_obj, dict) else '')
                    if name:
                        labels.append(str(name).strip())
    return labels


def _is_generic_collection(handle='', title=''):
    h = _slug_handle(handle or title)
    return (not h) or (h in GENERIC_COLLECTION_HANDLES)


def _derive_taxonomy_fields(
    product_type='',
    category_name='',
    collections=None,
    collection_handles=None,
    breadcrumbs=None,
    brand='',
    source_collection_title='',
    source_collection_handle='',
):
    """Builds standardized category/collection metadata attached to every scraped product."""
    col_titles = []
    col_handles = []
    seen_handles = set()

    def _add_col(title_val, handle_val=''):
        t = re.sub(r'\s+', ' ', str(title_val or '')).strip()
        h = _slug_handle(handle_val or t)
        if not t and h:
            t = h.replace('-', ' ').title()
        if not t or not h:
            return
        if h in seen_handles:
            return
        seen_handles.add(h)
        col_titles.append(t)
        col_handles.append(h)

    if isinstance(collections, list):
        for idx, c in enumerate(collections):
            if isinstance(c, dict):
                _add_col(c.get('title') or c.get('name'), c.get('handle') or c.get('slug'))
            elif c:
                h_hint = collection_handles[idx] if isinstance(collection_handles, list) and idx < len(collection_handles) else ''
                _add_col(c, h_hint)
    elif isinstance(collections, str) and collections.strip():
        for part in re.split(r'[;|,]+', collections):
            _add_col(part)

    if source_collection_title or source_collection_handle:
        if not _is_generic_collection(source_collection_handle, source_collection_title):
            _add_col(source_collection_title or source_collection_handle.replace('-', ' ').title(), source_collection_handle)

    clean_crumbs = _clean_breadcrumb_items(breadcrumbs or [])
    for cr in clean_crumbs:
        if not _is_generic_collection(cr, cr):
            _add_col(cr)

    specific_cols = [
        (t, h) for t, h in zip(col_titles, col_handles)
        if not _is_generic_collection(h, t)
    ]
    primary_collection = specific_cols[0][0] if specific_cols else ''

    # Build category list preserving specificity (product_type / breadcrumb / inferred category)
    categories = []
    seen_cats = set()
    for c_cand in ([product_type] + clean_crumbs + [category_name]):
        label = re.sub(r'\s+', ' ', str(c_cand or '')).strip()
        if not label:
            continue
        low = label.lower()
        if low in seen_cats:
            continue
        seen_cats.add(low)
        categories.append(label)

    return {
        'collections': col_titles,
        'collection_handles': col_handles,
        'collection_name': primary_collection,
        'categories': categories,
        'breadcrumbs': clean_crumbs,
    }


def _build_shopify_paginated_url(base_url, page_num=1, limit=250):
    """Normalizes a Shopify JSON endpoint URL with limit=250 and page={page_num}."""
    parsed = urllib.parse.urlparse(base_url)
    query_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    query_params['limit'] = [str(limit)]
    query_params['page'] = [str(page_num)]
    new_query = urllib.parse.urlencode(query_params, doseq=True)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))


def _http_get_json_with_retry(url, timeout=15, allow_429_retry=True):
    """Fetches JSON with optional backoff retry on 429 rate-limiting."""
    import time
    last_code = 500
    attempts = 2 if allow_429_retry else 1
    for attempt in range(attempts):
        body, code = http_get(url, timeout=timeout)
        last_code = code
        if code == 200 and body:
            try:
                return json.loads(body), 200
            except Exception:
                return None, code
        if code == 429 and allow_429_retry and attempt == 0:
            time.sleep(1.5)
            continue
        return None, code
    return None, last_code


def _detect_currency_from_html(html):
    if not html:
        return None
    m = (
        re.search(r'Shopify\.currency\s*=\s*\{[^}]*"active"\s*:\s*"([A-Z]{3})"', html)
        or re.search(r'window\.ShopifyAnalytics\.meta\.currency\s*=\s*[\'"]([A-Z]{3})[\'"]', html)
        or re.search(r'"currencyCode"\s*:\s*"([A-Z]{3})"', html)
    )
    return m.group(1).upper() if m else None


def _is_inr_url(url_str):
    u = (url_str or '').lower()
    return ('.in' in u or 'sparelelo' in u or 'india' in u)


def _fetch_shopify_collection_page(base_json_url, col_handle, target_url, domain, page_num=1, limit=250, currency_override=None, return_error=False):
    """Fetches a single page (up to `limit` items) of a Shopify products/collection JSON endpoint."""
    paged_url = _build_shopify_paginated_url(base_json_url, page_num=page_num, limit=limit)
    data, code = _http_get_json_with_retry(paged_url, allow_429_retry=False)
    if code != 200 or not isinstance(data, dict) or 'products' not in data:
        if return_error:
            return {
                'success': False,
                'retryable': code in (429, 500, 502, 503, 504),
                'http_status': code,
                'error': f"Shopify JSON endpoint returned HTTP {code} on page {page_num}.",
            }
        return None

    prods = data.get('products') or []
    if not prods:
        if page_num > 1:
            col_name = col_handle.replace('-', ' ').title()
            return {
                'success': True,
                'is_collection': True,
                'title': col_name,
                'collection_title': col_name,
                'collection_handle': col_handle,
                'collection_total': 0,
                'total_variants_count': 0,
                'collection_products': [],
                'has_more': False,
                'next_page': None,
                'page': page_num,
                'page_limit': limit,
                'resolved_json_url': base_json_url,
            }
        return None

    res = parse_shopify_collection(prods, col_handle, target_url, domain, currency_override=currency_override)
    has_more = len(prods) >= limit
    res['has_more'] = has_more
    res['next_page'] = page_num + 1 if has_more else None
    res['page'] = page_num
    res['page_limit'] = limit
    res['resolved_json_url'] = base_json_url
    return res


def _fetch_all_shopify_pages(base_json_url, col_handle, target_url, domain, max_pages=100, limit=250, currency_override=None):
    """Fetches all available pages from a Shopify collection/store JSON endpoint."""
    all_products = []
    seen_keys = set()
    curr_page = 1

    while curr_page <= max_pages:
        paged_url = _build_shopify_paginated_url(base_json_url, page_num=curr_page, limit=limit)
        data, code = _http_get_json_with_retry(paged_url)
        if code != 200 or not isinstance(data, dict):
            break
        prods = data.get('products') or []
        if not prods:
            break

        new_added = 0
        for p in prods:
            key = p.get('id') or p.get('handle') or p.get('title')
            if key is not None and key in seen_keys:
                continue
            if key is not None:
                seen_keys.add(key)
            all_products.append(p)
            new_added += 1

        if new_added == 0 or len(prods) < limit:
            break
        curr_page += 1

    if all_products:
        res = parse_shopify_collection(all_products, col_handle, target_url, domain, currency_override=currency_override)
        res['has_more'] = False
        res['next_page'] = None
        res['page'] = 1
        res['page_limit'] = limit
        res['resolved_json_url'] = base_json_url
        return res
    return None


def _is_collection_url(url):
    """Returns True if the URL path clearly targets a multi-product collection or catalog listing."""
    if not url:
        return False
    try:
        path = (urllib.parse.urlparse(url).path or '').rstrip('/').lower()
    except Exception:
        return False
    if re.search(r'/products/[^/?#]+', path):
        return False
    return bool(
        re.search(r'/collections(?:/[^/?#]+)?$', path)
        or path.endswith('/products')
        or '/product-category/' in path
        or path.endswith('/shop')
    )


def _alternate_hosts(netloc):
    """Returns [netloc] plus non-www/www variant if applicable."""
    hosts = [netloc]
    if netloc.startswith('www.'):
        hosts.append(netloc[4:])
    elif '.' in netloc and not netloc.endswith('.myshopify.com') and ':' not in netloc:
        hosts.append(f"www.{netloc}")
    return hosts


def try_shopify_endpoints(target_url, page=None, limit=250, currency_override=None, display_domain=None, resolved_json_url=None):
    """
    Detects and extracts from Shopify store endpoints:
    1. Product URLs (/products/{handle}, including /collections/{col}/products/{handle}) -> /products/{handle}.json
    2. Collection URLs (/collections/{handle} or /collections) -> {domain}/collections/{handle}/products.json
    3. Direct JSON URLs (/products.json, /collections/.../products.json)
    4. Shopify Admin URLs (admin.shopify.com/store/{handle} or {handle}.myshopify.com/admin)
    5. Storefront catalog/root URLs (/, /products, /collections) -> {domain}/products.json

    When `page` is an integer (>= 1), fetches only that single `limit`-item page and returns
    `has_more`/`next_page` metadata so the caller can auto-paginate across all products
    without hitting serverless timeouts or payload size limits.
    """
    try:
        parsed = urllib.parse.urlparse(target_url)
        netloc = parsed.netloc
        scheme = parsed.scheme or 'https'
        path = parsed.path or ''
        trimmed_path = path.rstrip('/')
        req_limit = max(10, min(250, int(limit or 250)))
        eff_currency = currency_override or ('INR' if _is_inr_url(target_url) else None)
        eff_domain = display_domain or netloc

        def fetch_collection(base_json_url, col_handle, domain):
            out_domain = display_domain or domain
            if page is not None:
                res = _fetch_shopify_collection_page(
                    base_json_url, col_handle, target_url, out_domain,
                    page_num=page, limit=req_limit, currency_override=eff_currency,
                    return_error=True,
                )
                if res and res.get('success'):
                    return res
                # On HTTP 429 rate limit, surface retryable 429 immediately instead of hammering smaller limits
                if res and res.get('http_status') == 429:
                    return res
                # On timeout/5xx/payload error on page 1, step down limit gently
                if page == 1 and req_limit > 50:
                    for fallback_lim in ([125, 50] if req_limit > 125 else [50]):
                        res_fb = _fetch_shopify_collection_page(
                            base_json_url, col_handle, target_url, out_domain,
                            page_num=1, limit=fallback_lim, currency_override=eff_currency,
                            return_error=True,
                        )
                        if res_fb and res_fb.get('success'):
                            return res_fb
                        if res_fb and res_fb.get('http_status') == 429:
                            return res_fb
                return None
            return _fetch_all_shopify_pages(
                base_json_url, col_handle, target_url, out_domain,
                limit=req_limit, currency_override=eff_currency,
            )

        # Direct pinned JSON endpoint from page 1 pagination — never fall back to HTML
        if resolved_json_url:
            col_match = re.search(r'/collections/([^/?#]+)', path)
            col_handle = col_match.group(1) if col_match else 'all'
            out_domain = display_domain or netloc
            return _fetch_shopify_collection_page(
                resolved_json_url,
                col_handle,
                target_url,
                out_domain,
                page_num=page or 1,
                limit=req_limit,
                currency_override=eff_currency,
                return_error=True,
            )

        # Case 1: Single Product URL (e.g. /products/ring-name or /collections/rings/products/ring-name)
        prod_match = re.search(r'/products/([^/?#]+)', path)
        if prod_match and not path.endswith('.json'):
            prod_handle = prod_match.group(1)
            for host in _alternate_hosts(netloc):
                prod_json_url = f"{scheme}://{host}/products/{prod_handle}.json"
                data, code = _http_get_json_with_retry(prod_json_url)
                if code == 200 and isinstance(data, dict) and 'product' in data:
                    res = parse_shopify_product_dict(data['product'], target_url, currency_override=eff_currency)
                    res['has_more'] = False
                    return res

        # Case 2: Collection URL (e.g. /collections/samsung-repair or /collections/all-products)
        col_match = re.search(r'/collections/([^/?#]+)', path)
        if col_match and not path.endswith('.json'):
            col_handle = col_match.group(1)
            candidates = []
            for host in _alternate_hosts(netloc):
                candidates.append((f"{scheme}://{host}/collections/{col_handle}/products.json", col_handle, host))
            if col_handle in ('all', 'all-products'):
                candidates.append((f"{scheme}://{netloc}/products.json", col_handle, netloc))
            for cand_url, handle_val, host in candidates:
                res = fetch_collection(cand_url, handle_val, host)
                if res:
                    return res

        # Case 3: Direct JSON URL (e.g. /products.json or /collections/all/products.json)
        if path.endswith('.json'):
            col_from_json = re.search(r'/collections/([^/]+)/products\.json', path)
            col_handle = col_from_json.group(1) if col_from_json else 'all'
            if path.endswith('/products.json'):
                res = fetch_collection(target_url, col_handle, netloc)
                if res:
                    return res
            else:
                data, code = _http_get_json_with_retry(target_url)
                if code == 200 and isinstance(data, dict):
                    if 'product' in data:
                        res = parse_shopify_product_dict(data['product'], target_url)
                        res['has_more'] = False
                        return res
                    elif 'products' in data:
                        res = fetch_collection(target_url, 'collection', netloc)
                        if res:
                            return res

        # Case 4: Shopify Admin URL (e.g. admin.shopify.com/store/repairindi/... or repairindi.myshopify.com/admin/...)
        admin_match = re.search(r'admin\.shopify\.com/store/([^/?#]+)', target_url) or re.search(r'([^/?#]+)\.myshopify\.com/admin', target_url)
        if admin_match:
            store_handle = admin_match.group(1)
            store_domain = f"{store_handle}.myshopify.com"
            public_candidates = [
                f"https://{store_domain}/collections/all/products.json",
                f"https://{store_domain}/products.json",
            ]
            for cand_url in public_candidates:
                res = fetch_collection(cand_url, 'all', store_domain)
                if res:
                    return res

            if page is None or page <= 1:
                return {
                    'success': False,
                    'error': f"The URL entered is a private Shopify Admin URL ('admin.shopify.com/store/{store_handle}'). External scrapers cannot access password-protected merchant dashboards. Please use the public storefront URL (e.g. https://{store_handle}.myshopify.com/products or your public storefront domain), or click 'Advanced: Paste HTML / JSON Source'."
                }
            return None

        # Case 5: Storefront root (/, /products, /collections) -> try Shopify store catalog endpoints
        if trimmed_path in ('', '/products', '/collections'):
            store_candidates = [
                f"{scheme}://{netloc}/products.json",
                f"{scheme}://{netloc}/collections/all/products.json",
            ]
            for cand_url in store_candidates:
                res = fetch_collection(cand_url, 'all', netloc)
                if res:
                    return res
    except Exception:
        pass
    return None


def parse_shopify_collection(products_list, col_handle, source_url, domain, currency_override=None):
    """
    Parses a Shopify collection into:
    - Complete list of all collection products with variants, SKUs, images, and category/collection metadata
    - Primary product for studio view
    - Aggregate metrics (total items, total variants)
    """
    col_name = col_handle.replace('-', ' ').title()
    col_context = {'title': col_name, 'handle': col_handle} if not _is_generic_collection(col_handle, col_name) else None

    formatted_products = []
    total_variants_count = 0
    for p in products_list:
        parsed = parse_shopify_product_dict(
            p,
            f"https://{domain}/products/{p.get('handle', '')}",
            currency_override=currency_override,
            collection_context=col_context,
        )
        formatted_products.append(parsed)
        total_variants_count += len(parsed.get('variants', []))

    primary = dict(formatted_products[0]) if formatted_products else {}

    primary['is_collection'] = True
    primary['collection_title'] = col_name
    primary['collection_handle'] = col_handle
    primary['collection_total'] = len(formatted_products)
    primary['total_variants_count'] = total_variants_count
    primary['collection_products'] = formatted_products
    primary['source_type'] = f"Shopify Collection ({len(formatted_products)} items, {total_variants_count} variants)"
    return primary


def parse_shopify_product_dict(prod, source_url, currency_override=None, collection_context=None):
    """Formats Shopify JSON dictionary into standardized Fixpare scraper output."""
    title = prod.get('title', '')
    body_html = prod.get('body_html', '') or ''
    description = strip_supplier_branding(clean_html_text(body_html))
    raw_vendor = (prod.get('vendor', '') or '').strip()
    vendor = '' if is_blocked_supplier_brand(raw_vendor) else strip_supplier_branding(raw_vendor)
    product_type = strip_supplier_branding(prod.get('product_type', '') or '')
    tags = prod.get('tags', [])
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(',') if t.strip()]
    tags = [t for t in tags if not is_blocked_supplier_brand(t)]

    # Variants
    variants = []
    min_price = None
    max_price = None
    compare_at_price = None

    slug_part = prod.get('handle') or re.sub(r'[^A-Za-z0-9]', '', title)[:8].upper()
    atelier_sku = f"LCK-SCR-{slug_part.upper().replace('_', '-')[:14]}"

    for i, v in enumerate(prod.get('variants', [])):
        v_price = clean_price(v.get('price'))
        v_comp = clean_price(v.get('compare_at_price'))
        # Extract raw Shopify variant SKU accurately (preserving model numbers, warehouse codes, slashes, etc.)
        v_sku = str(v.get('sku') or '').strip()
        v_title = v.get('title') or ''
        v_avail = v.get('available', True)

        if v_price is not None:
            if min_price is None or v_price < min_price:
                min_price = v_price
            if max_price is None or v_price > max_price:
                max_price = v_price

        if compare_at_price is None and v_comp:
            compare_at_price = v_comp

        variants.append({
            'title': v_title,
            'sku': v_sku if v_sku else f"{atelier_sku}-V{i+1}",
            'price': v_price,
            'compare_at_price': v_comp,
            'available': v_avail,
            'option1': v.get('option1'),
            'option2': v.get('option2'),
            'option3': v.get('option3'),
        })

    # Images
    images = []
    for img in prod.get('images', []):
        src = img.get('src') or ''
        if src:
            images.append({
                'src': absolute_url(source_url, src),
                'alt': img.get('alt') or title,
                'width': img.get('width'),
                'height': img.get('height')
            })

    # Options (e.g. Size, Color, Metal, Item)
    options = []
    for opt in prod.get('options', []):
        options.append({
            'name': opt.get('name', ''),
            'values': opt.get('values', [])
        })

    # Primary SKU: Use raw variant SKU from Shopify if available; otherwise use atelier SKU
    first_sku = ''
    for v in variants:
        if v.get('sku') and not v['sku'].startswith(atelier_sku):
            first_sku = v['sku']
            break
    if not first_sku and variants and variants[0].get('sku'):
        first_sku = variants[0]['sku']
    if not first_sku:
        first_sku = atelier_sku

    # Featured primary price: match the live store's featured variant price (e.g. Display)
    first_var_price = variants[0]['price'] if (variants and variants[0].get('price') is not None) else None
    primary_price = first_var_price if first_var_price is not None else (min_price or 0.0)

    if currency_override:
        currency = str(currency_override).upper()
    else:
        currency = 'INR' if _is_inr_url(source_url) else 'USD'

    classification = infer_product_classification(
        title=title,
        product_type=product_type,
        tags=tags,
        description=description,
        brand=vendor,
        options=options,
        variants=variants,
        source_url=source_url,
    )

    # Detect collection hint from product URL path (/collections/{col}/products/{handle}) or explicit payload/context
    url_col_match = re.search(r'/collections/([^/?#]+)/products/', source_url or '')
    url_col_handle = url_col_match.group(1) if url_col_match else ''
    explicit_cols = prod.get('collections') if isinstance(prod.get('collections'), (list, str)) else []
    ctx_title = collection_context.get('title', '') if isinstance(collection_context, dict) else ''
    ctx_handle = collection_context.get('handle', '') if isinstance(collection_context, dict) else ''
    if not ctx_handle and url_col_handle and not _is_generic_collection(url_col_handle):
        ctx_handle = url_col_handle
        ctx_title = url_col_handle.replace('-', ' ').title()

    taxonomy = _derive_taxonomy_fields(
        product_type=product_type,
        category_name=classification['category_name'],
        collections=explicit_cols,
        breadcrumbs=prod.get('breadcrumbs') if isinstance(prod.get('breadcrumbs'), list) else None,
        brand=vendor,
        source_collection_title=ctx_title,
        source_collection_handle=ctx_handle,
    )

    default_desc = (
        f"Exquisite handcrafted {title} featuring master gemstone setting and premium fine finishes."
        if classification['is_jewelry']
        else f"{title} — {classification['category_name']}."
    )

    return {
        'source_type': 'Shopify Product API',
        'source_url': source_url,
        'id': prod.get('id'),
        'handle': prod.get('handle'),
        'title': title,
        'subtitle': f"Curated from {vendor}" if vendor else ("" if not classification['is_jewelry'] else "Haute Atelier Import"),
        'description': description or default_desc,
        'sku': first_sku,
        'price': primary_price,
        'min_price': min_price if min_price is not None else primary_price,
        'max_price': max_price if max_price is not None else primary_price,
        'compare_at_price': compare_at_price,
        'currency': currency,
        'brand': vendor,
        'product_type': product_type,
        'tags': tags,
        'options': options,
        'variants': variants,
        'images': images,
        'available': any(v.get('available') for v in variants) if variants else True,
        **classification,
        **taxonomy,
        'success': True,
    }


def parse_json_ld_scripts(scripts_list, source_url, html_breadcrumbs=None):
    """Finds Schema.org Product objects in JSON-LD script blocks."""
    product_obj = None

    for raw in scripts_list:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get('@type') in ('Product', 'IndividualProduct'):
                        product_obj = item
                        break
            elif isinstance(data, dict):
                if data.get('@type') in ('Product', 'IndividualProduct'):
                    product_obj = data
                    break
                elif '@graph' in data and isinstance(data['@graph'], list):
                    for item in data['@graph']:
                        if isinstance(item, dict) and item.get('@type') in ('Product', 'IndividualProduct'):
                            product_obj = item
                            break
            if product_obj:
                break
        except Exception:
            continue

    if not product_obj:
        return None

    title = product_obj.get('name') or product_obj.get('headline') or ''
    description = strip_supplier_branding(clean_html_text(product_obj.get('description') or ''))
    sku = product_obj.get('sku') or product_obj.get('mpn') or product_obj.get('gtin13') or product_obj.get('gtin14') or ''
    brand_val = product_obj.get('brand')
    raw_brand = brand_val.get('name') if isinstance(brand_val, dict) else (brand_val if isinstance(brand_val, str) else '')
    brand = '' if is_blocked_supplier_brand(raw_brand) else strip_supplier_branding(raw_brand)

    # Images
    images = []
    raw_images = product_obj.get('image', [])
    if isinstance(raw_images, str):
        raw_images = [raw_images]
    elif isinstance(raw_images, dict):
        raw_images = [raw_images.get('url') or raw_images.get('contentUrl') or '']

    for img in raw_images:
        img_url = ""
        alt = title
        if isinstance(img, str):
            img_url = img
        elif isinstance(img, dict):
            img_url = img.get('url') or img.get('contentUrl') or ''
            alt = img.get('caption') or alt
        if img_url:
            images.append({
                'src': absolute_url(source_url, img_url),
                'alt': alt
            })

    # Offers and variants
    offers = product_obj.get('offers', [])
    if isinstance(offers, dict):
        offers = [offers]

    variants = []
    min_price = None
    max_price = None
    currency = 'USD'
    compare_at_price = None

    for off in offers:
        p = clean_price(off.get('price'))
        c = off.get('priceCurrency') or currency
        curr_sku = off.get('sku') or sku
        avail = 'InStock' in str(off.get('availability', ''))
        v_name = off.get('name') or (f"Variant {len(variants) + 1}" if len(offers) > 1 else 'Standard')

        if p is not None:
            if min_price is None or p < min_price:
                min_price = p
                currency = c
            if max_price is None or p > max_price:
                max_price = p

        variants.append({
            'title': v_name,
            'sku': curr_sku or f"SKU-{len(variants)+1}",
            'price': p,
            'compare_at_price': None,
            'available': avail,
            'option1': v_name,
        })

    # Fallback SKU
    if not sku:
        sku = variants[0]['sku'] if variants and variants[0]['sku'] else f"LCK-SCR-{re.sub(r'[^A-Za-z0-9]', '', title)[:8].upper()}"

    first_var_price = variants[0]['price'] if (variants and variants[0].get('price') is not None) else None
    primary_price = first_var_price if first_var_price is not None else (min_price or 0.0)

    raw_cat = product_obj.get('category') or ''
    if isinstance(raw_cat, dict):
        raw_cat = raw_cat.get('name') or ''
    elif isinstance(raw_cat, list):
        raw_cat = ' > '.join(str(c) for c in raw_cat if c)
    raw_mat = product_obj.get('material') or ''

    ld_breadcrumbs = _clean_breadcrumb_items(
        _extract_json_ld_breadcrumbs(scripts_list) + (html_breadcrumbs or []),
        product_title=title,
    )
    effective_cat_hint = str(raw_cat).strip() or (ld_breadcrumbs[-1] if ld_breadcrumbs else '')

    classification = infer_product_classification(
        title=title,
        product_type=effective_cat_hint,
        description=description,
        brand=brand,
        variants=variants,
        source_url=source_url,
        raw_material=str(raw_mat),
    )

    url_col_match = re.search(r'/collections/([^/?#]+)/products/', source_url or '')
    url_col_handle = url_col_match.group(1) if url_col_match else ''
    taxonomy = _derive_taxonomy_fields(
        product_type=str(raw_cat).strip(),
        category_name=classification['category_name'],
        breadcrumbs=ld_breadcrumbs,
        brand=brand,
        source_collection_handle=url_col_handle if not _is_generic_collection(url_col_handle) else '',
    )

    if currency == 'USD' and ('.in' in source_url or 'sparelelo' in source_url or 'india' in source_url):
        currency = 'INR'

    default_desc = (
        f"Handcrafted {title} with precision metalwork and luxury stones."
        if classification['is_jewelry']
        else f"{title} — {classification['category_name']}."
    )

    return {
        'source_type': 'Schema.org JSON-LD',
        'source_url': source_url,
        'title': title,
        'subtitle': f"Curated from {brand}" if brand else ("" if not classification['is_jewelry'] else "Haute Joaillerie Import"),
        'description': description or default_desc,
        'sku': sku,
        'price': primary_price,
        'min_price': min_price if min_price is not None else primary_price,
        'max_price': max_price if max_price is not None else primary_price,
        'compare_at_price': compare_at_price,
        'currency': currency,
        'brand': brand,
        'product_type': str(raw_cat),
        'variants': variants,
        'images': images,
        'available': any(v.get('available') for v in variants) if variants else True,
        **classification,
        **taxonomy,
        'success': True,
    }


def parse_opengraph_fallback(meta_tags, images_found, title_found, source_url, html_breadcrumbs=None):
    """Extracts OpenGraph, Twitter, and microdata from page meta tags."""
    title = meta_tags.get('og:title') or meta_tags.get('twitter:title') or title_found or ""
    title = re.sub(r'\s+[\|\-–—]\s+.*$', '', title).strip()

    description = meta_tags.get('og:description') or meta_tags.get('twitter:description') or meta_tags.get('description') or ""
    description = strip_supplier_branding(clean_html_text(description))

    raw_brand = meta_tags.get('og:site_name') or meta_tags.get('product:brand') or ""
    brand = '' if is_blocked_supplier_brand(raw_brand) else strip_supplier_branding(raw_brand)
    price_val = meta_tags.get('product:price:amount') or meta_tags.get('og:price:amount')
    currency = meta_tags.get('product:price:currency') or meta_tags.get('og:price:currency') or 'USD'
    price = clean_price(price_val)

    # Images from meta
    images = []
    og_images = meta_tags.get('og:image')
    if og_images:
        if isinstance(og_images, str):
            og_images = [og_images]
        for im in og_images:
            images.append({'src': absolute_url(source_url, im), 'alt': title})

    tw_image = meta_tags.get('twitter:image')
    if tw_image and isinstance(tw_image, str):
        tw_url = absolute_url(source_url, tw_image)
        if not any(i['src'] == tw_url for i in images):
            images.append({'src': tw_url, 'alt': title})

    # Additional images from parser if needed
    for im in images_found:
        im_url = absolute_url(source_url, im['src'])
        if not any(i['src'] == im_url for i in images) and len(images) < 12:
            images.append({'src': im_url, 'alt': im.get('alt') or title})

    sku_gen = f"LCK-SCR-{re.sub(r'[^A-Za-z0-9]', '', title)[:8].upper()}"

    og_cat = meta_tags.get('product:category') or meta_tags.get('article:section') or ''
    if isinstance(og_cat, list):
        og_cat = og_cat[0] if og_cat else ''
    og_crumbs = _clean_breadcrumb_items(html_breadcrumbs or [], product_title=title)
    effective_og_cat = str(og_cat).strip() or (og_crumbs[-1] if og_crumbs else '')

    classification = infer_product_classification(
        title=title,
        product_type=effective_og_cat,
        description=description,
        brand=brand,
        source_url=source_url,
    )

    url_col_match = re.search(r'/collections/([^/?#]+)/products/', source_url or '')
    url_col_handle = url_col_match.group(1) if url_col_match else ''
    taxonomy = _derive_taxonomy_fields(
        product_type=str(og_cat).strip(),
        category_name=classification['category_name'],
        breadcrumbs=og_crumbs,
        brand=brand,
        source_collection_handle=url_col_handle if not _is_generic_collection(url_col_handle) else '',
    )

    if currency == 'USD' and ('.in' in source_url or 'sparelelo' in source_url or 'india' in source_url):
        currency = 'INR'

    variants = [{
        'title': 'Standard Luxury Specification' if classification['is_jewelry'] else 'Standard Specification',
        'sku': sku_gen,
        'price': price,
        'compare_at_price': None,
        'available': True,
        'option1': classification['material_primary'],
    }]

    default_desc = (
        f"Fine handcrafted {title} finished with signature Luckjary hallmark."
        if classification['is_jewelry']
        else f"{title} — {classification['category_name']}."
    )

    return {
        'source_type': 'OpenGraph & Meta Tags',
        'source_url': source_url,
        'title': title,
        'subtitle': f"Curated from {brand}" if brand else ("" if not classification['is_jewelry'] else "Atelier Import"),
        'description': description or default_desc,
        'sku': sku_gen,
        'price': price or 0.0,
        'compare_at_price': None,
        'currency': currency,
        'brand': brand,
        'product_type': str(og_cat),
        'variants': variants,
        'images': images,
        'available': True,
        **classification,
        **taxonomy,
        'success': bool(title),
    }


def parse_shopify_csv(csv_text, source_name='Shopify Export CSV'):
    """
    Parses a standard Shopify Products export CSV into a full Luckjary collection
    with all products, options, high-resolution images, and EXACT raw SKUs.
    """
    import csv, io
    reader = csv.DictReader(io.StringIO(csv_text))
    products_map = {}
    ordered_handles = []

    for row in reader:
        handle = (row.get('Handle') or '').strip()
        if not handle:
            continue
        
        title = (row.get('Title') or '').strip()
        body_html = (row.get('Body (HTML)') or '').strip()
        vendor = (row.get('Vendor') or '').strip()
        img_src = (row.get('Image Src') or '').strip()
        v_sku = str(row.get('Variant SKU') or '').strip()
        v_price = clean_price(row.get('Variant Price'))
        v_comp = clean_price(row.get('Variant Compare At Price'))
        
        opt1_val = (row.get('Option1 Value') or '').strip()
        opt2_val = (row.get('Option2 Value') or '').strip()
        opt3_val = (row.get('Option3 Value') or '').strip()
        opt_parts = [p for p in (opt1_val, opt2_val, opt3_val) if p and p.lower() != 'default title']
        v_title = " / ".join(opt_parts) if opt_parts else (opt1_val or 'Default Option')

        if handle not in products_map:
            ordered_handles.append(handle)
            csv_cat = (
                row.get('Type')
                or row.get('Product Category')
                or row.get('Category')
                or ''
            ).strip()
            # Shopify Product Category taxonomy uses "A > B > C" — keep most specific leaf for clean display
            if '>' in csv_cat:
                csv_cat = csv_cat.split('>')[-1].strip()
            csv_cols_raw = (row.get('Collection') or row.get('Collections') or '').strip()
            csv_cols = [c.strip() for c in re.split(r'[;|,]+', csv_cols_raw) if c.strip()] if csv_cols_raw else []
            products_map[handle] = {
                'title': title or handle.replace('-', ' ').title(),
                'handle': handle,
                'vendor': vendor,
                'product_type': csv_cat,
                'collections': csv_cols,
                'tags': (row.get('Tags') or '').strip(),
                'description': clean_html_text(body_html),
                'variants': [],
                'images': []
            }
        
        # If row has variant data
        if v_sku or v_price is not None or opt1_val:
            products_map[handle]['variants'].append({
                'title': v_title,
                'sku': v_sku,
                'price': v_price if v_price is not None else 0.0,
                'compare_at_price': v_comp,
                'available': True,
                'option1': opt1_val,
                'option2': opt2_val,
                'option3': opt3_val
            })
        
        # If row has image
        if img_src and not any(im['src'] == img_src for im in products_map[handle]['images']):
            products_map[handle]['images'].append({
                'src': img_src,
                'alt': row.get('Image Alt Text') or products_map[handle]['title']
            })

    if not products_map:
        return {'success': False, 'error': 'No products could be parsed from the provided CSV.'}

    # Convert to Shopify product dict format and use parse_shopify_collection
    raw_prods = []
    for h in ordered_handles:
        p = products_map[h]
        raw_prods.append({
            'title': p['title'],
            'handle': p['handle'],
            'body_html': p['description'],
            'vendor': p['vendor'],
            'product_type': p.get('product_type', ''),
            'collections': p.get('collections', []),
            'tags': p.get('tags', ''),
            'variants': p['variants'] or [{'title': 'Default', 'sku': '', 'price': 0.0}],
            'images': p['images']
        })

    return parse_shopify_collection(raw_prods, 'shopify-csv-export', source_name, 'Shopify Admin Export')


def _extract_collection_context_from_url(url, default_handle='collection', default_domain='pasted'):
    """Extracts (collection_handle, domain) from a product/collection URL."""
    if not url:
        return default_handle, default_domain
    try:
        parsed = urllib.parse.urlparse(url)
        domain = parsed.netloc or default_domain
        path = parsed.path or ''
        m = re.search(r'/collections/([^/?#]+)', path)
        if m:
            return m.group(1), domain
        return default_handle, domain
    except Exception:
        return default_handle, default_domain


class _ProductLinkCardParser(HTMLParser):
    """Extracts product anchor cards (/products/<handle>) with images and anchor text from HTML."""
    def __init__(self):
        super().__init__()
        self.cards = {}
        self.current_handle = None
        self.current_href = None
        self.in_anchor = False
        self.anchor_depth = 0
        self.current_text = []
        self.current_imgs = []
        self.has_next_page = False

    def handle_starttag(self, tag, attrs):
        attr_dict = {k.lower(): v for k, v in attrs if v is not None}
        if tag == 'link' and attr_dict.get('rel', '').lower() == 'next':
            self.has_next_page = True
        if tag == 'a':
            href = attr_dict.get('href', '')
            if attr_dict.get('rel', '').lower() == 'next':
                self.has_next_page = True
            m = re.search(r'/products/([^/?#"\']+)', href)
            if m and not self.in_anchor:
                self.in_anchor = True
                self.anchor_depth = 1
                self.current_handle = m.group(1)
                self.current_href = href
                self.current_text = []
                self.current_imgs = []
                title_attr = (attr_dict.get('title') or attr_dict.get('aria-label') or '').strip()
                if title_attr:
                    self.current_text.append(title_attr)
                return
            elif self.in_anchor:
                self.anchor_depth += 1
        elif self.in_anchor and tag == 'img':
            src = (
                attr_dict.get('data-src')
                or attr_dict.get('data-zoom-image')
                or attr_dict.get('src')
                or ''
            )
            srcset = attr_dict.get('srcset')
            if srcset:
                candidates = [s.strip().split() for s in srcset.split(',') if s.strip()]
                if candidates:
                    src = candidates[-1][0]
            alt = (attr_dict.get('alt') or '').strip()
            if src and not src.startswith('data:') and not src.endswith('.svg'):
                self.current_imgs.append({'src': src, 'alt': alt})
        elif self.in_anchor:
            self.anchor_depth += 1

    def handle_endtag(self, tag):
        if self.in_anchor:
            if tag == 'a':
                self.anchor_depth -= 1
            elif tag not in ('img', 'br', 'hr', 'input', 'meta', 'link'):
                self.anchor_depth = max(0, self.anchor_depth - 1)
            if self.anchor_depth <= 0 or tag == 'a':
                handle = self.current_handle
                if handle:
                    text = re.sub(r'\s+', ' ', ' '.join(self.current_text)).strip()
                    existing = self.cards.setdefault(handle, {'handle': handle, 'href': self.current_href, 'title': '', 'images': []})
                    if text and (not existing['title'] or len(text) < len(existing['title'])):
                        # Prefer concise product title over long price/badge dumps
                        if not re.match(r'^(rs\.?|₹|\$|save|sale|sold out|\d+%)\b', text, re.I):
                            existing['title'] = text
                    for im in self.current_imgs:
                        if im['alt'] and not existing['title']:
                            existing['title'] = im['alt']
                        if not any(e['src'] == im['src'] for e in existing['images']):
                            existing['images'].append(im)
                self.in_anchor = False
                self.anchor_depth = 0
                self.current_handle = None

    def handle_data(self, data):
        if self.in_anchor and data:
            cleaned = data.strip()
            if cleaned:
                self.current_text.append(cleaned)


def _extract_web_pixels_products(html):
    """Extracts product titles, images, and currency from Shopify Web Pixels collection_viewed JSON."""
    pixel_map = {}
    idx = html.find('collection_viewed')
    if idx == -1:
        return pixel_map
    try:
        window_start = max(0, idx - 120)
        m = re.search(r'"?events"?\s*:\s*"', html[window_start:idx])
        if not m:
            return pixel_map
        quote_pos = window_start + m.end() - 1
        events_json_str, _ = json.JSONDecoder().raw_decode(html, quote_pos)
        events = json.loads(events_json_str)
        for ev in events:
            if isinstance(ev, list) and len(ev) >= 2 and ev[0] == 'collection_viewed' and isinstance(ev[1], dict):
                variants = (ev[1].get('collection') or {}).get('productVariants') or []
                for pv in variants:
                    if not isinstance(pv, dict):
                        continue
                    prod_info = pv.get('product') or {}
                    prod_url = prod_info.get('url') or ''
                    hm = re.search(r'/products/([^/?#]+)', prod_url)
                    if not hm:
                        continue
                    handle = hm.group(1)
                    img_src = (pv.get('image') or {}).get('src') or ''
                    curr_code = (pv.get('price') or {}).get('currencyCode') or ''
                    entry = pixel_map.setdefault(handle, {
                        'title': (prod_info.get('title') or '').strip(),
                        'images': [],
                        'currency': curr_code,
                    })
                    if img_src and img_src not in entry['images']:
                        entry['images'].append(img_src)
    except Exception:
        pass
    return pixel_map


def _extract_shopify_html_collection(html, source_url, page=1):
    """
    Extracts a Shopify collection from HTML using `var meta = {"products": [...]}`
    combined with Shopify Web Pixels metadata and product card anchors/images in the DOM.
    """
    m_meta = re.search(r'var\s+meta\s*=\s*(\{.*?\});', html, re.S)
    if not m_meta:
        return None
    try:
        meta_obj = json.loads(m_meta.group(1))
    except Exception:
        return None

    meta_products = meta_obj.get('products')
    if not isinstance(meta_products, list) or not meta_products:
        return None

    card_parser = _ProductLinkCardParser()
    try:
        card_parser.feed(html)
    except Exception:
        pass

    pixel_map = _extract_web_pixels_products(html)

    curr_match = (
        re.search(r'Shopify\.currency\s*=\s*\{[^}]*"active"\s*:\s*"([A-Z]{3})"', html)
        or re.search(r'window\.ShopifyAnalytics\.meta\.currency\s*=\s*[\'"]([A-Z]{3})[\'"]', html)
        or re.search(r'"currencyCode"\s*:\s*"([A-Z]{3})"', html)
    )
    detected_currency = curr_match.group(1) if curr_match else None

    if not source_url or source_url == 'pasted.html':
        canon = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']', html, re.I)
        if canon:
            source_url = canon.group(1)

    col_handle, domain = _extract_collection_context_from_url(source_url, 'collection', 'shopify')
    raw_shopify_prods = []

    for mp in meta_products:
        handle = (mp.get('handle') or '').strip()
        if not handle:
            continue
        card = card_parser.cards.get(handle, {})
        pixel = pixel_map.get(handle, {})
        raw_variants = mp.get('variants') or []

        # Derive clean title from pixel, card, or first variant's name ("<Product Title> - <Option>")
        title = (pixel.get('title') or card.get('title') or '').strip()
        if not title and raw_variants:
            first_v_name = (raw_variants[0].get('name') or '').strip()
            pub_title = (raw_variants[0].get('public_title') or '').strip()
            if pub_title and first_v_name.endswith(f" - {pub_title}"):
                title = first_v_name[:-(len(pub_title) + 3)].strip()
            elif ' - ' in first_v_name:
                title = first_v_name.split(' - ', 1)[0].strip()
            else:
                title = first_v_name
        if not title:
            title = handle.replace('-', ' ').title()

        formatted_vars = []
        for v in raw_variants:
            raw_price = v.get('price')
            # Shopify `var meta` stores variant prices in subunits (paise/cents)
            price_val = (float(raw_price) / 100.0) if isinstance(raw_price, (int, float)) else clean_price(raw_price)
            v_title = (v.get('public_title') or v.get('name') or 'Default').strip()
            formatted_vars.append({
                'title': v_title,
                'sku': str(v.get('sku') or '').strip(),
                'price': f"{price_val:.2f}" if price_val is not None else "0.00",
                'available': True,
                'option1': v_title,
            })

        images = []
        seen_imgs = set()
        for src in pixel.get('images', []):
            abs_src = absolute_url(source_url, src)
            if abs_src and abs_src not in seen_imgs:
                seen_imgs.add(abs_src)
                images.append({'src': abs_src, 'alt': title})
        for im in card.get('images', []):
            abs_src = absolute_url(source_url, im['src'])
            if abs_src and abs_src not in seen_imgs:
                seen_imgs.add(abs_src)
                images.append({'src': abs_src, 'alt': im.get('alt') or title})

        raw_shopify_prods.append({
            'id': mp.get('id'),
            'handle': handle,
            'title': title,
            'body_html': '',
            'vendor': mp.get('vendor') or '',
            'product_type': mp.get('type') or '',
            'tags': [],
            'variants': formatted_vars,
            'images': images,
            'options': [],
        })

    if not raw_shopify_prods:
        return None

    res = parse_shopify_collection(raw_shopify_prods, col_handle, source_url, domain)
    if detected_currency:
        for p in res.get('collection_products', []):
            p['currency'] = detected_currency
        res['currency'] = detected_currency

    curr_page = page or 1
    has_next = card_parser.has_next_page or bool(re.search(rf'[?&]page={curr_page + 1}\b', html))
    res['has_more'] = has_next
    res['next_page'] = (curr_page + 1) if has_next else None
    res['page'] = curr_page
    res['source_type'] = f"Shopify HTML Collection ({len(raw_shopify_prods)} items, {res.get('total_variants_count', 0)} variants)"
    return res


def _extract_json_ld_collection(scripts_list, source_url):
    """Extracts multiple products from Schema.org ItemList or multi-Product JSON-LD blocks."""
    product_objs = []
    for raw in scripts_list:
        try:
            data = json.loads(raw)
        except Exception:
            continue

        items = data if isinstance(data, list) else (data.get('@graph', []) if isinstance(data, dict) and isinstance(data.get('@graph'), list) else [data])
        for item in items:
            if not isinstance(item, dict):
                continue
            itype = item.get('@type')
            if itype in ('Product', 'IndividualProduct'):
                product_objs.append(item)
            elif itype == 'ItemList' and isinstance(item.get('itemListElement'), list):
                for el in item['itemListElement']:
                    if isinstance(el, dict):
                        sub = el.get('item') if isinstance(el.get('item'), dict) else el
                        if isinstance(sub, dict) and sub.get('@type') in ('Product', 'IndividualProduct'):
                            product_objs.append(sub)

    if len(product_objs) < 2:
        return None

    formatted = []
    total_vars = 0
    for pobj in product_objs:
        parsed = parse_json_ld_scripts([json.dumps(pobj)], pobj.get('url') or source_url)
        if parsed and parsed.get('title'):
            formatted.append(parsed)
            total_vars += len(parsed.get('variants', []))

    if not formatted:
        return None

    col_handle, _ = _extract_collection_context_from_url(source_url, 'collection', 'json-ld')
    primary = dict(formatted[0])
    primary['is_collection'] = True
    primary['collection_title'] = col_handle.replace('-', ' ').title()
    primary['collection_handle'] = col_handle
    primary['collection_total'] = len(formatted)
    primary['total_variants_count'] = total_vars
    primary['collection_products'] = formatted
    primary['source_type'] = f"Schema.org Collection ({len(formatted)} items, {total_vars} variants)"
    primary['has_more'] = False
    primary['next_page'] = None
    return primary


def scrape_ecommerce_product(url=None, raw_html=None, raw_json=None, raw_csv=None, page=None, limit=250, resolved_json_url=None):
    """
    Main entry point for scraping an e-commerce product or collection.
    Accepts:
    - url: Live website product/collection URL
    - raw_html: User-pasted HTML source
    - raw_json: User-pasted JSON (e.g. Shopify .json format or Schema.org)
    - raw_csv: User-pasted or uploaded Shopify products export CSV
    - page: Optional 1-indexed page number for chunked collection pagination
    - limit: Optional page size (default 250)
    """
    url = (url or '').strip()

    # 0. Check for CSV input (explicit or embedded in raw_html/raw_json)
    candidate_text = raw_csv or raw_html or raw_json or ""
    if candidate_text and ('Variant SKU' in candidate_text or ('Handle,' in candidate_text and 'Title,' in candidate_text)):
        return parse_shopify_csv(candidate_text, url or 'Shopify Export CSV')

    # 1. If raw JSON is provided directly
    if raw_json and raw_json.strip():
        try:
            data = json.loads(raw_json)
            if 'product' in data:
                res = parse_shopify_product_dict(data['product'], url or 'pasted-shopify.json')
                res['has_more'] = False
                return res
            if 'products' in data and isinstance(data['products'], list):
                col_handle, domain = _extract_collection_context_from_url(url, 'pasted-collection', 'pasted')
                prods = data['products']
                if not prods:
                    if page is not None and page > 1:
                        return {
                            'success': True,
                            'is_collection': True,
                            'title': col_handle.replace('-', ' ').title(),
                            'collection_title': col_handle.replace('-', ' ').title(),
                            'collection_handle': col_handle,
                            'collection_total': 0,
                            'total_variants_count': 0,
                            'collection_products': [],
                            'has_more': False,
                            'next_page': None,
                            'page': page,
                        }
                    return {'success': False, 'error': 'The JSON payload contains an empty products list.'}
                res = parse_shopify_collection(
                    prods, col_handle, url or 'pasted-collection.json', domain,
                    currency_override=('INR' if _is_inr_url(url) else None),
                )
                req_limit = int(limit or 250)
                has_more = bool(page is not None and len(prods) >= req_limit)
                res['has_more'] = has_more
                res['next_page'] = (page + 1) if has_more else None
                res['page'] = page or 1
                res['page_limit'] = req_limit
                return res
            if isinstance(data, dict) and data.get('@type') in ('Product', 'IndividualProduct'):
                return parse_json_ld_scripts([raw_json], url or 'pasted-schema.json')
        except Exception as e:
            return {'success': False, 'error': f"Failed to parse pasted JSON: {str(e)}"}

    # 2. If URL is provided, try direct Shopify endpoints (Product or Collection)
    if url and not raw_html:
        shopify_res = try_shopify_endpoints(
            url, page=page, limit=limit,
            currency_override=('INR' if _is_inr_url(url) else None),
            resolved_json_url=resolved_json_url,
        )
        if shopify_res:
            if shopify_res.get('title') or (shopify_res.get('success') and shopify_res.get('is_collection')):
                return shopify_res
            if not shopify_res.get('success', True) and shopify_res.get('error'):
                return shopify_res

    # 3. Fetch HTML if URL provided, or use raw_html
    html = raw_html or ""
    if url and not html:
        fetch_url = url
        if page is not None and page > 1 and _is_collection_url(url):
            parsed = urllib.parse.urlparse(url)
            qp = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            qp['page'] = [str(page)]
            fetch_url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(qp, doseq=True)))
        fetched_text, code = http_get(fetch_url)
        if code == 200 and fetched_text:
            html = fetched_text
        else:
            return {
                'success': False,
                'error': f"Target server returned HTTP {code}. The store may require manual copy-paste: open the page in your browser, right-click 'View Page Source' (Ctrl+U), copy the source, and paste it into the 'Advanced: Paste Source' tab."
            }

    if not html.strip():
        return {'success': False, 'error': 'No content could be retrieved from the provided URL.'}

    # 3b. If HTML reveals a Shopify `.myshopify.com` domain and JSON endpoints haven't succeeded yet, try it
    if url and not raw_html:
        detected_curr = _detect_currency_from_html(html) or ('INR' if _is_inr_url(url) else None)
        m_shop = re.search(r'Shopify\.shop\s*=\s*"([^"]+\.myshopify\.com)"', html)
        if m_shop:
            myshopify_host = m_shop.group(1)
            parsed = urllib.parse.urlparse(url)
            if myshopify_host and myshopify_host.lower() != (parsed.netloc or '').lower():
                alt_url = urllib.parse.urlunparse(parsed._replace(scheme='https', netloc=myshopify_host))
                alt_res = try_shopify_endpoints(
                    alt_url,
                    page=page,
                    limit=limit,
                    currency_override=detected_curr,
                    display_domain=parsed.netloc,
                )
                if alt_res and (alt_res.get('title') or (alt_res.get('success') and alt_res.get('is_collection'))):
                    alt_res['source_url'] = url
                    return alt_res

    # 3c. Check for Shopify collection embedded in HTML (`var meta = {"products": [...]}`)
    shopify_html_col = _extract_shopify_html_collection(html, url or 'pasted.html', page=page)
    if shopify_html_col:
        return shopify_html_col

    if page is not None and page > 1 and _is_collection_url(url):
        return {
            'success': True,
            'is_collection': True,
            'title': 'Collection Complete',
            'collection_products': [],
            'collection_total': 0,
            'total_variants_count': 0,
            'has_more': False,
            'next_page': None,
            'page': page,
        }

    # 4. Parse HTML using FastMetaHTMLParser
    parser = FastMetaHTMLParser()
    try:
        parser.feed(html)
    except Exception:
        pass

    # 5. Check JSON-LD in HTML (Collections first, then single Product)
    html_crumbs = getattr(parser, 'breadcrumbs', []) or []
    if parser.json_ld_scripts:
        json_ld_col = _extract_json_ld_collection(parser.json_ld_scripts, url)
        if json_ld_col:
            return json_ld_col

        json_ld_res = parse_json_ld_scripts(parser.json_ld_scripts, url, html_breadcrumbs=html_crumbs)
        if json_ld_res and json_ld_res.get('title'):
            if not json_ld_res.get('images') and parser.images:
                json_ld_res['images'] = [
                    {'src': absolute_url(url, im['src']), 'alt': json_ld_res['title']}
                    for im in parser.images[:10]
                ]
            return json_ld_res

    # 6. Check OpenGraph / Meta tags
    og_res = parse_opengraph_fallback(
        parser.meta_tags,
        parser.images,
        parser.h1 or parser.title,
        url,
        html_breadcrumbs=html_crumbs,
    )
    if og_res and og_res.get('title'):
        return og_res

    # 7. Fallback basic extraction if page title was found
    if parser.title or parser.h1:
        clean_name = clean_html_text(parser.h1 or parser.title)
        clean_name = re.sub(r'\s+[\|\-–—]\s+.*$', '', clean_name).strip()
        sku_cand = f"LCK-SCR-{re.sub(r'[^A-Za-z0-9]', '', clean_name)[:8].upper()}"
        clean_crumbs = _clean_breadcrumb_items(html_crumbs, product_title=clean_name)
        classification = infer_product_classification(
            title=clean_name,
            product_type=clean_crumbs[-1] if clean_crumbs else '',
            source_url=url,
        )
        taxonomy = _derive_taxonomy_fields(
            category_name=classification['category_name'],
            breadcrumbs=clean_crumbs,
        )
        is_inr = ('.in' in url or 'sparelelo' in url or 'india' in url)
        return {
            'source_type': 'Standard HTML Parser',
            'source_url': url,
            'title': clean_name,
            'subtitle': 'Atelier Curated Piece' if classification['is_jewelry'] else classification['category_name'],
            'description': (
                f"Handcrafted {clean_name} fashioned in premium 925 Solid Sterling Silver with luxury finish."
                if classification['is_jewelry']
                else f"{clean_name} — {classification['category_name']}."
            ),
            'sku': sku_cand,
            'price': 149.0,
            'compare_at_price': 199.0,
            'currency': 'INR' if is_inr else 'USD',
            'brand': 'Curated',
            'variants': [{
                'title': 'Default Size & Specification' if classification['is_jewelry'] else 'Standard Specification',
                'sku': sku_cand,
                'price': 149.0,
                'available': True,
                'option1': classification['material_primary'],
            }],
            'images': [{'src': absolute_url(url, im['src']), 'alt': clean_name} for im in parser.images[:8]],
            'available': True,
            **classification,
            **taxonomy,
            'success': True,
        }

    return {
        'success': False,
        'error': 'Could not automatically detect product information. Please verify the URL or paste the product page HTML directly.'
    }


def _resolve_shopify_base_origin(target_url):
    """Returns candidate (scheme, host) pairs for Shopify store endpoints, including .myshopify.com fallback."""
    parsed = urllib.parse.urlparse((target_url or '').strip())
    scheme = parsed.scheme or 'https'
    netloc = parsed.netloc
    if not netloc:
        return []
    candidates = [(scheme, h) for h in _alternate_hosts(netloc)]
    return candidates


def fetch_shopify_store_collections(target_url, limit=250, include_generic=False, max_pages=10):
    """
    Discovers all public collections on a Shopify storefront via /collections.json.
    Returns {success, origin, collections: [{id, title, handle, products_count, url, is_generic}]}.
    """
    url = (target_url or '').strip()
    if not url:
        return {'success': False, 'error': 'Please enter a store or collection URL.'}

    candidates = _resolve_shopify_base_origin(url)
    if not candidates:
        return {'success': False, 'error': 'Invalid store URL.'}

    # Try candidate origins (including www/non-www)
    matched_origin = None
    first_page_cols = None
    last_code = 404
    for scheme, host in candidates:
        cols_url = f"{scheme}://{host}/collections.json?limit={int(limit)}&page=1"
        data, code = _http_get_json_with_retry(cols_url, timeout=12, allow_429_retry=False)
        last_code = code
        if code == 429:
            return {
                'success': False,
                'retryable': True,
                'http_status': 429,
                'error': 'Target store rate-limited /collections.json (HTTP 429). Please retry in a few seconds.',
            }
        if code == 200 and isinstance(data, dict) and isinstance(data.get('collections'), list):
            matched_origin = f"{scheme}://{host}"
            first_page_cols = data['collections']
            break

    # If custom domain blocked /collections.json, inspect HTML for Shopify.shop `.myshopify.com`
    if not matched_origin:
        html_text, html_code = http_get(url, timeout=12)
        if html_code == 200 and html_text:
            m_shop = re.search(r'Shopify\.shop\s*=\s*"([^"]+\.myshopify\.com)"', html_text)
            if m_shop:
                myshop_host = m_shop.group(1)
                cols_url = f"https://{myshop_host}/collections.json?limit={int(limit)}&page=1"
                data, code = _http_get_json_with_retry(cols_url, timeout=12, allow_429_retry=False)
                last_code = code
                if code == 429:
                    return {
                        'success': False,
                        'retryable': True,
                        'http_status': 429,
                        'error': 'Target store rate-limited /collections.json (HTTP 429).',
                    }
                if code == 200 and isinstance(data, dict) and isinstance(data.get('collections'), list):
                    matched_origin = f"https://{myshop_host}"
                    first_page_cols = data['collections']

    if not matched_origin or first_page_cols is None:
        return {
            'success': False,
            'http_status': last_code,
            'error': f"Could not load Shopify collections (/collections.json returned HTTP {last_code}).",
        }

    all_raw = list(first_page_cols)
    curr_page = 2
    while len(first_page_cols) >= limit and curr_page <= max_pages:
        cols_url = f"{matched_origin}/collections.json?limit={int(limit)}&page={curr_page}"
        data, code = _http_get_json_with_retry(cols_url, timeout=12, allow_429_retry=False)
        if code != 200 or not isinstance(data, dict):
            break
        batch = data.get('collections') or []
        if not batch:
            break
        all_raw.extend(batch)
        if len(batch) < limit:
            break
        curr_page += 1

    seen = set()
    cleaned = []
    for c in all_raw:
        if not isinstance(c, dict):
            continue
        handle = (c.get('handle') or '').strip()
        title = (c.get('title') or '').strip() or handle.replace('-', ' ').title()
        if not handle or handle in seen:
            continue
        seen.add(handle)
        is_generic = _is_generic_collection(handle, title)
        if is_generic and not include_generic:
            continue
        try:
            p_count = int(c.get('products_count')) if c.get('products_count') is not None else None
        except (TypeError, ValueError):
            p_count = None
        if p_count == 0:
            continue
        cleaned.append({
            'id': c.get('id'),
            'title': title,
            'handle': handle,
            'products_count': p_count,
            'url': f"{matched_origin}/collections/{handle}",
            'is_generic': is_generic,
        })

    # Prefer smaller/more specific collections first after any non-generic filter
    cleaned.sort(key=lambda item: (item['is_generic'], item['products_count'] if item['products_count'] is not None else 999999, item['title'].lower()))

    return {
        'success': True,
        'origin': matched_origin,
        'total_collections': len(cleaned),
        'collections': cleaned,
    }


def fetch_shopify_collection_member_ids(origin_url, collection_handle, page=1, limit=250):
    """
    Fetches a single lightweight page of product IDs/handles belonging to a Shopify collection.
    Used by the browser-paced collection mapper so every scraped product gets its exact collections.
    """
    origin = (origin_url or '').strip().rstrip('/')
    handle = (collection_handle or '').strip().strip('/')
    if not origin or not handle:
        return {'success': False, 'error': 'origin_url and collection_handle are required.'}

    parsed = urllib.parse.urlparse(origin)
    base_origin = f"{parsed.scheme or 'https'}://{parsed.netloc}"
    req_limit = max(10, min(250, int(limit or 250)))
    req_page = max(1, int(page or 1))
    member_url = f"{base_origin}/collections/{urllib.parse.quote(handle)}/products.json?limit={req_limit}&page={req_page}&fields=id,handle"

    data, code = _http_get_json_with_retry(member_url, timeout=12, allow_429_retry=False)
    if code == 429:
        return {
            'success': False,
            'retryable': True,
            'http_status': 429,
            'error': f"Rate-limited (HTTP 429) while mapping collection '{handle}' page {req_page}.",
        }
    if code != 200 or not isinstance(data, dict) or not isinstance(data.get('products'), list):
        return {
            'success': False,
            'retryable': code in (500, 502, 503, 504),
            'http_status': code,
            'error': f"Collection '{handle}' returned HTTP {code}.",
        }

    prods = data['products']
    ids = []
    handles = []
    for p in prods:
        if not isinstance(p, dict):
            continue
        if p.get('id') is not None:
            ids.append(p['id'])
        if p.get('handle'):
            handles.append(p['handle'])

    has_more = len(prods) >= req_limit
    return {
        'success': True,
        'handle': handle,
        'page': req_page,
        'product_ids': ids,
        'product_handles': handles,
        'count': len(prods),
        'has_more': has_more,
        'next_page': (req_page + 1) if has_more else None,
    }


def inspect_ecommerce_link(url, metadata_only=False, per_page=250):
    """
    Lightweight pre-flight analyzer for any product or collection URL.
    Detects total products, total pages, items per page, currency, resolved JSON endpoint,
    and sample product fields so the admin can choose what details and page range to scrape.
    """
    import math

    target_url = (url or '').strip()
    if not target_url:
        return {'success': False, 'error': 'Please enter a URL to inspect.'}

    try:
        per_page = max(1, min(int(per_page or 250), 250))
    except (TypeError, ValueError):
        per_page = 250

    parsed = urllib.parse.urlparse(target_url)
    scheme = parsed.scheme or 'https'
    netloc = parsed.netloc
    path = parsed.path or ''

    total_products = None
    collection_title = None
    collection_handle = None

    # 1. Fast Shopify collection metadata (/collections/{handle}.json -> ~500 bytes, has products_count)
    col_match = re.search(r'/collections/([^/?#]+)', path)
    if col_match and not path.endswith('.json'):
        collection_handle = col_match.group(1)
        for host in _alternate_hosts(netloc):
            meta_url = f"{scheme}://{host}/collections/{collection_handle}.json"
            data, code = _http_get_json_with_retry(meta_url, timeout=8, allow_429_retry=False)
            if code == 200 and isinstance(data, dict) and isinstance(data.get('collection'), dict):
                col_obj = data['collection']
                collection_title = (col_obj.get('title') or '').strip() or collection_handle.replace('-', ' ').title()
                if col_obj.get('products_count') is not None:
                    try:
                        total_products = int(col_obj['products_count'])
                    except (TypeError, ValueError):
                        pass
                break

    if metadata_only and total_products is not None:
        return {
            'success': True,
            'url': target_url,
            'is_collection': True,
            'collection_title': collection_title or (collection_handle or 'Collection').replace('-', ' ').title(),
            'collection_handle': collection_handle or '',
            'total_products': total_products,
            'default_per_page': per_page,
            'total_pages': max(1, math.ceil(total_products / per_page)),
            'supports_custom_per_page': True,
            'per_page_options': [250, 150, 100, 50],
        }

    # 2. Sample probe (limit=10 -> fast <1s, gets sample product, currency, resolved_json_url, & HTML fallback)
    probe = scrape_ecommerce_product(url=target_url, page=1, limit=10)
    if not probe or not probe.get('success'):
        return {
            'success': False,
            'error': (probe or {}).get('error') or 'Unable to inspect link.',
            'http_status': (probe or {}).get('http_status'),
            'retryable': bool((probe or {}).get('retryable')),
        }

    is_collection = bool(probe.get('is_collection'))
    prods = probe.get('collection_products') or ([probe] if not is_collection else [])
    sample = prods[0] if prods else probe

    if not collection_title:
        collection_title = probe.get('collection_title') or probe.get('title') or 'Collection'
    if not collection_handle:
        collection_handle = probe.get('collection_handle') or ''

    resolved_json_url = probe.get('resolved_json_url')
    is_shopify_json = bool(resolved_json_url)
    if is_collection:
        default_per_page = 250 if is_shopify_json else max(1, len(prods))
    else:
        default_per_page = 1
        total_products = 1

    # Estimate total_products from HTML pagination or Shopify sitemap if collection.json didn't expose it
    if is_collection and total_products is None and not probe.get('has_more'):
        total_products = len(prods)

    total_pages = (
        max(1, math.ceil(total_products / default_per_page))
        if (total_products is not None and default_per_page > 0)
        else None
    )

    sample_vars = sample.get('variants') or []
    sample_imgs = sample.get('images') or []
    has_compare = bool(sample.get('compare_at_price')) or any(
        isinstance(v, dict) and v.get('compare_at_price') for v in sample_vars
    )

    sample_summary = {
        'title': sample.get('title') or '',
        'brand': sample.get('brand') or '',
        'sku': sample.get('sku') or '',
        'price': sample.get('price'),
        'compare_at_price': sample.get('compare_at_price'),
        'currency': sample.get('currency') or probe.get('currency') or 'USD',
        'variants_count': len(sample_vars),
        'sample_variants': [v.get('title') for v in sample_vars[:4] if isinstance(v, dict) and v.get('title')],
        'images_count': len(sample_imgs),
        'first_image': (sample_imgs[0].get('src') if isinstance(sample_imgs[0], dict) else sample_imgs[0]) if sample_imgs else '',
        'has_description': bool((sample.get('description') or '').strip()),
        'description_preview': ((sample.get('description') or '').strip()[:140]),
        'category_name': sample.get('category_name') or '',
        'product_type': sample.get('product_type') or '',
        'collection_name': sample.get('collection_name') or '',
        'collections': sample.get('collections') or [],
        'tags': sample.get('tags') or [],
        'has_compare_at_price': has_compare,
    }

    return {
        'success': True,
        'url': target_url,
        'is_collection': is_collection,
        'collection_title': collection_title,
        'collection_handle': collection_handle,
        'source_type': probe.get('source_type') or 'Web Extractor',
        'currency': sample_summary['currency'],
        'total_products': total_products,
        'default_per_page': default_per_page,
        'total_pages': total_pages,
        'supports_custom_per_page': is_shopify_json,
        'supports_collection_mapping': is_shopify_json,
        'per_page_options': [250, 150, 100, 50] if is_shopify_json else [default_per_page],
        'resolved_json_url': resolved_json_url,
        'sample_product': sample_summary,
    }
