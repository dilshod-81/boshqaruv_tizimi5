from django.core.management.base import BaseCommand

from news.attendance_service import finalize_due_lessons


class Command(BaseCommand):
    help = "Vaqti o'tgan darslarni yakunlaydi (davomat qotiriladi). Cron'da har 5 daqiqada ishga tushiring."

    def handle(self, *args, **options):
        n = finalize_due_lessons()
        self.stdout.write(self.style.SUCCESS(f"{n} ta dars yakunlandi"))