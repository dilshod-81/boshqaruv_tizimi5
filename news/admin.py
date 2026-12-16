from django.contrib import admin
from django.db.models import Q
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.html import format_html

from .models import (
    AbsentStudent,
    Attendance,
    Author,
    CameraSighting,
    Dars,
    DarsJadvali,
    Guruh,
    PresentStudent,
    Semestr,
    Student,
    StudentMovementEvent,
    StudentPresence,
    WrongRoomSighting,
)
from users.models import Teacher


def own_teacher(request):
    """Superuser uchun None (hammasini ko'radi). Ustoz profili bor foydalanuvchi uchun
    uning Teacher obyekti. Profilsiz staff (admin) uchun ham None."""
    user = request.user
    if user.is_superuser:
        return None
    teacher = getattr(user, "teacher_profile", None)
    if teacher is not None and teacher.is_active:
        return teacher
    return None


def student_scope(teacher):
    """Ustoz o'z guruhidagi yoki o'zi qo'shgan o'quvchilarni ko'radi."""
    return Q(group__teacher=teacher) | Q(created_by=teacher)


class TeacherScopedAdmin(admin.ModelAdmin):
    """Ustoz faqat o'ziga tegishli yozuvlarni ko'radi va tahrirlaydi.
    Admin/superuser hammasini ko'radi.

    Pastki sinflar `scope_q(teacher)` ni yozadi. Tanlov maydonlarini
    cheklash uchun `own_groups_field` / `own_teacher_field` ishlatiladi."""

    own_groups_field = None   # masalan "group" (Guruh tanlash maydoni)
    own_teacher_field = None  # masalan "teacher" (Ustoz tanlash maydoni)

    def scope_q(self, teacher):
        raise NotImplementedError

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        teacher = own_teacher(request)
        if teacher is not None:
            qs = qs.filter(self.scope_q(teacher)).distinct()
        return qs

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        teacher = own_teacher(request)
        if teacher is not None:
            if db_field.name == self.own_groups_field:
                kwargs["queryset"] = Guruh.objects.filter(teacher=teacher)
            elif db_field.name == self.own_teacher_field:
                kwargs["queryset"] = Teacher.objects.filter(pk=teacher.pk)
                kwargs.setdefault("initial", teacher.pk)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Teacher)
class TeacherAdmin(TeacherScopedAdmin):
    list_display = ("full_name", "user", "phone", "face_status", "is_active")
    list_filter = ("is_active",)
    search_fields = ("full_name", "phone", "user__username")
    exclude = ("face", "face_samples")  # biometrik ma'lumot qo'lda tahrirlanmaydi

    def scope_q(self, teacher):
        return Q(pk=teacher.pk)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj)) + ["face_status", "enroll_link"]
        if own_teacher(request) is not None:
            fields += ["user", "is_active"]  # ustoz o'z loginini/holatini o'zgartira olmaydi
        return fields

    @admin.display(description="Yuz kiritilgan", boolean=True)
    def face_status(self, obj):
        return obj.has_face

    @admin.display(description="Yuzni kiritish")
    def enroll_link(self, obj):
        if not obj.pk:
            return "Avval saqlang"
        try:
            url = reverse("enroll_teacher", args=[obj.pk])
        except NoReverseMatch:
            return "-"
        return format_html('<a href="{}" target="_blank">Yuzni kiritish / yangilash</a>', url)

    def has_add_permission(self, request):
        if own_teacher(request) is not None:
            return False
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        if own_teacher(request) is not None:
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Guruh)
class GuruhAdmin(TeacherScopedAdmin):
    list_display = ("name", "teacher", "student_count")
    list_filter = (("teacher", admin.RelatedOnlyFieldListFilter),)
    search_fields = ("name", "teacher__full_name")
    own_teacher_field = "teacher"

    def scope_q(self, teacher):
        return Q(teacher=teacher)

    @admin.display(description="O'quvchilar soni")
    def student_count(self, obj):
        return obj.students.count()


@admin.register(Semestr)
class SemestrAdmin(admin.ModelAdmin):
    """Semestrni faqat admin boshqaradi; ustozlar faqat tanlaydi."""
    list_display = ("name", "start_date", "end_date", "is_active")
    list_filter = ("is_active",)

    def _is_plain_admin(self, request):
        return own_teacher(request) is None

    def has_add_permission(self, request):
        return self._is_plain_admin(request) and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return self._is_plain_admin(request) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return self._is_plain_admin(request) and super().has_delete_permission(request, obj)

    def has_module_permission(self, request):
        return self._is_plain_admin(request) and super().has_module_permission(request)


@admin.register(DarsJadvali)
class DarsJadvaliAdmin(TeacherScopedAdmin):
    """Haftalik dars jadvali (bir semestr uchun). Ustoz faqat o'z guruhlariga yozadi."""
    list_display = (
        "semester", "group", "weekday_name", "start_time", "end_time",
        "muddat_label", "subject", "room", "teacher",
    )
    list_filter = (
        ("semester", admin.RelatedOnlyFieldListFilter),
        "weekday",
        ("group", admin.RelatedOnlyFieldListFilter),
    )
    search_fields = ("group__name", "subject", "teacher__full_name")
    ordering = ("semester", "weekday", "start_time")
    own_groups_field = "group"
    own_teacher_field = "teacher"

    def scope_q(self, teacher):
        return Q(teacher=teacher) | Q(group__teacher=teacher)

    @admin.display(description="Hafta kuni", ordering="weekday")
    def weekday_name(self, obj):
        return obj.get_weekday_display()

    @admin.display(description="Muddat")
    def muddat_label(self, obj):
        return obj.period_label

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "semester":
            kwargs["queryset"] = Semestr.objects.filter(is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        teacher = own_teacher(request)
        if teacher is not None and obj.teacher_id is None:
            obj.teacher = teacher
        super().save_model(request, obj, form, change)


@admin.register(Student)
class StudentAdmin(TeacherScopedAdmin):
    list_display = (
        "full_name", "group", "created_by", "pin", "face_status",
        "face_adapt_count", "face_updated_at", "is_active",
    )
    list_filter = (("group", admin.RelatedOnlyFieldListFilter), "is_active")
    search_fields = ("full_name", "pin")
    exclude = ("face", "face_samples")  # biometrik ma'lumot qo'lda tahrirlanmaydi
    readonly_fields = ("face_status", "face_adapt_count", "face_updated_at", "enroll_link", "created_by")
    own_groups_field = "group"

    def scope_q(self, teacher):
        return student_scope(teacher)

    def save_model(self, request, obj, form, change):
        teacher = own_teacher(request)
        if not change and teacher is not None and obj.created_by_id is None:
            obj.created_by = teacher
        super().save_model(request, obj, form, change)

    @admin.display(description="Yuz kiritilgan", boolean=True)
    def face_status(self, obj):
        return obj.has_face

    @admin.display(description="Yuzni kiritish")
    def enroll_link(self, obj):
        if not obj.pk:
            return "Avval saqlang"
        try:
            url = reverse("enroll", args=[obj.pk])
        except NoReverseMatch:
            return "-"
        return format_html('<a href="{}" target="_blank">Yuzni kiritish / yangilash</a>', url)


@admin.register(Attendance)
class AttendanceAdmin(TeacherScopedAdmin):
    list_display = ("student", "lesson", "date", "checked_at")
    list_filter = ("date", ("student__group", admin.RelatedOnlyFieldListFilter))
    search_fields = ("student__full_name",)
    date_hierarchy = "date"
    autocomplete_fields = ("student", "lesson")  # tegishli admin.get_queryset orqali cheklanadi
    list_select_related = ("student", "lesson", "lesson__group")

    def scope_q(self, teacher):
        return Q(student__group__teacher=teacher) | Q(student__created_by=teacher)

    def _locked(self, request, obj):
        """Dars tugagach davomatni faqat superuser o'zgartira oladi."""
        return obj is not None and obj.is_locked() and not request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        if self._locked(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if self._locked(request, obj):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Dars)
class DarsAdmin(TeacherScopedAdmin):
    list_display = ("date", "start_time", "end_time", "group", "teacher", "topic", "finalized_at")
    list_filter = (
        "date",
        ("group", admin.RelatedOnlyFieldListFilter),
        ("teacher", admin.RelatedOnlyFieldListFilter),
    )
    search_fields = ("topic", "group__name", "teacher__full_name")
    date_hierarchy = "date"
    own_groups_field = "group"
    own_teacher_field = "teacher"
    readonly_fields = ("finalized_at", "summary")

    def scope_q(self, teacher):
        return Q(group__teacher=teacher)

    def get_readonly_fields(self, request, obj=None):
        fields = list(super().get_readonly_fields(request, obj))
        # dars yakunlangach guruh/sana/vaqtni o'zgartirib bo'lmaydi (mavzuni mumkin)
        if obj is not None and obj.finalized_at and not request.user.is_superuser:
            fields += ["group", "teacher", "schedule", "date", "start_time", "end_time"]
        return fields

    def has_delete_permission(self, request, obj=None):
        if obj is not None and not request.user.is_superuser:
            if obj.finalized_at or obj.attendances.exists():
                return False
        return super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        teacher = own_teacher(request)
        if teacher is not None and obj.teacher_id is None:
            obj.teacher = teacher
        super().save_model(request, obj, form, change)


@admin.register(Author)
class AuthorAdmin(admin.ModelAdmin):
    list_display = ("full_name", "role", "contact", "order", "is_visible")
    list_editable = ("order", "is_visible")
    search_fields = ("full_name", "role", "contact")


# ---------- proxy ro'yxatlar (faqat ko'rish) ----------

class _ReadOnlyStudentAdmin(TeacherScopedAdmin):
    list_display = ("full_name", "group", "created_by", "has_face_icon")
    list_filter = (("group", admin.RelatedOnlyFieldListFilter),)
    search_fields = ("full_name",)

    def scope_q(self, teacher):
        return student_scope(teacher)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Yuz", boolean=True)
    def has_face_icon(self, obj):
        return obj.has_face

    def _day(self, request):
        """?day=YYYY-MM-DD, bo'lmasa bugun."""
        try:
            return parse_date(request.GET.get("day", "")) or timezone.localdate()
        except ValueError:
            return timezone.localdate()

    def _came_ids(self, request):
        return Attendance.objects.filter(date=self._day(request)).values_list(
            "student_id", flat=True
        )


@admin.register(PresentStudent)
class PresentStudentAdmin(_ReadOnlyStudentAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            is_active=True, group__isnull=False, id__in=self._came_ids(request)
        )


@admin.register(AbsentStudent)
class AbsentStudentAdmin(_ReadOnlyStudentAdmin):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            is_active=True, group__isnull=False
        ).exclude(
            id__in=self._came_ids(request)
        )


@admin.register(WrongRoomSighting)
class WrongRoomSightingAdmin(TeacherScopedAdmin):
    list_display = ("student", "date", "expected_room", "seen_room", "seen_at")
    list_filter = ("date", "seen_room", ("student__group", admin.RelatedOnlyFieldListFilter))
    search_fields = ("student__full_name", "expected_room", "seen_room")
    date_hierarchy = "date"

    def scope_q(self, teacher):
        return Q(student__group__teacher=teacher)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(CameraSighting)
class CameraSightingAdmin(TeacherScopedAdmin):
    list_display = ("student", "date", "camera_name", "room", "seen_at")
    list_filter = ("date", "room", "camera_name", ("student__group", admin.RelatedOnlyFieldListFilter))
    search_fields = ("student__full_name", "student__pin", "camera_name", "room")
    date_hierarchy = "date"

    def scope_q(self, teacher):
        return Q(student__group__teacher=teacher)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(StudentPresence)
class StudentPresenceAdmin(TeacherScopedAdmin):
    list_display = ("student", "date", "room", "status", "exit_count", "away_seconds_total", "last_in_seen_at")
    list_filter = ("date", "status", "room", ("student__group", admin.RelatedOnlyFieldListFilter))
    search_fields = ("student__full_name", "room")
    date_hierarchy = "date"

    def scope_q(self, teacher):
        return Q(student__group__teacher=teacher)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(StudentMovementEvent)
class StudentMovementEventAdmin(TeacherScopedAdmin):
    list_display = ("student", "date", "event", "source", "room", "duration_seconds", "occurred_at")
    list_filter = ("date", "event", "source", "room", ("student__group", admin.RelatedOnlyFieldListFilter))
    search_fields = ("student__full_name", "room", "camera_name")
    date_hierarchy = "date"

    def scope_q(self, teacher):
        return Q(student__group__teacher=teacher)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False