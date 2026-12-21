import secrets
from datetime import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone



def generate_pin():
    """6 xonali tasodifiy, takrorlanmas PIN."""
    while True:
        pin = f"{secrets.randbelow(10**6):06d}"
        if not Student.objects.filter(pin=pin).exists():
            return pin


class Guruh(models.Model):
    name = models.CharField("Guruh nomi", max_length=100)
    teacher = models.ForeignKey(
        "users.Teacher",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="groups",
        verbose_name="Ustoz",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Guruh"
        verbose_name_plural = "Guruhlar"
        constraints = [
            models.UniqueConstraint(
                fields=["teacher", "name"], name="unique_teacher_group_name"
            )
        ]

    def __str__(self):
        return self.name


class Semestr(models.Model):
    """O'quv semestri. Dars jadvali shu semestr sanalari oralig'ida har hafta takrorlanadi."""
    name = models.CharField("Semestr nomi", max_length=100, help_text="Masalan: 2026-2027, 1-semestr")
    start_date = models.DateField("Boshlanish sanasi")
    end_date = models.DateField("Tugash sanasi")
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        ordering = ["-start_date"]
        verbose_name = "Semestr"
        verbose_name_plural = "Semestrlar"

    def __str__(self):
        return self.name

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError("Tugash sanasi boshlanish sanasidan oldin bo'lishi mumkin emas.")


class DarsJadvaliQuerySet(models.QuerySet):
    def active_on(self, day):
        """Shu sanada (faol semestr va muddat oralig'ida) amal qiladigan jadval qatorlari."""
        return self.filter(
            semester__is_active=True,
            semester__start_date__lte=day,
            semester__end_date__gte=day,
        ).filter(
            Q(valid_from__isnull=True) | Q(valid_from__lte=day),
            Q(valid_until__isnull=True) | Q(valid_until__gte=day),
        )

    def for_day(self, day):
        """Shu kun (hafta kuni + faol semestr + muddat) darslari."""
        return self.active_on(day).filter(weekday=day.weekday())


class DarsJadvali(models.Model):
    """Haftalik jadval: qaysi guruh, qaysi kuni, qaysi vaqtda dars oladi (bir semestr uchun)."""
    WEEKDAYS = [
        (0, "Dushanba"), (1, "Seshanba"), (2, "Chorshanba"), (3, "Payshanba"),
        (4, "Juma"), (5, "Shanba"), (6, "Yakshanba"),
    ]
    TURLAR = [
        ("maruza", "Maruza"),
        ("amaliy", "Amaliy"),
        ("lab", "Laboratoriya"),
    ]

    semester = models.ForeignKey(
        Semestr, on_delete=models.CASCADE, related_name="schedule", verbose_name="Semestr"
    )
    group = models.ForeignKey(
        Guruh, on_delete=models.CASCADE, related_name="schedule", verbose_name="Guruh"
    )
    teacher = models.ForeignKey(
        "users.Teacher", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="schedule", verbose_name="Ustoz",
    )
    weekday = models.PositiveSmallIntegerField("Hafta kuni", choices=WEEKDAYS)
    start_time = models.TimeField("Boshlanish vaqti")
    end_time = models.TimeField("Tugash vaqti")
    valid_from = models.DateField(
        "Boshlanish sanasi", null=True, blank=True,
        help_text="Bo'sh qoldirilsa, semestr boshidan amal qiladi.",
    )
    valid_until = models.DateField(
        "Tugash sanasi", null=True, blank=True,
        help_text="Bo'sh qoldirilsa, semestr oxirigacha amal qiladi.",
    )
    subject = models.CharField("Fan", max_length=150, blank=True)
    room = models.CharField("Xona", max_length=50, blank=True)
    tur = models.CharField("Dars turi", max_length=10, choices=TURLAR, default="amaliy")

    objects = DarsJadvaliQuerySet.as_manager()

    class Meta:
        verbose_name = "Dars jadvali"
        verbose_name_plural = "Dars jadvallari"
        ordering = ["semester", "weekday", "start_time"]

    def __str__(self):
        return f"{self.group} | {self.get_weekday_display()} {self.start_time:%H:%M}"

    @property
    def period_label(self):
        if self.valid_from and self.valid_until:
            if self.valid_from == self.valid_until:
                return f"{self.valid_from:%d.%m.%Y}"
            return f"{self.valid_from:%d.%m.%Y}–{self.valid_until:%d.%m.%Y}"
        if self.valid_from:
            return f"{self.valid_from:%d.%m.%Y} dan"
        if self.valid_until:
            return f"{self.valid_until:%d.%m.%Y} gacha"
        return "Semestr bo'yi"

    def _overlapping(self):
        """Shu semestr, hafta kuni va amal qilish muddatida vaqti kesishadigan boshqa darslar."""
        qs = DarsJadvali.objects.filter(
            semester_id=self.semester_id,
            weekday=self.weekday,
            start_time__lt=self.end_time,
            end_time__gt=self.start_time,
        ).exclude(pk=self.pk)
        if self.valid_from:
            qs = qs.filter(Q(valid_until__isnull=True) | Q(valid_until__gte=self.valid_from))
        if self.valid_until:
            qs = qs.filter(Q(valid_from__isnull=True) | Q(valid_from__lte=self.valid_until))
        return qs

    def clean(self):
        super().clean()
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValidationError("Tugash sanasi boshlanish sanasidan oldin bo'lishi mumkin emas.")
        if not (self.start_time and self.end_time):
            return
        if self.end_time <= self.start_time:
            raise ValidationError("Tugash vaqti boshlanish vaqtidan keyin bo'lishi kerak.")
        if not (self.semester_id and self.group_id and self.weekday is not None):
            return

        overlapping = self._overlapping()

        # Bitta guruh bir vaqtda ikki joyda bo'lolmaydi
        if overlapping.filter(group_id=self.group_id).exists():
            raise ValidationError("Bu guruhda shu vaqtda boshqa dars bor.")

        def without_shared_lecture(qs):
            """Umumiy maruza: bir xil fan, xona va aniq bir xil vaqt - to'qnashuv emas."""
            if self.tur == "maruza":
                qs = qs.exclude(
                    tur="maruza",
                    subject__iexact=self.subject.strip(),
                    room__iexact=self.room.strip(),
                    start_time=self.start_time,
                    end_time=self.end_time,
                )
            return qs

        teacher_id = self.teacher_id or self.group.teacher_id
        if teacher_id:
            same_teacher = overlapping.filter(
                Q(teacher_id=teacher_id) | Q(teacher__isnull=True, group__teacher_id=teacher_id)
            )
            if without_shared_lecture(same_teacher).exists():
                raise ValidationError("Bu ustozda shu vaqtda boshqa dars bor.")

        if self.room and without_shared_lecture(overlapping.filter(room__iexact=self.room.strip())).exists():
            raise ValidationError("Bu xona shu vaqtda band.")


class Student(models.Model):
    full_name = models.CharField("F.I.SH.", max_length=200)
    group = models.ForeignKey(
        Guruh,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="students",
        verbose_name="Guruh",
    )
    pin = models.CharField("PIN (zaxira)", max_length=10, unique=True, default=generate_pin)
    photo = models.ImageField("Rasm", upload_to="students/", null=True, blank=True)
    face = models.JSONField("Yuz ma'lumoti", null=True, blank=True)
    face_samples = models.JSONField("Yuz namunalari", default=list, blank=True, editable=False)
    face_updated_at = models.DateTimeField("Yuz oxirgi yangilangan", null=True, blank=True, editable=False)
    face_adapt_count = models.PositiveIntegerField("Avtomatik yangilanishlar", default=0, editable=False)
    created_by = models.ForeignKey(
        "users.Teacher",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="created_students",
        verbose_name="Qo'shgan ustoz",
    )
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        ordering = ["full_name"]
        verbose_name = "O'quvchi"
        verbose_name_plural = "O'quvchilar"

    def __str__(self):
        return self.full_name

    @property
    def has_face(self):
        return bool(self.photo and self.face)


class Attendance(models.Model):
    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name="attendances",
        verbose_name="O'quvchi",
    )
    lesson = models.ForeignKey(
        "Dars",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="attendances",
        verbose_name="Dars",
        help_text="Davomat shu guruh darsiga yoziladi",
    )
    date = models.DateField("Sana", default=timezone.localdate)
    checked_at = models.DateTimeField("Kelgan vaqt", auto_now_add=True)

    class Meta:
        ordering = ["-checked_at"]
        verbose_name = "Davomat"
        verbose_name_plural = "Davomatlar"
        constraints = [
            # darsga bog'langan davomat: bir o'quvchi bir darsga bir marta
            models.UniqueConstraint(
                fields=["student", "lesson"],
                condition=Q(lesson__isnull=False),
                name="unique_student_lesson",
            ),
            # darsga bog'lanmagan (eski usul) davomat: kuniga bir marta
            models.UniqueConstraint(
                fields=["student", "date"],
                condition=Q(lesson__isnull=True),
                name="unique_student_date_nolesson",
            ),
        ]
        indexes = [models.Index(fields=["date"])]

    def __str__(self):
        return f"{self.student} — {self.date:%d.%m.%Y}"

    def is_locked(self, now=None):
        """Dars (para) tugagach davomatni o'zgartirib bo'lmaydi."""
        if self.lesson_id:
            return self.lesson.is_finished(now)
        return self.date < timezone.localdate()

    def clean(self):
        if self.lesson_id and self.student_id:
            if self.student.group_id != self.lesson.group_id:
                raise ValidationError("O'quvchi bu dars guruhiga tegishli emas.")
            if self._state.adding and self.lesson.is_finished():
                raise ValidationError("Dars tugagan, davomat qo'shib bo'lmaydi.")

    def save(self, *args, **kwargs):
        if self.lesson_id:
            self.date = self.lesson.date
        super().save(*args, **kwargs)


class Dars(models.Model):
    """Guruhning bir kunlik darsi (bir para): vaqt oralig'i, mavzu, davomat."""
    group = models.ForeignKey(
        Guruh,
        on_delete=models.CASCADE,
        related_name="lessons",
        verbose_name="Guruh",
    )
    teacher = models.ForeignKey(
        "users.Teacher",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lessons",
        verbose_name="Dars o'tgan ustoz",
    )
    schedule = models.ForeignKey(
        DarsJadvali,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lessons",
        verbose_name="Jadvaldagi dars",
    )
    date = models.DateField("Sana", default=timezone.localdate)
    start_time = models.TimeField("Boshlanish vaqti", null=True, blank=True)
    end_time = models.TimeField("Tugash vaqti", null=True, blank=True)
    topic = models.CharField("Mavzu", max_length=255, blank=True, default="")
    finalized_at = models.DateTimeField("Yakunlangan vaqt", null=True, blank=True, editable=False)
    summary = models.JSONField("Yakuniy hisobot", default=dict, blank=True, editable=False)

    class Meta:
        ordering = ["-date", "-start_time"]
        verbose_name = "Dars"
        verbose_name_plural = "Darslar"
        constraints = [
            models.UniqueConstraint(
                fields=["group", "date", "start_time"], name="unique_group_date_start_lesson"
            )
        ]

    def __str__(self):
        when = f"{self.start_time:%H:%M}-{self.end_time:%H:%M} " if self.start_time and self.end_time else ""
        return f"{self.group} — {self.date:%d.%m.%Y} {when}{self.topic}".strip()

    @property
    def starts_at(self):
        if not self.start_time:
            return None
        return timezone.make_aware(datetime.combine(self.date, self.start_time))

    @property
    def ends_at(self):
        if not self.end_time:
            return None
        return timezone.make_aware(datetime.combine(self.date, self.end_time))

    def is_finished(self, now=None):
        """Dars tugaganmi? Vaqti yozilmagan eski darslar kun o'tgach tugagan hisoblanadi."""
        now = now or timezone.now()
        if self.ends_at is None:
            return self.date < timezone.localdate(now)
        return now >= self.ends_at

    def clean(self):
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError("Tugash vaqti boshlanish vaqtidan keyin bo'lishi kerak.")


class Author(models.Model):
    """Sayt mualliflari: saytdagi "Mualliflar" oynasida chiqadi."""
    full_name = models.CharField("F.I.SH.", max_length=200)
    role = models.CharField("Lavozimi / vazifasi", max_length=200, blank=True)
    contact = models.CharField("Aloqa (Telegram, telefon...)", max_length=200, blank=True)
    order = models.PositiveIntegerField("Tartib raqami", default=0)
    is_visible = models.BooleanField("Saytda ko'rsatilsin", default=True)

    class Meta:
        ordering = ["order", "full_name"]
        verbose_name = "Muallif"
        verbose_name_plural = "Mualliflar"

    def __str__(self):
        return self.full_name


# ---------- Admin'da alohida ro'yxatlar uchun proxy modellar ----------

class PresentStudent(Student):
    class Meta:
        proxy = True
        verbose_name = "Davomatdan o'tgan o'quvchi"
        verbose_name_plural = "Davomatdan o'tganlar"


class AbsentStudent(Student):
    class Meta:
        proxy = True
        verbose_name = "Davomatdan o'tmagan o'quvchi"
        verbose_name_plural = "Davomatdan o'tmaganlar"


class Sababli(models.Model):
    """Ustoz tomonidan sababli deb belgilangan kelmagan kun."""
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="sababli")
    date = models.DateField()
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("student", "date")


class WrongRoomSighting(models.Model):
    """Talaba o'z jadvalidagi xonada emas, boshqa xonadagi kamerada aniqlanganda yoziladi."""
    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="wrong_room_sightings", verbose_name="O'quvchi"
    )
    lesson = models.ForeignKey(
        Dars, on_delete=models.CASCADE, null=True, blank=True,
        related_name="wrong_room_sightings", verbose_name="Jadvaldagi dars",
    )
    date = models.DateField("Sana", default=timezone.localdate)
    expected_room = models.CharField("Jadvaldagi xona", max_length=50, blank=True)
    seen_room = models.CharField("Ko'ringan xona", max_length=50)
    seen_at = models.DateTimeField("Aniqlangan vaqt", auto_now=True)

    class Meta:
        ordering = ["-seen_at"]
        verbose_name = "Boshqa xonada aniqlangan"
        verbose_name_plural = "Boshqa xonalarda aniqlanganlar"
        constraints = [
            models.UniqueConstraint(
                fields=["student", "lesson", "seen_room"],
                condition=Q(lesson__isnull=False),
                name="unique_wrong_room_student_lesson",
            ),
        ]

    def __str__(self):
        return f"{self.student} — darsi {self.expected_room or '-'}, {self.seen_room} xonada"


class CameraSighting(models.Model):
    """Talabaning istalgan kamerada ko'ringan joyi va vaqti (barcha kameralar bo'yicha qidirish uchun)."""
    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="camera_sightings", verbose_name="O'quvchi"
    )
    date = models.DateField("Sana", default=timezone.localdate, db_index=True)
    camera_name = models.CharField("Kamera", max_length=60, blank=True, default="")
    room = models.CharField("Xona", max_length=50, blank=True, default="")
    seen_at = models.DateTimeField("Ko'ringan vaqt", default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-seen_at"]
        verbose_name = "Kamera ko'rinishi"
        verbose_name_plural = "Kamera ko'rinishlari"
        indexes = [models.Index(fields=["date", "student", "-seen_at"])]

    def __str__(self):
        where = " · ".join(p for p in (self.room, self.camera_name) if p) or "Kamera"
        return f"{self.student} — {where} ({timezone.localtime(self.seen_at):%H:%M})"


class StudentPresence(models.Model):
    """Talabaning dars davomidagi joriy holati (sinfda / tashqarida)."""

    STATUS_IN = "in_room"
    STATUS_OUT = "out"
    STATUS_CHOICES = [
        (STATUS_IN, "Sinfda"),
        (STATUS_OUT, "Tashqarida"),
    ]

    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="presences", verbose_name="O'quvchi"
    )
    lesson = models.ForeignKey(
        Dars, on_delete=models.CASCADE, null=True, blank=True,
        related_name="presences", verbose_name="Dars",
    )
    date = models.DateField("Sana", default=timezone.localdate, db_index=True)
    room = models.CharField("Xona", max_length=50, blank=True, default="")
    status = models.CharField("Holat", max_length=12, choices=STATUS_CHOICES, default=STATUS_IN)
    last_in_seen_at = models.DateTimeField("Oxirgi sinfda ko'ringan", default=timezone.now)
    last_out_at = models.DateTimeField("Oxirgi chiqqan vaqt", null=True, blank=True)
    exit_count = models.PositiveIntegerField("Chiqishlar soni", default=0)
    away_seconds_total = models.PositiveIntegerField("Jami tashqaridagi vaqt (sek)", default=0)

    class Meta:
        ordering = ["-last_in_seen_at"]
        verbose_name = "Sinfdagi holat"
        verbose_name_plural = "Sinfdagi holatlar"
        constraints = [
            models.UniqueConstraint(
                fields=["student", "lesson"],
                condition=Q(lesson__isnull=False),
                name="unique_presence_student_lesson",
            ),
            models.UniqueConstraint(
                fields=["student", "date"],
                condition=Q(lesson__isnull=True),
                name="unique_presence_student_date_nolesson",
            ),
        ]
        indexes = [models.Index(fields=["date", "room", "status"])]

    def __str__(self):
        return f"{self.student} — {self.get_status_display()} ({self.room or '-'})"


class StudentMovementEvent(models.Model):
    """Dars davomida talabaning sinfga kirishi, chiqib ketishi va qaytishi jurnali."""

    EVENT_ENTERED = "entered"
    EVENT_LEFT = "left"
    EVENT_RETURNED = "returned"
    EVENT_CHOICES = [
        (EVENT_ENTERED, "Kirdi"),
        (EVENT_LEFT, "Chiqdi"),
        (EVENT_RETURNED, "Qaytdi"),
    ]

    SOURCE_CLASSROOM = "classroom"
    SOURCE_CORRIDOR = "corridor"
    SOURCE_TIMEOUT = "timeout"
    SOURCE_CHOICES = [
        (SOURCE_CLASSROOM, "Sinf kamerasi"),
        (SOURCE_CORRIDOR, "Koridor kamerasi"),
        (SOURCE_TIMEOUT, "Sinfda ko'rinmadi"),
    ]

    student = models.ForeignKey(
        Student, on_delete=models.CASCADE, related_name="movement_events", verbose_name="O'quvchi"
    )
    lesson = models.ForeignKey(
        Dars, on_delete=models.CASCADE, null=True, blank=True,
        related_name="movement_events", verbose_name="Dars",
    )
    date = models.DateField("Sana", default=timezone.localdate, db_index=True)
    event = models.CharField("Hodisa", max_length=12, choices=EVENT_CHOICES)
    source = models.CharField("Manba", max_length=20, choices=SOURCE_CHOICES, default=SOURCE_CLASSROOM)
    room = models.CharField("Xona", max_length=50, blank=True, default="")
    camera_name = models.CharField("Kamera", max_length=60, blank=True, default="")
    duration_seconds = models.PositiveIntegerField("Tashqaridagi davomiylik (sek)", default=0)
    occurred_at = models.DateTimeField("Vaqt", default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        verbose_name = "Chiqish-qaytish hodisasi"
        verbose_name_plural = "Chiqish-qaytish hodisalari"
        indexes = [models.Index(fields=["date", "student", "-occurred_at"])]

    def __str__(self):
        return f"{self.student} — {self.get_event_display()} ({timezone.localtime(self.occurred_at):%H:%M})"

    @property
    def duration_minutes(self):
        return round(self.duration_seconds / 60, 1) if self.duration_seconds else 0


class KioskConfig(models.Model):
    """Admin tanlagan faol kamera va xona sozlamasi (talaba kioski shu xonaga yozadi)."""

    active_room = models.CharField("Faol xona", max_length=50, blank=True, default="")
    camera_name = models.CharField("Kamera nomi", max_length=60, blank=True, default="")
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Kiosk sozlamasi"
        verbose_name_plural = "Kiosk sozlamalari"

    def __str__(self):
        return self.active_room or "Xona tanlanmagan"

    @classmethod
    def get_active_room(cls):
        row = cls.objects.filter(pk=1).values_list("active_room", flat=True).first()
        return (row or "").strip()

    @classmethod
    def get_active(cls):
        return cls.objects.filter(pk=1).first()