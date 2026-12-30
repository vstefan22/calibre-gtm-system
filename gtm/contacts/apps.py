from django.apps import AppConfig


class ContactsConfig(AppConfig):
    name = "gtm.contacts"

    def ready(self):
        from . import intake  # noqa: F401
