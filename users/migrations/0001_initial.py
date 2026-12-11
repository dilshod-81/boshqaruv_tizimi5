import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Teacher modeli news app'idan ko'chirildi. Jadval (news_teacher) o'zgarmaydi,
    shuning uchun bu yerda faqat Django holati (state) yangilanadi, ma'lumotga tegilmaydi."""

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="Teacher",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("full_name", models.CharField(max_length=200, verbose_name="F.I.SH.")),
                        ("phone", models.CharField(blank=True, max_length=20, verbose_name="Telefon")),
                        ("photo", models.ImageField(blank=True, null=True, upload_to="teachers/", verbose_name="Rasm")),
                        ("face", models.JSONField(blank=True, null=True, verbose_name="Yuz ma'lumoti")),
                        ("is_active", models.BooleanField(default=True, verbose_name="Faol")),
                        ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="teacher_profile", to=settings.AUTH_USER_MODEL, verbose_name="Foydalanuvchi (login)")),
                    ],
                    options={
                        "verbose_name": "Ustoz",
                        "verbose_name_plural": "Ustozlar",
                        "ordering": ["full_name"],
                        "db_table": "news_teacher",
                    },
                ),
            ],
        ),
    ]
