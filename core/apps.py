from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'core'

    def ready(self):
        from django.db.models.signals import post_delete, post_save
        from core.cache_utils import invalidate_storefront_cache
        from core.models import StorefrontThemeSettings, Warehouse

        for model in (StorefrontThemeSettings, Warehouse):
            post_save.connect(invalidate_storefront_cache, sender=model, dispatch_uid=f'fxp_inv_save_{model.__name__}')
            post_delete.connect(invalidate_storefront_cache, sender=model, dispatch_uid=f'fxp_inv_del_{model.__name__}')
