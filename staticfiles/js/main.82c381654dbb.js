// Fixpare B2B Phone Parts - Main Interactive Scripts

document.addEventListener('DOMContentLoaded', () => {
    initProductGalleryZoom();
    initCartDrawer();
    initMobileNavDrawer();
    initDeliveryPincode();
    initSearchPlaceholderRotation();
    initCardTouchSwiping();
    initNavDropdowns();
    initEdgeSessionHydration();
});

// 1. High-Resolution Magnifying Zoom for Product Detail Page
function initProductGalleryZoom() {
    const zoomContainers = document.querySelectorAll('.interactive-zoom');
    zoomContainers.forEach(container => {
        const img = container.querySelector('img');
        if (!img) return;

        container.addEventListener('mousemove', (e) => {
            const rect = container.getBoundingClientRect();
            const x = ((e.clientX - rect.left) / rect.width) * 100;
            const y = ((e.clientY - rect.top) / rect.height) * 100;
            img.style.transformOrigin = `${x}% ${y}%`;
            img.style.transform = 'scale(2.0)';
        });

        container.addEventListener('mouseleave', () => {
            img.style.transform = 'scale(1)';
            img.style.transformOrigin = 'center center';
        });
    });

    // Thumbnail Switcher
    const thumbnails = document.querySelectorAll('.gallery-thumb');
    const mainImg = document.getElementById('mainProductImage');
    if (thumbnails.length && mainImg) {
        thumbnails.forEach(thumb => {
            thumb.addEventListener('click', () => {
                const newSrc = thumb.dataset.fullSrc || thumb.src;
                mainImg.src = newSrc;
                thumbnails.forEach(t => t.classList.remove('border-light-primary', 'ring-2', 'ring-light-primary'));
                thumb.classList.add('border-light-primary', 'ring-2', 'ring-light-primary');
            });
        });
    }
}

// 2. Slide-Out Cart Drawer Controls
function initCartDrawer() {
    const drawer = document.getElementById('cartDrawer');
    const overlay = document.getElementById('cartOverlay');
    const openBtns = document.querySelectorAll('.open-cart-drawer');
    const closeBtn = document.getElementById('closeCartDrawer');

    if (!drawer || !overlay) return;

    function openDrawer() {
        drawer.classList.remove('translate-x-full');
        overlay.classList.remove('hidden');
        document.body.style.overflow = 'hidden';
    }

    function closeDrawer() {
        drawer.classList.add('translate-x-full');
        overlay.classList.add('hidden');
        document.body.style.overflow = '';
    }

    openBtns.forEach(btn => {
        btn.addEventListener('click', (e) => {
            if (window.location.pathname.includes('/cart/')) return;
            e.preventDefault();
            openDrawer();
        });
    });

    if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
    if (overlay) overlay.addEventListener('click', closeDrawer);
}

// 3. Mobile Navigation Drawer Controls
function initMobileNavDrawer() {
    const drawer = document.getElementById('mobileNavDrawer');
    const overlay = document.getElementById('mobileDrawerOverlay');
    const openBtn = document.getElementById('mobileMenuBtn');
    const closeBtn = document.getElementById('closeMobileDrawerBtn');

    if (!drawer || !overlay || !openBtn) return;

    function openMobileDrawer() {
        drawer.classList.remove('-translate-x-full');
        overlay.classList.remove('hidden');
        document.body.style.overflow = 'hidden';
    }

    function closeMobileDrawer() {
        drawer.classList.add('-translate-x-full');
        overlay.classList.add('hidden');
        document.body.style.overflow = '';
    }

    openBtn.addEventListener('click', openMobileDrawer);
    if (closeBtn) closeBtn.addEventListener('click', closeMobileDrawer);
    if (overlay) overlay.addEventListener('click', closeMobileDrawer);
}

// 4. Copy to Clipboard Utility
function copyToClipboard(text, elementId) {
    navigator.clipboard.writeText(text).then(() => {
        const el = document.getElementById(elementId);
        if (el) {
            const originalText = el.innerText;
            el.innerText = 'Copied!';
            el.classList.add('text-success');
            setTimeout(() => {
                el.innerText = originalText;
                el.classList.remove('text-success');
            }, 2000);
        }
    });
}

// 5. Where to Deliver? Delivery Pincode Modal & Hydration
function initDeliveryPincode() {
    const savedPin = localStorage.getItem('fixpare_pincode');
    const savedCity = localStorage.getItem('fixpare_city');
    if (savedPin) {
        updateHeaderPincodeDisplay(savedPin, savedCity);
    }
}

function openPincodeModal() {
    const modal = document.getElementById('pincodeModal');
    if (modal) {
        modal.classList.remove('hidden');
        const input = document.getElementById('modalPincodeInput');
        if (input) {
            input.value = localStorage.getItem('fixpare_pincode') || '';
            input.focus();
        }
    }
}

function closePincodeModal() {
    const modal = document.getElementById('pincodeModal');
    if (modal) modal.classList.add('hidden');
}

function applyPincode(e) {
    if (e) e.preventDefault();
    const input = document.getElementById('modalPincodeInput');
    const code = input ? input.value.trim() : '';
    if (!code || code.length < 4) {
        showPincodeFeedback('Please enter a valid 5 or 6 digit pincode', false);
        return;
    }
    savePincode(code);
}

function setQuickPincode(code, city) {
    const input = document.getElementById('modalPincodeInput');
    if (input) input.value = code;
    savePincode(code, city);
}

function matchWarehouseForPincode(code) {
    const jsonEl = document.getElementById('fixpare-warehouses-json');
    if (!jsonEl) return null;
    try {
        const hubs = JSON.parse(jsonEl.textContent || '[]');
        const cleanPin = String(code || '').replace(/\s+/g, '');
        for (const hub of hubs) {
            const tokens = Array.isArray(hub.tokens) ? hub.tokens : [];
            for (const t of tokens) {
                if (t.length <= 4 ? cleanPin.startsWith(t) : cleanPin === t) {
                    return hub;
                }
            }
        }
    } catch (e) {}
    return null;
}

function savePincode(code, city) {
    const matchedHub = matchWarehouseForPincode(code);
    const resolvedCity = city || (matchedHub ? matchedHub.city : '');
    localStorage.setItem('fixpare_pincode', code);
    if (resolvedCity) localStorage.setItem('fixpare_city', resolvedCity);
    updateHeaderPincodeDisplay(code, resolvedCity);
    if (matchedHub && matchedHub.supports_60_min) {
        showPincodeFeedback(`✓ 60-Minute Rapid Local Dispatch available from ${matchedHub.name} (${matchedHub.code}) to ${code}!`, true);
    } else if (matchedHub) {
        showPincodeFeedback(`✓ Same-day dispatch available from ${matchedHub.name} (${matchedHub.code}) to ${code}!`, true);
    } else {
        showPincodeFeedback(`✓ Express B2B dispatch available to ${resolvedCity || 'your shop'} (${code}) — Same-day shipping before 5 PM!`, true);
    }
    setTimeout(() => {
        closePincodeModal();
    }, 1200);
}

function updateHeaderPincodeDisplay(code, city) {
    const titleEl = document.getElementById('deliveryTitleText');
    const subEl = document.getElementById('deliverySubtitleText');
    if (titleEl && subEl) {
        if (code) {
            titleEl.textContent = `Deliver to: ${code}`;
            subEl.textContent = city ? `${city} (Change)` : 'Change Pincode';
        } else {
            titleEl.textContent = 'Where to Deliver?';
            subEl.textContent = 'Update Delivery Pincode';
        }
    }
}

function showPincodeFeedback(msg, isSuccess) {
    const fb = document.getElementById('pincodeFeedback');
    if (!fb) return;
    fb.classList.remove('hidden');
    if (isSuccess) {
        fb.className = 'mt-4 p-3 rounded-lg border text-xs bg-success-container text-on-success-container border-success/30 font-medium';
    } else {
        fb.className = 'mt-4 p-3 rounded-lg border text-xs bg-light-error-container text-light-on-error-container border-light-error/30 font-medium';
    }
    fb.innerHTML = msg;
}

// 6. Dynamic Rotating Search Placeholder (GIVA style: Search "Pendants")
const searchPlaceholders = [
    'Search "iPhone 15 Pro Max OLED"',
    'Search "Galaxy S24 Ultra Screen"',
    'Search "Zero-Cycle Battery"',
    'Search "USB-C Charging Flex"',
    'Search "OnePlus 12 AMOLED"',
    'Search "Rear Camera Module"',
    'Search "BGA Stencil & Flux"',
    'Search "Back Glass Housing"'
];
let currentPlaceholderIdx = 0;

function initSearchPlaceholderRotation() {
    setInterval(() => {
        const desktopInput = document.getElementById('mainSearchInput');
        const mobileInput = document.getElementById('mobileSearchInput');
        currentPlaceholderIdx = (currentPlaceholderIdx + 1) % searchPlaceholders.length;
        const nextText = searchPlaceholders[currentPlaceholderIdx];
        
        if (desktopInput && document.activeElement !== desktopInput) {
            desktopInput.setAttribute('placeholder', nextText);
        }
        if (mobileInput && document.activeElement !== mobileInput) {
            mobileInput.setAttribute('placeholder', nextText);
        }
    }, 2800);
}

// 7. Multi-Image Product Card Swiping & Navigation (Mia by Tanishq / GIVA style)
function swipeCardImage(prodId, direction) {
    const mediaContainer = document.getElementById('card-media-' + prodId);
    const img = document.getElementById('card-img-' + prodId);
    if (!mediaContainer || !img) return;

    let images = [];
    try {
        const raw = mediaContainer.dataset.images;
        images = typeof raw === 'string' ? JSON.parse(raw) : (raw || []);
    } catch (e) {
        images = [];
    }
    
    // Fallback to data attributes if dataset.images isn't present
    if (!images.length) {
        if (img.dataset.primary) images.push(img.dataset.primary);
        if (img.dataset.secondary && img.dataset.secondary !== img.dataset.primary) {
            images.push(img.dataset.secondary);
        }
    }

    if (images.length <= 1) return;

    let currentIndex = parseInt(mediaContainer.dataset.current || '0', 10);
    if (isNaN(currentIndex)) currentIndex = 0;

    let nextIndex = (currentIndex + direction + images.length) % images.length;
    mediaContainer.dataset.current = nextIndex;

    // Smooth subtle cross-fade transition
    img.style.opacity = '0.7';
    img.src = images[nextIndex];
    setTimeout(() => {
        img.style.opacity = '1';
    }, 120);

    // Update dynamic dots
    const dots = mediaContainer.querySelectorAll('.carousel-dot-' + prodId);
    dots.forEach((dot, idx) => {
        if (idx === nextIndex) {
            dot.className = 'carousel-dot-' + prodId + ' h-1 rounded-full shadow-sm transition-all duration-300 w-4 bg-white';
        } else {
            dot.className = 'carousel-dot-' + prodId + ' h-1 rounded-full shadow-sm transition-all duration-300 w-1.5 bg-white/60';
        }
    });
}

function goToCardImage(prodId, targetIndex) {
    const mediaContainer = document.getElementById('card-media-' + prodId);
    const img = document.getElementById('card-img-' + prodId);
    if (!mediaContainer || !img) return;

    let images = [];
    try {
        const raw = mediaContainer.dataset.images;
        images = typeof raw === 'string' ? JSON.parse(raw) : (raw || []);
    } catch (e) {
        images = [];
    }
    if (images.length <= targetIndex || targetIndex < 0) return;

    mediaContainer.dataset.current = targetIndex;
    img.style.opacity = '0.7';
    img.src = images[targetIndex];
    setTimeout(() => {
        img.style.opacity = '1';
    }, 120);

    const dots = mediaContainer.querySelectorAll('.carousel-dot-' + prodId);
    dots.forEach((dot, idx) => {
        if (idx === targetIndex) {
            dot.className = 'carousel-dot-' + prodId + ' h-1 rounded-full shadow-sm transition-all duration-300 w-4 bg-white';
        } else {
            dot.className = 'carousel-dot-' + prodId + ' h-1 rounded-full shadow-sm transition-all duration-300 w-1.5 bg-white/60';
        }
    });
}

function toggleCardImage(prodId, direction) {
    swipeCardImage(prodId, direction === 'prev' ? -1 : 1);
}

// 8. Mobile Touch Swipe Gesture Support for Product Cards
function initCardTouchSwiping() {
    const cardMediaList = document.querySelectorAll('[id^="card-media-"]');
    cardMediaList.forEach(container => {
        let touchStartX = 0;
        let touchEndX = 0;

        container.addEventListener('touchstart', (e) => {
            touchStartX = e.changedTouches[0].screenX;
        }, { passive: true });

        container.addEventListener('touchend', (e) => {
            touchEndX = e.changedTouches[0].screenX;
            const diff = touchEndX - touchStartX;
            if (Math.abs(diff) > 40) {
                const prodId = container.dataset.cardId;
                if (prodId) {
                    if (diff < 0) {
                        swipeCardImage(prodId, 1); // Swipe left -> next image
                    } else {
                        swipeCardImage(prodId, -1); // Swipe right -> prev image
                    }
                }
            }
        }, { passive: true });
    });
}

// 9. Navigation Dropdown Click & Touch Handlers
function initNavDropdowns() {
    const dropdownTriggers = document.querySelectorAll('.nav-dropdown-trigger');
    dropdownTriggers.forEach(trigger => {
        const toggleBtn = trigger.querySelector('a, button, span');
        if (!toggleBtn) return;

        // Toggle on click/tap for touch and tablet devices
        toggleBtn.addEventListener('click', (e) => {
            const menu = trigger.querySelector('.nav-dropdown-menu');
            if (menu) {
                if (window.innerWidth < 1024 || 'ontouchstart' in window) {
                    e.preventDefault();
                    trigger.classList.toggle('open');
                }
            }
        });
    });

    // Close on click outside
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.nav-dropdown-trigger')) {
            dropdownTriggers.forEach(t => t.classList.remove('open'));
        }
    });
}

// 10. Hydrate user/cart/wishlist UI and CSRF tokens on edge-cached public pages
function initEdgeSessionHydration() {
    const isEdgeCached = Boolean(document.querySelector('meta[name="fxp-edge-cached"]'));
    if (!isEdgeCached) return;

    let sessionSyncPromise = null;
    let csrfSynced = false;

    function syncSessionState() {
        if (sessionSyncPromise) return sessionSyncPromise;
        sessionSyncPromise = fetch('/api/session-state/', {
            credentials: 'same-origin',
            headers: { 'Accept': 'application/json' },
        })
            .then(resp => (resp.ok ? resp.json() : null))
            .then(data => {
                if (!data) return null;
                applySessionState(data);
                csrfSynced = true;
                return data;
            })
            .catch(() => null);
        return sessionSyncPromise;
    }

    function applySessionState(data) {
        if (data.csrf_token) {
            document.querySelectorAll('input[name="csrfmiddlewaretoken"]').forEach(input => {
                input.value = data.csrf_token;
            });
        }

        const cartCountEl = document.getElementById('cart-count');
        if (cartCountEl && typeof data.cart_count === 'number') {
            cartCountEl.textContent = String(data.cart_count);
        }

        const drawerTitle = document.getElementById('cart-drawer-title');
        if (drawerTitle && typeof data.cart_count === 'number') {
            drawerTitle.textContent = `Parts Cart (${data.cart_count})`;
        }

        const drawerSubtotal = document.getElementById('cart-drawer-subtotal');
        if (drawerSubtotal && data.cart_subtotal_inr !== undefined) {
            drawerSubtotal.textContent = `₹${data.cart_subtotal_inr}`;
        }

        const drawerItems = document.getElementById('cart-drawer-items');
        if (drawerItems && Array.isArray(data.cart_items)) {
            drawerItems.textContent = '';
            if (data.cart_items.length === 0) {
                const empty = document.createElement('p');
                empty.className = 'font-body text-body-md text-light-on-surface-variant text-center py-10';
                empty.textContent = 'Your wholesale parts cart is empty.';
                drawerItems.appendChild(empty);
            } else {
                data.cart_items.forEach(item => {
                    const row = document.createElement('div');
                    row.className = 'p-3 rounded bg-light-surface-container-low border border-light-outline-variant flex items-center gap-3';

                    const img = document.createElement('img');
                    img.src = item.image || '';
                    img.alt = item.title || '';
                    img.className = 'w-14 h-14 rounded-sm object-cover bg-white';

                    const info = document.createElement('div');
                    info.className = 'min-w-0 flex-1';

                    const title = document.createElement('div');
                    title.className = 'font-title text-body-md font-semibold text-light-on-surface truncate';
                    title.textContent = item.title || '';

                    const meta = document.createElement('div');
                    meta.className = 'font-mono text-mono-sm text-light-on-surface-variant';
                    meta.textContent = `${item.material || ''} • Qty ${item.quantity || 1}`;

                    const price = document.createElement('div');
                    price.className = 'font-mono text-body-sm font-semibold text-light-primary mt-1';
                    price.textContent = `₹${item.line_total_inr_display || '0'}`;

                    info.appendChild(title);
                    info.appendChild(meta);
                    info.appendChild(price);
                    row.appendChild(img);
                    row.appendChild(info);
                    drawerItems.appendChild(row);
                });
            }
        }

        const wishlistBadge = document.getElementById('wishlist-count-badge');
        if (wishlistBadge && typeof data.wishlist_count === 'number') {
            wishlistBadge.textContent = String(data.wishlist_count);
            wishlistBadge.classList.toggle('hidden', data.wishlist_count <= 0);
        }

        const accountLink = document.getElementById('header-account-link');
        if (accountLink && data.authenticated) {
            accountLink.href = data.profile_url || '/accounts/profile/';
            accountLink.className = 'hidden sm:inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded bg-light-surface-container-lowest text-light-on-surface border border-light-outline-variant font-label text-label-md hover:border-light-primary transition-colors duration-state-change ease-state-change';
            accountLink.textContent = '';

            const dot = document.createElement('span');
            dot.className = 'w-2 h-2 rounded-full bg-success inline-block';
            const label = document.createElement('span');
            label.className = 'max-w-[110px] truncate';
            label.textContent = data.shop_name || 'Shop';

            accountLink.appendChild(dot);
            accountLink.appendChild(label);
        }
    }

    if (document.cookie.split('; ').some(c => c === 'fxp_session_ui=1')) {
        syncSessionState();
    }

    document.addEventListener('submit', (e) => {
        const form = e.target;
        if (!(form instanceof HTMLFormElement)) return;
        if ((form.method || 'GET').toUpperCase() !== 'POST') return;
        if (csrfSynced) return;
        const csrfInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
        if (!csrfInput) return;

        e.preventDefault();
        syncSessionState().then(() => {
            form.submit();
        });
    });
}
