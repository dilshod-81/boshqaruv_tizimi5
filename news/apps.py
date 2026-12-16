from django.apps import AppConfig


class NewsConfig(AppConfig):
    name = "news"

    def ready(self):
        from .face_index import connect_invalidation_signals

        connect_invalidation_signals()
