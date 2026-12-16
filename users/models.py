from django.conf import settings
from django.db import models


class Teacher(models.Model):
    """Ustoz profili. Login/parol Django User'da, qolgan ma'lumot shu yerda."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="teacher_profile",
        verbose_name="Foydalanuvchi (login)",
    )
    full_name = models.CharField("F.I.SH.", max_length=200)
    phone = models.CharField("Telefon", max_length=20, blank=True)
    photo = models.ImageField("Rasm", upload_to="teachers/", null=True, blank=True)
    face = models.JSONField("Yuz ma'lumoti", null=True, blank=True)
    face_samples = models.JSONField("Yuz namunalari", default=list, blank=True, editable=False)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name = "Ustoz"
        verbose_name_plural = "Ustozlar"
        # Jadval nomi o'zgarmaydi: news app'idan ko'chirilganda mavjud ma'lumot saqlanib qoladi
        db_table = "news_teacher"

    def __str__(self):
        return self.full_name

    @property
    def has_face(self):
        return bool(self.face)
