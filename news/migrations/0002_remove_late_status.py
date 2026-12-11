from django.db import migrations


def simplify_summaries(apps, schema_editor):
    """Yakunlangan darslar hisobotida on_time/late/very_late o'rniga bitta "came" (kelgan) qoladi."""
    Dars = apps.get_model("news", "Dars")
    for lesson in Dars.objects.all():
        s = lesson.summary or {}
        if any(k in s for k in ("on_time", "late", "very_late")):
            s["came"] = s.get("on_time", 0) + s.get("late", 0) + s.get("very_late", 0)
            for k in ("on_time", "late", "very_late"):
                s.pop(k, None)
            lesson.summary = s
            lesson.save(update_fields=["summary"])


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(simplify_summaries, migrations.RunPython.noop),
        migrations.RemoveField(model_name="attendance", name="late_minutes"),
        migrations.RemoveField(model_name="attendance", name="status"),
    ]
