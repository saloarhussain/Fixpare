from django.contrib import admin
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from .models import ContactInquiry, NewsletterSubscriber, StorefrontThemeSettings, Warehouse


@admin.register(ContactInquiry)
class ContactInquiryAdmin(admin.ModelAdmin):
    change_list_template = 'admin/core/contactinquiry/change_list.html'
    change_form_template = 'admin/core/contactinquiry/change_form.html'
    list_display = ('name', 'email', 'subject', 'is_resolved', 'created_at')
    list_filter = ('is_resolved', 'created_at')
    search_fields = ('name', 'email', 'subject', 'message')
    list_editable = ('is_resolved',)
    readonly_fields = ('created_at',)
    actions = ['mark_resolved', 'mark_unresolved']

    @admin.action(description="Mark selected inquiries as resolved")
    def mark_resolved(self, request, queryset):
        count = queryset.update(is_resolved=True)
        self.message_user(request, f"Marked {count} client inquiry/inquiries as resolved.")

    @admin.action(description="Reopen selected inquiries")
    def mark_unresolved(self, request, queryset):
        count = queryset.update(is_resolved=False)
        self.message_user(request, f"Reopened {count} client inquiry/inquiries.")

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'toggle-resolved/<int:inquiry_id>/',
                self.admin_site.admin_view(self.toggle_resolved_view),
                name='core_contactinquiry_toggle_resolved',
            ),
        ]
        return custom_urls + urls

    def toggle_resolved_view(self, request, inquiry_id):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'Method not allowed.'}, status=405)
        inquiry = get_object_or_404(ContactInquiry, pk=inquiry_id)
        if not self.has_change_permission(request, inquiry):
            return JsonResponse({'status': 'error', 'message': 'Permission denied.'}, status=403)
        inquiry.is_resolved = not inquiry.is_resolved
        inquiry.save(update_fields=['is_resolved'])
        return JsonResponse({
            'status': 'ok',
            'inquiry_id': inquiry.pk,
            'is_resolved': inquiry.is_resolved,
            'open_count': ContactInquiry.objects.filter(is_resolved=False).count(),
            'resolved_count': ContactInquiry.objects.filter(is_resolved=True).count(),
        })

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        qs = ContactInquiry.objects.all()
        extra_context['active_nav'] = 'inquiries'
        extra_context['total_inquiries_count'] = qs.count()
        extra_context['open_inquiries_count'] = qs.filter(is_resolved=False).count()
        extra_context['resolved_inquiries_count'] = qs.filter(is_resolved=True).count()
        extra_context['bespoke_inquiries_count'] = qs.filter(
            Q(subject__icontains='bespoke')
            | Q(subject__icontains='custom')
            | Q(subject__icontains='personalised')
            | Q(subject__icontains='personalized')
            | Q(subject__icontains='vault')
            | Q(subject__icontains='bridal')
        ).count()
        return super().changelist_view(request, extra_context=extra_context)

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        extra_context = extra_context or {}
        extra_context['active_nav'] = 'inquiries'
        return super().changeform_view(request, object_id, form_url, extra_context=extra_context)

@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ('email', 'created_at')
    search_fields = ('email',)

@admin.register(StorefrontThemeSettings)
class StorefrontThemeSettingsAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'hero_video_enabled', 'hero_video_mode', 'hero_scroll_height_vh', 'updated_at')


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    change_list_template = 'admin/core/warehouse/change_list.html'
    change_form_template = 'admin/core/warehouse/change_form.html'
    list_display = ('name', 'code', 'city', 'pincode', 'supports_60_min_dispatch', 'is_primary', 'is_active', 'display_order')
    list_filter = ('is_active', 'supports_60_min_dispatch', 'is_primary', 'city')
    search_fields = ('name', 'code', 'city', 'state', 'pincode', 'serviceable_pincodes', 'manager_name')
    actions = ['activate_warehouses', 'deactivate_warehouses', 'enable_60_min_dispatch']

    @admin.action(description="Activate selected warehouses")
    def activate_warehouses(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, f"Activated {count} warehouse(s).")

    @admin.action(description="Deactivate selected warehouses")
    def deactivate_warehouses(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(request, f"Deactivated {count} warehouse(s).")

    @admin.action(description="Enable 60-min rapid local dispatch")
    def enable_60_min_dispatch(self, request, queryset):
        count = queryset.update(supports_60_min_dispatch=True)
        self.message_user(request, f"Enabled 60-minute rapid local dispatch on {count} warehouse(s).")

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'toggle-active/<int:warehouse_id>/',
                self.admin_site.admin_view(self.toggle_active_view),
                name='core_warehouse_toggle_active',
            ),
            path(
                'set-primary/<int:warehouse_id>/',
                self.admin_site.admin_view(self.set_primary_view),
                name='core_warehouse_set_primary',
            ),
            path(
                'quick-create/',
                self.admin_site.admin_view(self.quick_create_view),
                name='core_warehouse_quick_create',
            ),
        ]
        return custom_urls + urls

    def toggle_active_view(self, request, warehouse_id):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'Method not allowed.'}, status=405)
        wh = get_object_or_404(Warehouse, pk=warehouse_id)
        if not self.has_change_permission(request, wh):
            return JsonResponse({'status': 'error', 'message': 'Permission denied.'}, status=403)
        wh.is_active = not wh.is_active
        wh.save(update_fields=['is_active', 'updated_at'])
        return JsonResponse({
            'status': 'ok',
            'warehouse_id': wh.pk,
            'is_active': wh.is_active,
            'active_count': Warehouse.objects.filter(is_active=True).count(),
            'total_count': Warehouse.objects.count(),
        })

    def set_primary_view(self, request, warehouse_id):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'Method not allowed.'}, status=405)
        wh = get_object_or_404(Warehouse, pk=warehouse_id)
        if not self.has_change_permission(request, wh):
            return JsonResponse({'status': 'error', 'message': 'Permission denied.'}, status=403)
        wh.is_primary = True
        wh.is_active = True
        wh.save()
        return JsonResponse({'status': 'ok', 'warehouse_id': wh.pk, 'is_primary': True})

    def quick_create_view(self, request):
        if request.method != 'POST':
            return JsonResponse({'status': 'error', 'message': 'Method not allowed.'}, status=405)
        if not self.has_add_permission(request):
            return JsonResponse({'status': 'error', 'message': 'Permission denied.'}, status=403)
        import json
        try:
            payload = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
        except Exception:
            return JsonResponse({'status': 'error', 'message': 'Invalid request payload.'}, status=400)

        name = (payload.get('name') or '').strip()
        city = (payload.get('city') or '').strip()
        pincode = (payload.get('pincode') or '').strip()
        if not name or not city or not pincode:
            return JsonResponse(
                {'status': 'error', 'message': 'Warehouse Name, City, and Pincode are required.'},
                status=400,
            )

        code = (payload.get('code') or '').strip().upper()
        if code and Warehouse.objects.filter(code=code).exists():
            return JsonResponse(
                {'status': 'error', 'message': f"Warehouse code '{code}' already exists."},
                status=400,
            )

        def _as_bool(val, default=False):
            if val is None:
                return default
            if isinstance(val, bool):
                return val
            return str(val).strip().lower() in ('1', 'true', 'yes', 'on')

        wh = Warehouse.objects.create(
            name=name,
            code=code,
            city=city,
            state=(payload.get('state') or '').strip(),
            pincode=pincode,
            address=(payload.get('address') or '').strip(),
            phone=(payload.get('phone') or '').strip(),
            email=(payload.get('email') or '').strip(),
            manager_name=(payload.get('manager_name') or '').strip(),
            shiprocket_pickup_location=(payload.get('shiprocket_pickup_location') or name).strip(),
            supports_60_min_dispatch=_as_bool(payload.get('supports_60_min_dispatch'), True),
            serviceable_pincodes=(payload.get('serviceable_pincodes') or pincode).strip(),
            cutoff_time=(payload.get('cutoff_time') or '5:00 PM IST').strip(),
            is_primary=_as_bool(payload.get('is_primary'), False),
            is_active=_as_bool(payload.get('is_active'), True),
        )
        return JsonResponse({
            'status': 'ok',
            'warehouse': {
                'id': wh.pk,
                'name': wh.name,
                'code': wh.code,
                'city': wh.city,
                'state': wh.state,
                'pincode': wh.pincode,
                'is_primary': wh.is_primary,
                'is_active': wh.is_active,
                'supports_60_min_dispatch': wh.supports_60_min_dispatch,
            },
            'total_count': Warehouse.objects.count(),
            'active_count': Warehouse.objects.filter(is_active=True).count(),
        })

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        qs = Warehouse.objects.all()
        extra_context['active_nav'] = 'warehouses'
        extra_context['total_warehouses_count'] = qs.count()
        extra_context['active_warehouses_count'] = qs.filter(is_active=True).count()
        extra_context['rapid_dispatch_count'] = qs.filter(is_active=True, supports_60_min_dispatch=True).count()
        extra_context['primary_warehouse'] = qs.filter(is_primary=True).first()
        return super().changelist_view(request, extra_context=extra_context)

    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        extra_context = extra_context or {}
        extra_context['active_nav'] = 'warehouses'
        return super().changeform_view(request, object_id, form_url, extra_context=extra_context)
