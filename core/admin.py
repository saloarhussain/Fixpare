from django.contrib import admin
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from .models import ContactInquiry, NewsletterSubscriber, StorefrontThemeSettings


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
