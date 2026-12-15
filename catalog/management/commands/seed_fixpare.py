from django.core.management.base import BaseCommand
from django.utils.text import slugify
from decimal import Decimal
import datetime

from accounts.models import CustomUser, Address
from catalog.models import Category, Material, Collection, Product, ProductImage, ProductReview
from orders.models import Coupon, Order, OrderItem, OrderStatusUpdate
from core.models import ContactInquiry, StorefrontThemeSettings


class Command(BaseCommand):
    help = 'Seed Fixpare B2B phone parts catalog and repair shop partners.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--with-demo-orders',
            action='store_true',
            help='Also seed sample demo orders (disabled by default so only real orders use invoice series).',
        )

    def handle(self, *args, **options):
        self.stdout.write("Seeding Fixpare B2B Phone Parts Supply database...")

        # 1. Admin & Repair Shop Accounts
        admin_user, created = CustomUser.objects.get_or_create(
            email='admin@fixpare.com',
            defaults={
                'username': 'admin_fixpare',
                'first_name': 'Vikram',
                'last_name': 'Mehta',
                'shop_name': 'Fixpare Central Hub',
                'phone_number': '+91 98200 10001',
                'is_staff': True,
                'is_superuser': True,
                'is_email_verified': True,
                'account_tier': 'distributor',
            }
        )
        admin_user.set_password('fixpare2026')
        admin_user.is_staff = True
        admin_user.is_superuser = True
        admin_user.save()

        shop_users = []
        shops_data = [
            ('apex@repairshop.in', 'apex_care', 'Rajesh', 'Sharma', 'Apex Mobile Care', '27AABCA1234F1Z5', '+91 98201 44510', 'pro'),
            ('metro@gsmcare.in', 'metro_gsm', 'Imran', 'Khan', 'Metro GSM Fix Lab', '07AABCM5678G1Z9', '+91 98112 77820', 'distributor'),
            ('pixelhub@fixlab.in', 'pixel_hub', 'Ananya', 'Rao', 'PixelHub Micro-Soldering', '29AABCP9012H1Z2', '+91 99001 33415', 'pro'),
        ]
        for email, uname, fn, ln, sname, gst, phone, tier in shops_data:
            u, _ = CustomUser.objects.get_or_create(
                email=email,
                defaults={
                    'username': uname,
                    'first_name': fn,
                    'last_name': ln,
                    'shop_name': sname,
                    'gst_number': gst,
                    'phone_number': phone,
                    'account_tier': tier,
                    'is_email_verified': True,
                }
            )
            u.set_password('shop2026')
            u.save()
            shop_users.append(u)

        # 2. Categories
        categories_data = [
            ('Screens & Displays', 'screens-displays', 'Factory-tested OLED, AMOLED, and Incell digitizer assemblies.', 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=800&q=80', True, 1),
            ('Batteries & Power', 'batteries-power', 'Zero-cycle high-density Li-Ion cells with BMS protection ICs.', 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=800&q=80', True, 2),
            ('Charging Ports & Flex', 'charging-ports-flex', 'USB-C & Lightning dock flexes, FPC connectors, and power ribbons.', 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=800&q=80', True, 3),
            ('Camera Modules', 'camera-modules', 'OEM front TrueDepth and triple rear camera sensor modules.', 'https://images.unsplash.com/photo-1516035069371-29a1b244cc32?auto=format&fit=crop&w=800&q=80', True, 4),
            ('Back Glass & Housings', 'back-glass-housings', 'Big-hole rear glass panels, middle frames, and waterproof seals.', 'https://images.unsplash.com/photo-1610945415295-d9bbf067e59c?auto=format&fit=crop&w=800&q=80', True, 5),
            ('Micro-Soldering & Tools', 'micro-soldering-tools', 'Hot-air rework stations, BGA stencils, PMICs, and ESD bench mats.', 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=800&q=80', True, 6),
        ]
        cats = {}
        for name, slug, desc, img, feat, order in categories_data:
            cat, _ = Category.objects.update_or_create(
                slug=slug,
                defaults={'name': name, 'description': desc, 'image_url': img, 'is_featured': feat, 'order': order}
            )
            cats[slug] = cat

        # 3. Quality Grades (Materials)
        grades_data = [
            ('Original Service Pack', 'original-service-pack', 'Service Pack', 'Factory sealed OEM replacement unit'),
            ('OEM Pulled Grade A+', 'oem-pulled-grade-a', 'OEM Pulled', 'Zero-blemish genuine pulled assembly'),
            ('Soft OLED 120Hz', 'soft-oled-120hz', 'Soft OLED', 'Flexible COF substrate with OEM bezel geometry'),
            ('Hard OLED', 'hard-oled', 'Hard OLED', 'Cost-effective rigid OLED panel'),
            ('Incell LCD', 'incell-lcd', 'Incell LCD', 'Budget rigid LCD replacement'),
            ('Zero-Cycle Li-Ion', 'zero-cycle-li-ion', 'Zero-Cycle', '0-cycle diagnostic ready battery cell'),
        ]
        grades = {}
        for name, slug, badge, desc in grades_data:
            m, _ = Material.objects.update_or_create(
                slug=slug,
                defaults={'name': name, 'badge_label': badge, 'description': desc}
            )
            grades[slug] = m

        # 4. Device Brands (Collections)
        brands_data = [
            ('Apple iPhone', 'apple-iphone', 'iPhone 12 through 16 Pro Max Parts'),
            ('Samsung Galaxy', 'samsung-galaxy', 'S-Series, Z-Fold & A-Series Service Packs'),
            ('Google Pixel', 'google-pixel', 'Pixel 7, 8 & 9 Pro OEM Displays & Flex'),
            ('OnePlus', 'oneplus', 'OnePlus 11, 12 & Nord Series Components'),
            ('Xiaomi / Redmi', 'xiaomi-redmi', 'Redmi Note & Xiaomi Flagship Spares'),
            ('Workshop Tools & ICs', 'workshop-tools-ics', 'BGA Stencils, Flux & Rework Equipment'),
        ]
        brands = {}
        for name, slug, sub in brands_data:
            c, _ = Collection.objects.update_or_create(
                slug=slug,
                defaults={'name': name, 'subtitle': sub, 'is_active': True}
            )
            brands[slug] = c

        # 5. Phone Parts & Components
        parts_data = [
            {
                'sku': 'FXP-DSP-15PM',
                'title': 'iPhone 15 Pro Max 120Hz Soft OLED Display Assembly',
                'subtitle': 'LTPO ProMotion • True Tone IC Programmable • Oleophobic Glass',
                'category': 'screens-displays',
                'brand': 'apple-iphone',
                'grade': 'soft-oled-120hz',
                'style': 'display',
                'price': Decimal('89.00'),
                'compare_at_price': Decimal('112.00'),
                'inventory': 64,
                'karat_metal': 'Soft OLED 120Hz',
                'available_metals': 'Soft OLED 120Hz, OEM Pulled Grade A+',
                'gemstone': 'COF 120Hz IC • True Tone Ready',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 15 Pro Max (A2849 / A3105 / A3106)',
                'dims': 'FPC Dual-Connector • ESD Foam Tray',
                'featured': True,
                'bestseller': True,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1597740985671-2a8a3b80502e?auto=format&fit=crop&w=900&q=85',
                'desc': 'Factory-calibrated flexible Soft OLED display assembly for iPhone 15 Pro Max featuring 120Hz adaptive refresh, ultra-slim bezels, and pre-installed earpiece mesh.',
            },
            {
                'sku': 'FXP-DSP-S24U',
                'title': 'Samsung Galaxy S24 Ultra Service Pack AMOLED + Frame',
                'subtitle': 'Genuine Dynamic AMOLED 2X • Pre-Installed Titanium Frame',
                'category': 'screens-displays',
                'brand': 'samsung-galaxy',
                'grade': 'original-service-pack',
                'style': 'display',
                'price': Decimal('135.00'),
                'compare_at_price': Decimal('165.00'),
                'inventory': 38,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack',
                'gemstone': 'GH82 Service Pack • Ultrasonic FP Ready',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'Galaxy S24 Ultra (SM-S928B / SM-S928U)',
                'dims': 'With Chassis Frame • Sealed Box',
                'featured': True,
                'bestseller': True,
                'new': True,
                'img': 'https://images.unsplash.com/photo-1610945415295-d9bbf067e59c?auto=format&fit=crop&w=900&q=85',
                'desc': '100% Genuine Samsung Service Pack display module pre-bonded to the housing frame with side keys and thermal graphite sheet for rapid bench turnaround.',
            },
            {
                'sku': 'FXP-DSP-14PM',
                'title': 'iPhone 14 Pro Max OEM Pulled OLED Screen (Grade A+)',
                'subtitle': 'Zero-Scratch Original Apple Panel • Face ID Flex Excluded',
                'category': 'screens-displays',
                'brand': 'apple-iphone',
                'grade': 'oem-pulled-grade-a',
                'style': 'display',
                'price': Decimal('96.00'),
                'compare_at_price': Decimal('120.00'),
                'inventory': 22,
                'karat_metal': 'OEM Pulled Grade A+',
                'available_metals': 'OEM Pulled Grade A+, Soft OLED 120Hz',
                'gemstone': 'Original LG/Samsung Apple Panel',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 14 Pro Max (A2651 / A2893 / A2894)',
                'dims': 'Anti-Static Sleeve + Foam Box',
                'featured': True,
                'bestseller': False,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1511707171634-5f897ff02aa9?auto=format&fit=crop&w=900&q=85',
                'desc': 'Grade A+ pulled original OLED assembly tested for zero dead pixels, original sapphire glass clarity, and seamless True Tone transfer.',
            },
            {
                'sku': 'FXP-DSP-13P',
                'title': 'iPhone 13 / 13 Pro Incell FHD+ LCD Screen Assembly',
                'subtitle': 'High-Brightness Budget Replacement • 3D Touch Responsive',
                'category': 'screens-displays',
                'brand': 'apple-iphone',
                'grade': 'incell-lcd',
                'style': 'display',
                'price': Decimal('26.00'),
                'compare_at_price': Decimal('34.00'),
                'inventory': 140,
                'karat_metal': 'Incell LCD',
                'available_metals': 'Incell LCD, Hard OLED, Soft OLED 120Hz',
                'gemstone': '650-Nit Backlight IC',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 13 (A2482 / A2633)',
                'dims': '10-pc Tray Compatible',
                'featured': True,
                'bestseller': True,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1512941937669-90a1b58e7e9c?auto=format&fit=crop&w=900&q=85',
                'desc': 'Reliable Incell FHD+ assembly ideal for budget-conscious repair customers, featuring low power draw and clean polarized viewing angles.',
            },
            {
                'sku': 'FXP-DSP-P8P',
                'title': 'Google Pixel 8 Pro Original OLED + Fingerprint Flex',
                'subtitle': 'Factory Calibrated Super Actua Panel • Adhesive Pre-Cut',
                'category': 'screens-displays',
                'brand': 'google-pixel',
                'grade': 'original-service-pack',
                'style': 'display',
                'price': Decimal('108.00'),
                'compare_at_price': Decimal('130.00'),
                'inventory': 19,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack',
                'gemstone': 'Optical Fingerprint Sensor Included',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'Google Pixel 8 Pro (GC3VE / G1MNW)',
                'dims': 'ESD Sealed Carton',
                'featured': True,
                'bestseller': False,
                'new': True,
                'img': 'https://images.unsplash.com/photo-1598327105666-5b89351aff97?auto=format&fit=crop&w=900&q=85',
                'desc': 'Official Google Pixel 8 Pro OLED assembly with pre-mounted optical fingerprint scanner and calibration seal.',
            },
            {
                'sku': 'FXP-BAT-14P',
                'title': 'iPhone 14 Pro Zero-Cycle Diagnostic Battery (3200mAh)',
                'subtitle': 'TI BMS Chipset • Pre-Applied Pull-Tab Adhesive Included',
                'category': 'batteries-power',
                'brand': 'apple-iphone',
                'grade': 'zero-cycle-li-ion',
                'style': 'battery',
                'price': Decimal('19.50'),
                'compare_at_price': Decimal('26.00'),
                'inventory': 185,
                'karat_metal': 'Zero-Cycle Li-Ion',
                'available_metals': 'Zero-Cycle Li-Ion, Original Service Pack',
                'gemstone': 'TI SN27546 BMS • 0 Cycles',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 14 Pro (A2650 / A2889)',
                'dims': '3.87V • 12.38Wh • UN38.3 Safe',
                'featured': True,
                'bestseller': True,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1601784551446-20c9e07cdbdb?auto=format&fit=crop&w=900&q=85',
                'desc': 'High-density zero-cycle lithium-ion replacement battery with Texas Instruments protection PCB and OEM adhesive strips.',
            },
            {
                'sku': 'FXP-BAT-S23U',
                'title': 'Samsung Galaxy S23 Ultra OEM Li-Ion Battery (5000mAh)',
                'subtitle': 'EB-BS918ABY • 45W Super Fast Charge Supported',
                'category': 'batteries-power',
                'brand': 'samsung-galaxy',
                'grade': 'original-service-pack',
                'style': 'battery',
                'price': Decimal('22.00'),
                'compare_at_price': Decimal('29.00'),
                'inventory': 95,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack, Zero-Cycle Li-Ion',
                'gemstone': '45W PD Thermal Sensor',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'Galaxy S23 Ultra (SM-S918B)',
                'dims': '5000mAh • Pre-Cut Adhesive',
                'featured': True,
                'bestseller': False,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1609091839311-d5365f9ff1c5?auto=format&fit=crop&w=900&q=85',
                'desc': 'Original spec Samsung EB-BS918ABY battery cell tested for 45W super-fast charging stability and zero swelling.',
            },
            {
                'sku': 'FXP-CHG-15C',
                'title': 'iPhone 15 / 15 Plus USB-C Charging Port & Mic Flex',
                'subtitle': 'OEM Grade Gold-Plated Pins • Waterproof O-Ring Gasket',
                'category': 'charging-ports-flex',
                'brand': 'apple-iphone',
                'grade': 'oem-pulled-grade-a',
                'style': 'charging',
                'price': Decimal('14.00'),
                'compare_at_price': Decimal('19.00'),
                'inventory': 120,
                'karat_metal': 'OEM Pulled Grade A+',
                'available_metals': 'OEM Pulled Grade A+, Original Service Pack',
                'gemstone': 'Dual Mic + USB-C 20Gbps Flex',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 15 / 15 Plus',
                'dims': 'Anti-Static Blister Pack',
                'featured': True,
                'bestseller': True,
                'new': True,
                'img': 'https://images.unsplash.com/photo-1518770660439-4636190af475?auto=format&fit=crop&w=900&q=85',
                'desc': 'Complete USB-C dock connector flex assembly with primary microphone, barometer mesh, and waterproofing gasket.',
            },
            {
                'sku': 'FXP-CAM-14PM',
                'title': 'iPhone 14 Pro Max 48MP Triple Rear Camera Module',
                'subtitle': 'OEM Pulled Sensor • OIS Tested • Zero Dust Spots',
                'category': 'camera-modules',
                'brand': 'apple-iphone',
                'grade': 'oem-pulled-grade-a',
                'style': 'camera',
                'price': Decimal('64.00'),
                'compare_at_price': Decimal('82.00'),
                'inventory': 17,
                'karat_metal': 'OEM Pulled Grade A+',
                'available_metals': 'OEM Pulled Grade A+',
                'gemstone': '48MP Main + 12MP Telephoto + UW',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 14 Pro Max (A2651 / A2894)',
                'dims': 'Optical Dust-Sealed Pod',
                'featured': False,
                'bestseller': False,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1516035069371-29a1b244cc32?auto=format&fit=crop&w=900&q=85',
                'desc': 'Bench-verified original triple camera module checked for autofocus speed, sensor-shift OIS, and clean macro clarity.',
            },
            {
                'sku': 'FXP-HSG-15P',
                'title': 'iPhone 15 Pro MagSafe Back Glass + Ring (Natural Titanium)',
                'subtitle': 'Pre-Installed Wireless Charging Coil & Camera Bezel',
                'category': 'back-glass-housings',
                'brand': 'apple-iphone',
                'grade': 'original-service-pack',
                'style': 'housing',
                'price': Decimal('28.00'),
                'compare_at_price': Decimal('36.00'),
                'inventory': 52,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack, OEM Pulled Grade A+',
                'gemstone': 'MagSafe Coil + NFC Flex Attached',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'iPhone 15 Pro (A2848 / A3102)',
                'dims': 'Laser-Exact Fit • Adhesive Included',
                'featured': False,
                'bestseller': True,
                'new': True,
                'img': 'https://images.unsplash.com/photo-1695048133142-1a20484d2569?auto=format&fit=crop&w=900&q=85',
                'desc': 'Matte-textured replacement back glass assembly with pre-bonded MagSafe wireless charging coil and rear microphone flex.',
            },
            {
                'sku': 'FXP-DSP-OP12',
                'title': 'OnePlus 12 120Hz Curved AMOLED + Frame Assembly',
                'subtitle': 'Original Service Pack • Gorilla Glass Victus 2',
                'category': 'screens-displays',
                'brand': 'oneplus',
                'grade': 'original-service-pack',
                'style': 'display',
                'price': Decimal('92.00'),
                'compare_at_price': Decimal('115.00'),
                'inventory': 8,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack',
                'gemstone': '4500-Nit Peak LTPO Panel',
                'carat_weight': '6 Months DOA Warranty',
                'compat': 'OnePlus 12 (CPH2573 / PJD110)',
                'dims': 'With Mid-Frame • ESD Box',
                'featured': False,
                'bestseller': False,
                'new': True,
                'img': 'https://images.unsplash.com/photo-1580910051074-3eb694886505?auto=format&fit=crop&w=900&q=85',
                'desc': 'Original OnePlus 12 curved AMOLED display pre-assembled into the mid-frame for rapid shop replacement.',
            },
            {
                'sku': 'FXP-TLS-BGA1',
                'title': 'Fixpare Pro BGA Reballing & Micro-Soldering Bench Kit',
                'subtitle': '14-Piece Stencil Set + Amtech Flux + 138°C Low-Melt Paste',
                'category': 'micro-soldering-tools',
                'brand': 'workshop-tools-ics',
                'grade': 'original-service-pack',
                'style': 'tools',
                'price': Decimal('42.00'),
                'compare_at_price': Decimal('55.00'),
                'inventory': 7,
                'karat_metal': 'Original Service Pack',
                'available_metals': 'Original Service Pack',
                'gemstone': 'A15/A16/A17 & Snapdragon Stencils',
                'carat_weight': '1 Year Tool Warranty',
                'compat': 'Universal Motherboard Repair Bench',
                'dims': 'ESD Magnetic Organizing Case',
                'featured': False,
                'bestseller': True,
                'new': False,
                'img': 'https://images.unsplash.com/photo-1581092160607-ee22621dd758?auto=format&fit=crop&w=900&q=85',
                'desc': 'Complete board-level BGA reballing stencil bundle with low-melt solder paste, no-clean flux syringes, and precision titanium tweezers.',
            },
        ]

        created_products = []
        for pdata in parts_data:
            prod, _ = Product.objects.update_or_create(
                sku=pdata['sku'],
                defaults={
                    'title': pdata['title'],
                    'subtitle': pdata['subtitle'],
                    'category': cats[pdata['category']],
                    'collection': brands[pdata['brand']],
                    'style': pdata['style'],
                    'price': pdata['price'],
                    'compare_at_price': pdata['compare_at_price'],
                    'inventory': pdata['inventory'],
                    'is_available': True,
                    'is_featured': pdata['featured'],
                    'is_bestseller': pdata['bestseller'],
                    'is_new_arrival': pdata['new'],
                    'karat_metal': pdata['karat_metal'],
                    'available_metals': pdata['available_metals'],
                    'gemstone': pdata['gemstone'],
                    'carat_weight': pdata['carat_weight'],
                    'chain_length_or_size': pdata['compat'],
                    'dimensions': pdata['dims'],
                    'description': pdata['desc'],
                    'wholesale_min_qty': 5,
                    'wholesale_discount_pct': 12,
                }
            )
            prod.materials.add(grades[pdata['grade']])
            ProductImage.objects.get_or_create(
                product=prod,
                is_primary=True,
                defaults={'image_url': pdata['img'], 'alt_text': pdata['title'], 'order': 0}
            )
            created_products.append(prod)

        # 6. Coupons
        Coupon.objects.get_or_create(
            code='SHOP10',
            defaults={'discount_percent': 10, 'is_percent': True, 'active': True, 'description': '10% Off First Repair Shop Order'}
        )
        Coupon.objects.get_or_create(
            code='BULK15',
            defaults={'discount_percent': 15, 'is_percent': True, 'min_spend': Decimal('200.00'), 'active': True, 'description': '15% Off Wholesale Orders $200+'}
        )

        # 7. Sample Wholesale Orders (only when explicitly requested via --with-demo-orders)
        if options.get('with_demo_orders') and Order.objects.count() == 0:
            sample_orders = [
                ('FXP-202612-884102', shop_users[0], 'PENDING', 'PAID', 'B2B UPI / NetBanking / Card', 'Mumbai', 'Maharashtra', '400004', 'Shop 14, Lamington Road Electronics Market', [(created_products[0], 3), (created_products[5], 5)]),
                ('FXP-202612-884103', shop_users[1], 'PROCESSING', 'PAID', 'Net-15 Partner Credit', 'New Delhi', 'Delhi', '110005', 'Gaffar Market, Karol Bagh, Shop 42B', [(created_products[1], 2), (created_products[7], 6)]),
                ('FXP-202612-884104', shop_users[2], 'SHIPPED', 'PAID', 'B2B UPI / NetBanking / Card', 'Bengaluru', 'Karnataka', '560002', 'SP Road Tech Plaza, 2nd Floor', [(created_products[2], 2), (created_products[11], 1)]),
                ('FXP-202612-884105', shop_users[0], 'DELIVERED', 'PAID', 'B2B UPI / NetBanking / Card', 'Mumbai', 'Maharashtra', '400004', 'Shop 14, Lamington Road Electronics Market', [(created_products[3], 5), (created_products[6], 4)]),
                ('FXP-202612-884106', shop_users[1], 'PENDING', 'PENDING', 'Express Cash on Delivery (COD)', 'New Delhi', 'Delhi', '110005', 'Gaffar Market, Karol Bagh, Shop 42B', [(created_products[4], 2)]),
            ]
            for idx, (onum, u, st, pst, pmethod, city, state, zipc, street, line_items) in enumerate(sample_orders):
                subtotal = sum(p.price * q for p, q in line_items)
                order = Order.objects.create(
                    order_number=onum,
                    user=u,
                    email=u.email,
                    full_name=u.get_full_name(),
                    shop_name=u.shop_name,
                    gst_number=u.gst_number,
                    phone=u.phone_number,
                    shipping_street=street,
                    shipping_city=city,
                    shipping_state=state,
                    shipping_zip=zipc,
                    shipping_country='India',
                    status=st,
                    payment_status=pst,
                    payment_method=pmethod,
                    carrier='Fixpare Express B2B Courier',
                    tracking_number=f"FXP-AWB-{77120 + idx}" if st in ('SHIPPED', 'DELIVERED') else '',
                    subtotal=subtotal,
                    total_amount=subtotal,
                    gift_wrapping=True,
                )
                for p, q in line_items:
                    OrderItem.objects.create(
                        order=order,
                        product=p,
                        product_name=p.title,
                        product_sku=p.sku,
                        product_image=p.primary_image,
                        selected_size=f"{q} pcs Wholesale",
                        selected_material=p.karat_metal,
                        unit_price=p.price,
                        quantity=q,
                    )
                OrderStatusUpdate.objects.create(
                    order=order,
                    status=st,
                    title=f"Order {order.get_status_display()}",
                    description="Logged via Fixpare B2B Hub Telemetry.",
                    location="Fixpare Mumbai Central Hub"
                )

        # 8. Sample Shop Inquiries
        if ContactInquiry.objects.count() == 0:
            ContactInquiry.objects.create(
                name='Apex Mobile Care',
                email='apex@repairshop.in',
                subject='Bulk 25-Tray Quote — iPhone 15 Pro Max Soft OLED',
                message='Looking for monthly standing pricing on 25x iPhone 15 Pro Max Soft OLED panels with GST invoice.',
                is_resolved=False,
            )
            ContactInquiry.objects.create(
                name='PixelHub Micro-Soldering',
                email='pixelhub@fixlab.in',
                subject='PMIC & Hydra IC Wholesale Availability',
                message='Do you stock SN2611A0 and Hydra U2 charging ICs in reels of 50 pcs?',
                is_resolved=True,
            )

        # 9. Initialize Theme Singleton
        StorefrontThemeSettings.get_solo()

        self.stdout.write(self.style.SUCCESS(
            f"Seeded Fixpare successfully: {Product.objects.count()} phone parts, "
            f"{Order.objects.count()} wholesale orders, {CustomUser.objects.count()} accounts."
        ))
