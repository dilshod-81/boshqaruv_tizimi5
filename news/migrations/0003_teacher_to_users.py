import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Teacher modeli users app'iga ko'chdi: FK'lar users.Teacher'ga qaratiladi.
    Jadval va ustunlar o'zgarmaydi, faqat Django holati yangilanadi."""

    dependencies = [
        ("news", "0002_remove_late_status"),
        ("users", "0001_initial"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.AlterField(
                    model_name="student",
                    name="created_by",
                    field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_students", to="users.teacher", verbose_name="Qo'shgan ustoz"),
                ),
                migrations.AlterField(
                    model_name="guruh",
                    name="teacher",
                    field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="groups", to="users.teacher", verbose_name="Ustoz"),
                ),
                migrations.AlterField(
                    model_name="darsjadvali",
                    name="teacher",
                    field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="schedule", to="users.teacher", verbose_name="Ustoz"),
                ),
                migrations.AlterField(
                    model_name="dars",
                    name="teacher",
                    field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="lessons", to="users.teacher", verbose_name="Dars o'tgan ustoz"),
                ),
                migrations.DeleteModel(name="Teacher"),
            ],
        ),
    ]
