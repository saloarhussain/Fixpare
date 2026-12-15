from django.db import models
from django.conf import settings
from decimal import Decimal
from catalog.models import Product
import uuid
import datetime


def ensure_orders_migrated():
    """Ensure orders migrations are applied (needed on Vercel where build skips migrate)."""
    from django.db import connection
    from django.core.management import call_command

    if getattr(connection, 'needs_rollback', False):
        connection.rollback()
    call_command('migrate', 'orders', verbosity=0, interactive=False)


class Coupon(models.Model):
    code = models.CharField(max_length=50, unique=True)
    discount_percent = models.PositiveIntegerField(default=10, help_text="Discount in percent (e.g. 15 for 15%)")
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    is_percent = models.BooleanField(default=True)
    min_spend = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    active = models.BooleanField(default=True)
    description = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        if self.is_percent:
            return f"{self.code} ({self.discount_percent}% OFF)"
        return f"{self.code} (${self.discount_amount} OFF)"


class Order(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending Confirmation'),
        ('PROCESSING', 'ESD QC & Packing'),
        ('SHIPPED', 'Dispatched & In Transit'),
        ('DELIVERED', 'Delivered to Shop'),
        ('CANCELLED', 'Cancelled'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('PAID', 'Payment Captured'),
        ('PENDING', 'Payment Pending / COD'),
        ('REFUNDED', 'Refunded'),
    ]

    order_number = models.CharField(max_length=32, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='orders')

    # Repair shop & contact information
    email = models.EmailField(verbose_name="Shop / Notification Email")
    full_name = models.CharField(max_length=150, verbose_name="Technician / Buyer Name")
    shop_name = models.CharField(max_length=150, blank=True, default='', verbose_name="Repair Shop Name")
    gst_number = models.CharField(max_length=32, blank=True, default='', verbose_name="GSTIN / Tax ID")
    phone = models.CharField(max_length=30, blank=True, null=True, verbose_name="Phone Number")

    # Shipping Details
    shipping_street = models.CharField(max_length=255)
    shipping_apartment = models.CharField(max_length=100, blank=True, null=True)
    shipping_city = models.CharField(max_length=100)
    shipping_state = models.CharField(max_length=100)
    shipping_zip = models.CharField(max_length=20)
    shipping_country = models.CharField(max_length=100, default='India')

    # OMS & Logistics
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='PAID')
    payment_method = models.CharField(max_length=80, default='B2B UPI / NetBanking / Card')

    # Fulfillment & Tracking
    warehouse = models.ForeignKey(
        'core.Warehouse',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
        verbose_name="Dispatch Warehouse",
    )
    carrier = models.CharField(max_length=100, default='Fixpare Express B2B Courier')
    tracking_number = models.CharField(max_length=100, blank=True, null=True)
    tracking_url = models.URLField(max_length=500, blank=True, null=True)
    estimated_delivery = models.DateField(null=True, blank=True)

    # Shiprocket Integration Telemetry
    shiprocket_order_id = models.CharField(max_length=64, blank=True, null=True)
    shiprocket_shipment_id = models.CharField(max_length=64, blank=True, null=True)
    shiprocket_awb_code = models.CharField(max_length=100, blank=True, null=True)
    shiprocket_courier_id = models.IntegerField(blank=True, null=True)
    shiprocket_label_url = models.URLField(max_length=500, blank=True, null=True)
    shiprocket_manifest_url = models.URLField(max_length=500, blank=True, null=True)
    shiprocket_status = models.CharField(max_length=80, blank=True, null=True)
    shiprocket_pickup_scheduled_date = models.CharField(max_length=64, blank=True, null=True)
    shiprocket_last_error = models.TextField(blank=True, null=True)

    # Financial breakdown
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    shipping_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, null=True, blank=True)

    # Packaging & dispatch notes
    gift_wrapping = models.BooleanField(default=True, verbose_name="ESD Anti-Static Foam & Shockproof Box")
    gift_message = models.TextField(blank=True, null=True, verbose_name="Bench Packing / Invoice Note")
    customer_notes = models.TextField(blank=True, null=True)
    internal_admin_notes = models.TextField(blank=True, null=True, help_text="Notes for warehouse QC & dispatch team")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.order_number:
            now = datetime.datetime.now()
            rand_code = uuid.uuid4().hex[:6].upper()
            self.order_number = f"FXP-{now.strftime('%Y%m')}-{rand_code}"
        if not self.estimated_delivery and self.status in ['PENDING', 'PROCESSING', 'SHIPPED']:
            self.estimated_delivery = datetime.date.today() + datetime.timedelta(days=2)
        super().save(*args, **kwargs)

    @property
    def status_step_index(self):
        steps = {
            'PENDING': 1,
            'PROCESSING': 2,
            'SHIPPED': 3,
            'DELIVERED': 4,
            'CANCELLED': 0,
        }
        return steps.get(self.status, 1)

    @property
    def formatted_shipping_address(self):
        parts = [self.shipping_street]
        if self.shipping_apartment:
            parts.append(self.shipping_apartment)
        parts.append(f"{self.shipping_city}, {self.shipping_state} {self.shipping_zip}")
        parts.append(self.shipping_country)
        return ", ".join(parts)

    @property
    def has_shiprocket_shipment(self):
        return bool(self.shiprocket_shipment_id or self.shiprocket_order_id)

    @property
    def subtotal_inr_display(self):
        from core.telemetry import USD_TO_INR, format_indian_number
        return format_indian_number(int(round(float(self.subtotal or 0) * USD_TO_INR)))

    @property
    def discount_amount_inr_display(self):
        from core.telemetry import USD_TO_INR, format_indian_number
        return format_indian_number(int(round(float(self.discount_amount or 0) * USD_TO_INR)))

    @property
    def shipping_cost_inr_display(self):
        from core.telemetry import USD_TO_INR, format_indian_number
        return format_indian_number(int(round(float(self.shipping_cost or 0) * USD_TO_INR)))

    @property
    def total_inr_display(self):
        from core.telemetry import USD_TO_INR, format_indian_number
        return format_indian_number(int(round(float(self.total_amount or 0) * USD_TO_INR)))

    def __str__(self):
        label = self.shop_name or self.full_name
        return f"{self.order_number} - {label} (₹{self.total_inr_display})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True)
    product_name = models.CharField(max_length=220)
    product_sku = models.CharField(max_length=60, blank=True)
    product_image = models.TextField(blank=True, default='')
    selected_size = models.CharField(max_length=60, default='Single Unit (1 pc)')
    selected_material = models.CharField(max_length=100, default='Original Service Pack')
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    @property
    def line_total(self):
        if self.unit_price is None:
            return Decimal('0.00')
        return self.unit_price * (self.quantity or 1)

    @property
    def line_total_inr_display(self):
        from core.telemetry import USD_TO_INR, format_indian_number
        return format_indian_number(int(round(float(self.line_total or 0) * USD_TO_INR)))

    def __str__(self):
        return f"{self.quantity}x {self.product_name} in {self.order.order_number}"


class OrderStatusUpdate(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='status_updates')
    status = models.CharField(max_length=20, choices=Order.STATUS_CHOICES)
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=120, default='Fixpare Central Parts Hub, Mumbai')
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"[{self.timestamp.strftime('%Y-%m-%d %H:%M')}] {self.order.order_number}: {self.title}"
