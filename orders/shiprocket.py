"""
Shiprocket REST API v2 Client & Full Automation Service for Luckjary.

Handles authentication token caching, automated order creation, AWB assignment,
label & manifest generation, pickup scheduling, live tracking sync, and
incoming webhook status mapping.
"""

import logging
import re
import requests
from django.conf import settings
from django.core.cache import cache

from .models import Order, OrderStatusUpdate

logger = logging.getLogger(__name__)

TOKEN_CACHE_KEY = "luckjary_shiprocket_bearer_token"
TOKEN_CACHE_TTL_SECONDS = 9 * 24 * 60 * 60  # Shiprocket tokens last 10 days


class ShiprocketError(Exception):
    """Raised when Shiprocket API configuration or request fails."""


def is_shiprocket_configured():
    """Return True when Shiprocket API credentials are configured in settings/env."""
    email = (getattr(settings, "SHIPROCKET_EMAIL", "") or "").strip()
    password = (getattr(settings, "SHIPROCKET_PASSWORD", "") or "").strip()
    return bool(email and password)


def _base_url():
    return (
        getattr(settings, "SHIPROCKET_BASE_URL", "https://apiv2.shiprocket.in/v1/external")
        .rstrip("/")
    )


def _normalize_phone(raw_phone):
    """Extract clean phone digits (last 10 digits for domestic India numbers if prefixed)."""
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[-10:]
    elif len(digits) > 10 and digits.startswith("0"):
        digits = digits.lstrip("0")
    return digits or "9999999999"


def _split_name(full_name):
    parts = [p for p in (full_name or "Valued Patron").strip().split() if p]
    if not parts:
        return "Valued", "Patron"
    if len(parts) == 1:
        return parts[0], "Patron"
    return parts[0], " ".join(parts[1:])


def get_auth_token(force_refresh=False):
    """Authenticate against Shiprocket API and cache the Bearer token."""
    if not is_shiprocket_configured():
        raise ShiprocketError(
            "Shiprocket credentials are not configured. Set SHIPROCKET_EMAIL and SHIPROCKET_PASSWORD."
        )

    if not force_refresh:
        cached = cache.get(TOKEN_CACHE_KEY)
        if cached:
            return cached

    url = f"{_base_url()}/auth/login"
    payload = {
        "email": settings.SHIPROCKET_EMAIL.strip(),
        "password": settings.SHIPROCKET_PASSWORD.strip(),
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        data = resp.json() if resp.content else {}
    except requests.RequestException as exc:
        raise ShiprocketError(f"Unable to reach Shiprocket auth endpoint: {exc}") from exc
    except ValueError as exc:
        raise ShiprocketError(f"Invalid JSON from Shiprocket auth endpoint: {exc}") from exc

    if resp.status_code != 200 or not data.get("token"):
        msg = data.get("message") or f"HTTP {resp.status_code}"
        raise ShiprocketError(f"Shiprocket authentication failed: {msg}")

    token = data["token"]
    cache.set(TOKEN_CACHE_KEY, token, TOKEN_CACHE_TTL_SECONDS)
    return token


def _shiprocket_request(method, path, payload=None, params=None):
    """Execute an authenticated Shiprocket API call with automatic 401 token refresh."""
    url = f"{_base_url()}/{path.lstrip('/')}"
    for attempt in range(2):
        token = get_auth_token(force_refresh=(attempt == 1))
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        try:
            resp = requests.request(
                method=method.upper(),
                url=url,
                json=payload,
                params=params,
                headers=headers,
                timeout=20,
            )
        except requests.RequestException as exc:
            raise ShiprocketError(f"Shiprocket network error ({path}): {exc}") from exc

        if resp.status_code == 401 and attempt == 0:
            cache.delete(TOKEN_CACHE_KEY)
            continue

        try:
            data = resp.json() if resp.content else {}
        except ValueError:
            data = {"raw": resp.text}

        if resp.status_code >= 400:
            err_msg = _extract_error_message(data, resp.status_code)
            raise ShiprocketError(err_msg)
        return data

    raise ShiprocketError("Shiprocket authentication failed after retry.")


def _extract_error_message(data, status_code):
    if isinstance(data, dict):
        if data.get("errors") and isinstance(data["errors"], dict):
            flat = []
            for field, msgs in data["errors"].items():
                if isinstance(msgs, list):
                    flat.append(f"{field}: {', '.join(str(m) for m in msgs)}")
                else:
                    flat.append(f"{field}: {msgs}")
            if flat:
                return "; ".join(flat)
        if data.get("message"):
            return str(data["message"])
    return f"Shiprocket API error (HTTP {status_code})"


def build_shiprocket_order_payload(order):
    """Map a Luckjary Order and its items into a Shiprocket /orders/create/adhoc payload."""
    inr_rate = float(getattr(settings, "SHIPROCKET_INR_RATE", 83.1527))
    first_name, last_name = _split_name(order.full_name)

    items_payload = []
    for idx, item in enumerate(order.items.all(), start=1):
        unit_price_inr = max(1.0, round(float(item.unit_price or 0) * inr_rate, 2))
        items_payload.append({
            "name": (item.product_name or f"Luckjary Piece {idx}")[:120],
            "sku": (item.product_sku or f"LCK-ITEM-{item.id or idx}")[:50],
            "units": int(item.quantity or 1),
            "selling_price": unit_price_inr,
            "discount": 0,
            "tax": 0,
            "hsn": 7113,
        })

    if not items_payload:
        fallback_total = max(1.0, round(float(order.total_amount or 1) * inr_rate, 2))
        items_payload.append({
            "name": "Luckjary Fine Jewelry Commission",
            "sku": order.order_number,
            "units": 1,
            "selling_price": fallback_total,
            "discount": 0,
            "tax": 0,
            "hsn": 7113,
        })

    pay_method_lower = (order.payment_method or "").lower()
    is_cod = ("cod" in pay_method_lower or "cash on delivery" in pay_method_lower) and order.payment_status != "PAID"
    sub_total_inr = max(1.0, round(float(order.total_amount or 0) * inr_rate, 2))

    pickup_loc = (
        (order.warehouse.shiprocket_pickup_location or order.warehouse.name)
        if getattr(order, "warehouse", None)
        else ""
    ) or getattr(settings, "SHIPROCKET_PICKUP_LOCATION", "Primary") or "Primary"

    payload = {
        "order_id": order.order_number,
        "order_date": (order.created_at.strftime("%Y-%m-%d %H:%M") if order.created_at else ""),
        "pickup_location": pickup_loc,
        "billing_customer_name": first_name,
        "billing_last_name": last_name,
        "billing_address": (order.shipping_street or "")[:190],
        "billing_address_2": (order.shipping_apartment or "")[:190],
        "billing_city": (order.shipping_city or "")[:60],
        "billing_pincode": re.sub(r"\s+", "", order.shipping_zip or ""),
        "billing_state": (order.shipping_state or "")[:60],
        "billing_country": (order.shipping_country or "India")[:60],
        "billing_email": order.email,
        "billing_phone": _normalize_phone(order.phone),
        "shipping_is_billing": True,
        "order_items": items_payload,
        "payment_method": "COD" if is_cod else "Prepaid",
        "shipping_charges": round(float(order.shipping_cost or 0) * inr_rate, 2),
        "giftwrap_charges": 0,
        "transaction_charges": 0,
        "total_discount": round(float(order.discount_amount or 0) * inr_rate, 2),
        "sub_total": sub_total_inr,
        "length": float(getattr(settings, "SHIPROCKET_DEFAULT_LENGTH", 15)),
        "breadth": float(getattr(settings, "SHIPROCKET_DEFAULT_BREADTH", 12)),
        "height": float(getattr(settings, "SHIPROCKET_DEFAULT_HEIGHT", 8)),
        "weight": float(getattr(settings, "SHIPROCKET_DEFAULT_WEIGHT", 0.35)),
    }

    channel_id = (getattr(settings, "SHIPROCKET_CHANNEL_ID", "") or "").strip()
    if channel_id and channel_id.isdigit():
        payload["channel_id"] = int(channel_id)

    return payload


def create_shiprocket_order(order):
    """Push a Luckjary Order to Shiprocket and persist order_id & shipment_id."""
    payload = build_shiprocket_order_payload(order)
    data = _shiprocket_request("POST", "/orders/create/adhoc", payload=payload)

    sr_order_id = data.get("order_id")
    sr_shipment_id = data.get("shipment_id")
    if not sr_order_id and not sr_shipment_id:
        raise ShiprocketError(_extract_error_message(data, 400))

    order.shiprocket_order_id = str(sr_order_id or "")
    order.shiprocket_shipment_id = str(sr_shipment_id or "")
    order.shiprocket_status = data.get("status") or "NEW"
    order.shiprocket_last_error = ""
    order.save(
        update_fields=[
            "shiprocket_order_id",
            "shiprocket_shipment_id",
            "shiprocket_status",
            "shiprocket_last_error",
            "updated_at",
        ]
    )
    return data


def assign_shiprocket_awb(order, courier_id=None):
    """Assign a courier & generate AWB code for the order's Shiprocket shipment."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError("Shiprocket shipment_id is missing; create the Shiprocket order first.")

    payload = {"shipment_id": int(order.shiprocket_shipment_id)}
    if courier_id:
        payload["courier_id"] = int(courier_id)

    data = _shiprocket_request("POST", "/courier/assign/awb", payload=payload)
    assign_data = (data.get("response") or {}).get("data") or {}
    awb_code = assign_data.get("awb_code")
    if not awb_code:
        raise ShiprocketError(_extract_error_message(data, 400))

    courier_name = assign_data.get("courier_name") or "Shiprocket Courier"
    assigned_courier_id = assign_data.get("courier_company_id")

    order.shiprocket_awb_code = awb_code
    order.tracking_number = awb_code
    order.carrier = courier_name
    if assigned_courier_id:
        order.shiprocket_courier_id = int(assigned_courier_id)
    order.tracking_url = f"https://shiprocket.co/tracking/{awb_code}"
    order.shiprocket_status = "AWB Assigned"
    order.shiprocket_last_error = ""
    if order.status == "PENDING":
        order.status = "PROCESSING"

    order.save(
        update_fields=[
            "shiprocket_awb_code",
            "tracking_number",
            "carrier",
            "shiprocket_courier_id",
            "tracking_url",
            "shiprocket_status",
            "shiprocket_last_error",
            "status",
            "updated_at",
        ]
    )
    return assign_data


def generate_shiprocket_label(order):
    """Generate and save a printable shipping label PDF URL."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError("Shiprocket shipment_id is missing.")

    data = _shiprocket_request(
        "POST",
        "/courier/generate/label",
        payload={"shipment_id": [int(order.shiprocket_shipment_id)]},
    )
    label_url = data.get("label_url") or ""
    if label_url:
        order.shiprocket_label_url = label_url
        order.save(update_fields=["shiprocket_label_url", "updated_at"])
    return label_url


def request_shiprocket_pickup(order):
    """Schedule courier pickup for the order's Shiprocket shipment."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError("Shiprocket shipment_id is missing.")

    data = _shiprocket_request(
        "POST",
        "/courier/generate/pickup",
        payload={"shipment_id": [int(order.shiprocket_shipment_id)]},
    )
    pickup_resp = data.get("response") or {}
    pickup_date = pickup_resp.get("pickup_scheduled_date") or ""
    if pickup_date:
        order.shiprocket_pickup_scheduled_date = str(pickup_date)
    order.shiprocket_status = "Pickup Scheduled"
    order.save(
        update_fields=[
            "shiprocket_pickup_scheduled_date",
            "shiprocket_status",
            "updated_at",
        ]
    )
    return data


def generate_shiprocket_manifest(order):
    """Generate and save the Shiprocket pickup manifest URL."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError("Shiprocket shipment_id is missing.")

    data = _shiprocket_request(
        "POST",
        "/manifests/generate",
        payload={"shipment_id": [int(order.shiprocket_shipment_id)]},
    )
    manifest_url = data.get("manifest_url") or ""
    if manifest_url:
        order.shiprocket_manifest_url = manifest_url
        order.save(update_fields=["shiprocket_manifest_url", "updated_at"])
    return manifest_url


def sync_order_to_shiprocket(
    order,
    auto_assign_awb=None,
    auto_pickup=None,
    generate_label=True,
    courier_id=None,
):
    """
    End-to-end automated Shiprocket fulfillment pipeline for a Luckjary Order:
    1. Create Shiprocket order & shipment (if not created)
    2. Assign courier & generate AWB (if enabled)
    3. Generate label PDF URL (best-effort)
    4. Schedule courier pickup (if enabled, best-effort)
    5. Append OrderStatusUpdate timeline milestone
    """
    if auto_assign_awb is None:
        auto_assign_awb = getattr(settings, "SHIPROCKET_AUTO_ASSIGN_AWB", True)
    if auto_pickup is None:
        auto_pickup = getattr(settings, "SHIPROCKET_AUTO_REQUEST_PICKUP", True)

    result = {
        "order_created": False,
        "awb_assigned": False,
        "label_generated": False,
        "pickup_scheduled": False,
        "warnings": [],
    }

    try:
        if not order.shiprocket_shipment_id:
            create_shiprocket_order(order)
            result["order_created"] = True

        if auto_assign_awb and not order.shiprocket_awb_code:
            try:
                assign_shiprocket_awb(order, courier_id=courier_id)
                result["awb_assigned"] = True
            except ShiprocketError as exc:
                # Keep order created in Shiprocket even if AWB needs manual courier/wallet top-up
                result["warnings"].append(f"AWB assignment deferred: {exc}")
                order.shiprocket_last_error = str(exc)
                order.save(update_fields=["shiprocket_last_error", "updated_at"])

        if order.shiprocket_awb_code and generate_label and not order.shiprocket_label_url:
            try:
                if generate_shiprocket_label(order):
                    result["label_generated"] = True
            except ShiprocketError as exc:
                result["warnings"].append(f"Label generation deferred: {exc}")

        if order.shiprocket_awb_code and auto_pickup and not order.shiprocket_pickup_scheduled_date:
            try:
                request_shiprocket_pickup(order)
                result["pickup_scheduled"] = True
            except ShiprocketError as exc:
                result["warnings"].append(f"Pickup scheduling deferred: {exc}")

        hub_location = (
            order.warehouse.name
            if getattr(order, "warehouse", None)
            else getattr(settings, "SHIPROCKET_PICKUP_LOCATION", "Fixpare Central Hub")
        )
        if result["awb_assigned"]:
            OrderStatusUpdate.objects.create(
                order=order,
                status=order.status,
                title=f"Shiprocket Courier Assigned ({order.carrier})",
                description=(
                    f"AWB {order.shiprocket_awb_code} generated automatically via Shiprocket"
                    + (
                        f". Pickup scheduled for {order.shiprocket_pickup_scheduled_date}."
                        if order.shiprocket_pickup_scheduled_date
                        else "."
                    )
                ),
                location=hub_location,
            )
        elif result["order_created"]:
            OrderStatusUpdate.objects.create(
                order=order,
                status=order.status,
                title="Synced to Shiprocket Logistics",
                description=f"Shiprocket Order #{order.shiprocket_order_id} created and queued for dispatch.",
                location=hub_location,
            )

        return result
    except ShiprocketError as exc:
        order.shiprocket_last_error = str(exc)
        order.save(update_fields=["shiprocket_last_error", "updated_at"])
        raise


def cancel_shiprocket_order(order):
    """Cancel an existing Shiprocket order and update local status."""
    if not order.shiprocket_order_id:
        raise ShiprocketError("Order has not been pushed to Shiprocket yet.")

    data = _shiprocket_request(
        "POST",
        "/orders/cancel",
        payload={"ids": [int(order.shiprocket_order_id)]},
    )
    order.shiprocket_status = "CANCELED"
    order.status = "CANCELLED"
    order.save(update_fields=["shiprocket_status", "status", "updated_at"])
    OrderStatusUpdate.objects.create(
        order=order,
        status="CANCELLED",
        title="Shipment Cancelled in Shiprocket",
        description=f"Shiprocket Order #{order.shiprocket_order_id} was cancelled.",
        location="Shiprocket Logistics",
    )
    return data


def map_shiprocket_status(sr_status):
    """Map a Shiprocket status label to Luckjary Order.status."""
    s = (sr_status or "").strip().lower()
    if not s:
        return None

    if "delivered" in s and "undelivered" not in s and "rto" not in s:
        return "DELIVERED"
    if any(
        kw in s
        for kw in (
            "cancel",
            "rto delivered",
            "lost",
            "damaged",
            "destroyed",
        )
    ):
        return "CANCELLED"
    if any(
        kw in s
        for kw in (
            "shipped",
            "picked up",
            "in transit",
            "out for delivery",
            "reached",
            "dispatched",
            "rto initiated",
            "rto in transit",
        )
    ):
        return "SHIPPED"
    if any(
        kw in s
        for kw in (
            "awb",
            "pickup",
            "manifest",
            "ready to ship",
            "new",
            "processing",
            "invoiced",
        )
    ):
        return "PROCESSING"
    return None


def _append_tracking_milestone(order, mapped_status, title, description, location):
    """Create an OrderStatusUpdate only if it differs from the latest milestone."""
    latest = order.status_updates.first()
    if latest and latest.title == title and latest.location == location and latest.status == mapped_status:
        return False

    OrderStatusUpdate.objects.create(
        order=order,
        status=mapped_status,
        title=title[:150],
        description=description,
        location=(location or "Shiprocket Courier Network")[:120],
    )
    return True


def fetch_shiprocket_tracking(order):
    """Pull live tracking telemetry from Shiprocket by AWB or shipment_id."""
    if order.shiprocket_awb_code or order.tracking_number:
        awb = order.shiprocket_awb_code or order.tracking_number
        data = _shiprocket_request("GET", f"/courier/track/awb/{awb}")
    elif order.shiprocket_shipment_id:
        data = _shiprocket_request("GET", f"/courier/track/shipment/{order.shiprocket_shipment_id}")
    else:
        raise ShiprocketError("No AWB or Shiprocket shipment ID found on this order.")

    tracking_data = data.get("tracking_data") or {}
    if not tracking_data and str(order.shiprocket_shipment_id or "") in data:
        tracking_data = (data.get(str(order.shiprocket_shipment_id)) or {}).get("tracking_data") or {}

    shipment_tracks = tracking_data.get("shipment_track") or []
    track_info = shipment_tracks[0] if shipment_tracks else {}
    current_status = track_info.get("current_status") or order.shiprocket_status or ""
    track_url = tracking_data.get("track_url") or order.tracking_url
    courier_name = track_info.get("courier_name") or order.carrier

    mapped_status = map_shiprocket_status(current_status) or order.status
    order.shiprocket_status = current_status or order.shiprocket_status
    order.status = mapped_status
    if track_url:
        order.tracking_url = track_url
    if courier_name:
        order.carrier = courier_name
    order.shiprocket_last_error = ""
    order.save(
        update_fields=[
            "shiprocket_status",
            "status",
            "tracking_url",
            "carrier",
            "shiprocket_last_error",
            "updated_at",
        ]
    )

    activities = tracking_data.get("shipment_track_activities") or []
    if activities:
        latest_act = activities[0]
        act_title = latest_act.get("sr-status-label") or current_status or "Tracking Update"
        act_desc = latest_act.get("activity") or f"Shipment status: {current_status}"
        act_loc = latest_act.get("location") or "Shiprocket Courier Network"
        _append_tracking_milestone(order, mapped_status, act_title, act_desc, act_loc)
    elif current_status:
        _append_tracking_milestone(
            order,
            mapped_status,
            f"Shiprocket: {current_status}",
            f"Live tracking synced from {courier_name}.",
            track_info.get("destination") or "Courier Transit Hub",
        )

    return tracking_data


def process_shiprocket_webhook(payload):
    """
    Process an incoming Shiprocket webhook JSON payload, locate the matching Order,
    update fulfillment state, and record a live tracking milestone.
    """
    awb = str(payload.get("awb") or payload.get("awb_code") or "").strip()
    sr_order_id = str(payload.get("sr_order_id") or "").strip()
    order_number = str(payload.get("order_id") or "").strip()
    shipment_id = str(payload.get("shipment_id") or "").strip()
    current_status = str(
        payload.get("current_status")
        or payload.get("shipment_status")
        or ""
    ).strip()

    order = None
    if awb:
        order = Order.objects.filter(shiprocket_awb_code=awb).first() or Order.objects.filter(tracking_number=awb).first()
    if not order and shipment_id:
        order = Order.objects.filter(shiprocket_shipment_id=shipment_id).first()
    if not order and sr_order_id:
        order = Order.objects.filter(shiprocket_order_id=sr_order_id).first()
    if not order and order_number:
        order = Order.objects.filter(order_number=order_number).first()

    if not order:
        return None

    mapped = map_shiprocket_status(current_status)
    if mapped:
        order.status = mapped
    if current_status:
        order.shiprocket_status = current_status
    if awb and not order.tracking_number:
        order.tracking_number = awb
        order.shiprocket_awb_code = awb
        if not order.tracking_url:
            order.tracking_url = f"https://shiprocket.co/tracking/{awb}"
    courier_name = str(payload.get("courier_name") or "").strip()
    if courier_name:
        order.carrier = courier_name

    order.save(
        update_fields=[
            "status",
            "shiprocket_status",
            "tracking_number",
            "shiprocket_awb_code",
            "tracking_url",
            "carrier",
            "updated_at",
        ]
    )

    scans = payload.get("scans") or []
    latest_scan = scans[0] if isinstance(scans, list) and scans else {}
    scan_activity = (
        latest_scan.get("activity")
        or payload.get("current_timestamp")
        or f"Shipment updated to {current_status or order.get_status_display()}."
    )
    scan_location = latest_scan.get("location") or "Shiprocket Courier Network"
    milestone_title = current_status or f"Courier Update ({order.get_status_display()})"

    _append_tracking_milestone(
        order,
        order.status,
        milestone_title,
        str(scan_activity),
        str(scan_location),
    )
    return order
