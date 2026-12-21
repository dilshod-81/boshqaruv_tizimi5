import csv
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from datetime import date, time, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils.http import urlencode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.mixins import UserPassesTestMixin
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time
from django.views import View
from django.views.generic import TemplateView
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from django.core.exceptions import ValidationError

from users.models import Teacher
from users.utils import is_teacher

from .models import (
    Attendance, CameraSighting, Dars, DarsJadvali, Guruh, KioskConfig, Sababli, Semestr, Student,
    StudentMovementEvent, StudentPresence, WrongRoomSighting, generate_pin,
)
from .attendance_service import (
    finalize_due_lessons, find_current_slot, get_or_create_lesson,
    get_room_presence_stats, mark_attendance, mark_stale_classroom_absences,
    pick_slot, record_camera_sighting, update_student_presence,
)
from .face_index import (
    MARGIN, TEACHER_THRESHOLD, THRESHOLD, append_diverse_sample,
    get_face_index, select_diverse_samples, valid_descriptor as _valid_descriptor,
)
from .timetable import (
    build_timetable_pdf, get_group_timetable, get_teacher_timetable,
    resolve_timetable_selection,
)

TEACHER_SESSION_SECONDS = 15 * 60  # yuz orqali kirgan ustoz sessiyasi 15 daqiqa
MAX_FAILS = 5              # xato PIN urinishlari soni
LOCK_SECONDS = 300         # bloklash muddati (5 daqiqa)
FACE_RATE_LIMIT = getattr(settings, "FACE_RATE_LIMIT", 600)  # bir nechta kamera/qurilma uchun 1 daqiqada 600 so'rov
FACE_RATE_WINDOW = getattr(settings, "FACE_RATE_WINDOW", 60)
MAX_PHOTO_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_BATCH_FACES = 40       # bitta kiosk so'rovidagi maksimal yuzlar soni
MAX_VIDEO_BATCH_FACES = 150  # ustoz video tahlilidagi maksimal yuzlar soni
ADAPT_MAX_DIST = 0.42      # bazadagi yuzni moslashtirish uchun maksimal masofa
ADAPT_MIN_MARGIN = 0.12    # ikkinchi nomzoddan minimal farq
ADAPT_OLD_WEIGHT = 0.85    # 85% eski + 15% yangi
ADAPT_NEW_WEIGHT = 0.15
DUPLICATE_FACE_DISTANCE = 0.35  # Bir xil talaba uchun ikki mustaqil yuz deskriptori chegarasi


# ---------- yordamchi funksiyalar ----------

def _client_ip(request):
    # X-Forwarded-For faqat ishonchli proxy (Nginx) ortida o'qiladi.
    # settings.py da TRUST_PROXY_HEADERS = True qiling, agar Nginx ortida bo'lsangiz.
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def _fnum(val, default=0.0):
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return default


def _verify_liveness(liveness, strict=False):
    """Kamera orqali jonli yuzni tekshirish (oddiy rejimda 2+ kadrda tez, qattiq rejimda ko'z yumish majburiy)."""
    if not isinstance(liveness, dict):
        return False, "Jonlilik ma'lumoti yuborilmadi (rasm bilan kirish taqiqlangan)."
    if liveness.get("screen_detected"):
        return False, "Telefon ekrani yoki rasm ramkasi aniqlandi."
    if liveness.get("static_photo"):
        return False, "Harakatsiz rasm aniqlandi. Jonli yuz ko'rsating."

    frames = liveness.get("frames", 0)
    if not isinstance(frames, int) or isinstance(frames, bool):
        return False, "Yuz yetarlicha kadrda kuzatilmadi."

    if strict or bool(liveness.get("strict")):
        if frames < 5:
            return False, "Yuz yetarlicha kadrda kuzatilmadi. Kameraga biroz qarab turing."
        ear_delta = _fnum(liveness.get("ear_delta"))
        blink = bool(liveness.get("blink"))
        if blink and ear_delta >= 0.036:
            return True, ""
        return False, "Qattiq tekshiruv: ko'zingizni pirpirating."

    if frames < 2:
        return False, "Yuz yetarlicha kadrda kuzatilmadi. Kameraga qarab turing."
    return True, ""


def _maybe_adapt_face(student, new_desc, best_d, second_d, res):
    """Faqat yangi davomatda va juda ishonchli tanishda yuz vektorini 85% eski + 15% yangi qilib moslashtiradi."""
    if not (res.get("ok") and not res.get("already")):
        return
    if best_d > ADAPT_MAX_DIST or (second_d - best_d) < ADAPT_MIN_MARGIN:
        return
    if not (_valid_descriptor(student.face) and _valid_descriptor(new_desc)):
        return
    blended = [
        round(ADAPT_OLD_WEIGHT * old + ADAPT_NEW_WEIGHT * new, 6)
        for old, new in zip(student.face, new_desc)
    ]
    if _valid_descriptor(blended):
        student.face = blended
        student.face_updated_at = timezone.now()
        student.face_adapt_count = (student.face_adapt_count or 0) + 1
        fields = ["face", "face_updated_at", "face_adapt_count"]
        if append_diverse_sample(student, new_desc):
            fields.append("face_samples")
        student.save(update_fields=fields)


def _is_real_image(f):
    try:
        Image.open(f).verify()
        return True
    except Exception:
        return False
    finally:
        f.seek(0)


def _lesson_time_range(lesson):
    if not lesson:
        return "-"
    if lesson.start_time and lesson.end_time:
        return f"{lesson.start_time:%H:%M}–{lesson.end_time:%H:%M}"
    if lesson.start_time:
        return f"{lesson.start_time:%H:%M}"
    return "-"


def _lesson_label(lesson, include_group=False):
    parts = []
    if include_group and lesson.group_id:
        parts.append(lesson.group.name)
    tr = _lesson_time_range(lesson)
    if tr != "-":
        parts.append(tr)
    sched = getattr(lesson, "schedule", None)
    subj = sched.subject.strip() if sched and sched.subject else ""
    tur = sched.get_tur_display() if sched and sched.tur else ""
    if subj and tur:
        parts.append(f"{subj} ({tur})")
    elif subj:
        parts.append(subj)
    elif tur:
        parts.append(tur)
    if lesson.topic:
        parts.append(lesson.topic.strip())
    return " — ".join(parts) if parts else f"Dars #{lesson.pk}"


def build_lesson_rows(lessons, students_qs, day):
    """Har bir dars (para) kesimida xulosa: jami, o'tgan, sababli, o'tmagan."""
    lessons = list(lessons)
    if not lessons:
        return []
    group_ids = {l.group_id for l in lessons}
    totals = {
        r["group_id"]: r["n"]
        for r in students_qs.filter(group_id__in=group_ids)
        .order_by()
        .values("group_id")
        .annotate(n=Count("id"))
    }
    lesson_ids = [l.pk for l in lessons]
    att_by_lesson = defaultdict(set)
    for lid, sid in (
        Attendance.objects.filter(lesson_id__in=lesson_ids, student__in=students_qs)
        .values_list("lesson_id", "student_id")
    ):
        att_by_lesson[lid].add(sid)

    sababli_by_group = defaultdict(set)
    for sid, gid in (
        Sababli.objects.filter(date=day, student__in=students_qs, student__group_id__in=group_ids)
        .values_list("student_id", "student__group_id")
    ):
        sababli_by_group[gid].add(sid)

    rows = []
    for l in lessons:
        total = totals.get(l.group_id, 0)
        came_ids = att_by_lesson.get(l.pk, set())
        c = len(came_ids)
        exc = len(sababli_by_group.get(l.group_id, set()) - came_ids)
        sched = getattr(l, "schedule", None)
        rows.append({
            "lesson": l,
            "group": l.group,
            "teacher": l.teacher or l.group.teacher,
            "time_range": _lesson_time_range(l),
            "subject": sched.subject.strip() if sched and sched.subject else "",
            "tur": sched.get_tur_display() if sched and sched.tur else "",
            "topic": l.topic,
            "total": total,
            "came": c,
            "excused": exc,
            "absent": max(total - c - exc, 0),
        })
    return rows


def build_daily_summary_rows(lessons, groups, students_qs, day, include_unscheduled=True):
    """Kunlik xulosa qatorlari: dars (para) bo'lsa har bir dars alohida, dars bo'lmagan guruhlar esa guruh bo'yicha."""
    lesson_rows = build_lesson_rows(lessons, students_qs, day)
    rows = [
        {
            "lesson": r["lesson"],
            "group": r["group"],
            "teacher": r["teacher"],
            "time_range": r["time_range"],
            "subject": r["subject"],
            "tur": r["tur"],
            "total": r["total"],
            "came": r["came"],
            "absent": r["absent"],
            "excused": r["excused"],
            "topics": [r["topic"]] if r["topic"] else [],
            "held": bool(r["topic"]) or r["came"] > 0 or bool(r["lesson"].finalized_at),
        }
        for r in lesson_rows
    ]
    if include_unscheduled:
        lesson_group_ids = {r["group"].id for r in lesson_rows}
        other_groups = [g for g in groups if g.id not in lesson_group_ids]
        if other_groups:
            for r in build_group_rows(other_groups, students_qs, [day])[day]:
                rows.append({
                    "lesson": None,
                    "time_range": "-",
                    "subject": "",
                    "tur": "",
                    **r,
                })
    rows.sort(
        key=lambda r: (
            r["group"].name.casefold(),
            r["lesson"].start_time.strftime("%H:%M:%S") if r["lesson"] and r["lesson"].start_time else "99:99:99",
            r["lesson"].pk if r["lesson"] else 0,
        )
    )
    return rows


def _held_lesson_ids(lessons_qs, att_lesson_ids):
    """Dars o'tilgan deb hisoblanadigan Dars IDlari (davomat, mavzu yoki yakunlangan)."""
    return {
        l.pk
        for l in lessons_qs
        if l.topic or l.finalized_at is not None or l.pk in att_lesson_ids
    }


def build_group_rows(groups, students_qs, days):
    """Har bir kun va har bir guruh uchun: dars bo'lganmi, mavzu, nechta o'tgan/o'tmagan.
    Natija: {sana: [qator, ...]}. Dars o'tgan = shu kuni Dars (mavzu) yozilgan
    yoki kamida bitta o'quvchi davomatdan o'tgan."""
    groups = list(groups)
    totals = {
        r["group_id"]: r["n"]
        for r in students_qs.order_by().values("group_id").annotate(n=Count("id"))
    }
    came = {}
    for r in (
        Attendance.objects.filter(date__in=days, student__in=students_qs)
        .order_by()
        .values("date", "student__group_id")
        .annotate(n=Count("student", distinct=True))
    ):
        came[(r["date"], r["student__group_id"])] = r["n"]
    topics = defaultdict(list)
    for l in Dars.objects.filter(date__in=days, group__in=groups):
        if l.topic:
            topics[(l.date, l.group_id)].append(l.topic)

    # sababli deb belgilanganlar (o'zi kelib o'tganlar hisobga olinmaydi)
    attended = set(
        Attendance.objects.filter(date__in=days, student__in=students_qs)
        .values_list("date", "student_id")
    )
    excused = defaultdict(int)
    for d_, sid, gid in Sababli.objects.filter(
        date__in=days, student__in=students_qs
    ).values_list("date", "student_id", "student__group_id"):
        if (d_, sid) not in attended:
            excused[(d_, gid)] += 1

    result = {}
    for d in days:
        rows = []
        for g in groups:
            total = totals.get(g.id, 0)
            c = came.get((d, g.id), 0)
            exc = excused.get((d, g.id), 0)
            tp = topics.get((d, g.id), [])
            rows.append({
                "group": g,
                "teacher": g.teacher,
                "total": total,
                "came": c,
                "absent": max(total - c - exc, 0),  # sababsiz o'tmaganlar
                "excused": exc,
                "topics": tp,
                "held": bool(tp) or c > 0,
            })
        result[d] = rows
    return result


# ---------- ruxsatlar ----------

class StaffOrTeacherMixin(UserPassesTestMixin):
    """Ustoz (faqat o'z guruhi) yoki admin/staff (hamma o'quvchi)."""
    login_url = "login"

    def test_func(self):
        user = self.request.user
        return is_teacher(user) or (user.is_authenticated and user.is_staff)

    def get_students(self):
        user = self.request.user
        qs = Student.objects.filter(is_active=True)
        if is_teacher(user):
            return qs.filter(group__teacher=user.teacher_profile)
        return qs

    def get_groups(self):
        """Ustoz faqat o'z guruhlarini, admin/staff hammasini ko'radi."""
        user = self.request.user
        qs = Guruh.objects.select_related("teacher").order_by("name")
        if is_teacher(user):
            return qs.filter(teacher=user.teacher_profile)
        return qs

    def get_group_id(self):
        """?group=<id> faqat ruxsat etilgan guruhlar ichida bo'lsa qaytadi, aks holda None."""
        if hasattr(self, "_group_id_cache"):
            return self._group_id_cache
        gid = self.request.GET.get("group", "")
        if gid.isdigit() and self.get_groups().filter(pk=int(gid)).exists():
            self._group_id_cache = int(gid)
        else:
            self._group_id_cache = None
        return self._group_id_cache

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        finalize_due_lessons()  # tugagan darslar davomati qotiriladi
        # Ustoz faqat o'zini ko'radi, shuning uchun ustoz ismlari faqat admin/staff'ga kerak
        context["show_teachers"] = not is_teacher(self.request.user)
        return context

    def get_group_students(self):
        """O'quvchilar: ruxsat doirasida (faqat guruhga biriktirilganlar), tanlangan guruh bo'lsa shu guruh bilan."""
        qs = self.get_students().filter(group__isnull=False)
        gid = self.get_group_id()
        return qs.filter(group_id=gid) if gid else qs


class TeacherOnlyMixin(StaffOrTeacherMixin):
    """Faqat ustozlar. Admin kirsa, o'tganlar sahifasiga yo'naltiriladi."""

    def test_func(self):
        return is_teacher(self.request.user)

    def handle_no_permission(self):
        user = self.request.user
        if user.is_authenticated and user.is_staff:
            return redirect("present_list")
        return super().handle_no_permission()


class DayMixin:
    def get_one_day(self):
        """?date=YYYY-MM-DD bo'lsa shu kun, bo'lmasa None."""
        try:
            return parse_date(self.request.GET.get("date", ""))
        except ValueError:
            return None

    def get_day(self):
        """?date bo'lsa shu kun, bo'lmasa bugun."""
        return self.get_one_day() or timezone.localdate()

    def get_semesters(self):
        return Semestr.objects.order_by("-is_active", "-start_date", "name")

    def get_semester_param(self):
        """?semester=<id>|std:1|std:2 yoki eski ?sem=1|2 ni tekshirib qaytaradi."""
        if hasattr(self, "_semester_param_cache"):
            return self._semester_param_cache
        raw = (self.request.GET.get("semester") or "").strip()
        if raw.isdigit() and Semestr.objects.filter(pk=int(raw)).exists():
            self._semester_param_cache = str(int(raw))
        elif raw in ("std:1", "std:2"):
            self._semester_param_cache = raw
        else:
            legacy = (self.request.GET.get("sem") or "").strip()
            self._semester_param_cache = f"std:{legacy}" if legacy in ("1", "2") else ""
        return self._semester_param_cache

    def resolve_semester(self, day):
        """Tanlangan semestr yoki sanaga mos (start_date, end_date, name) qaytaradi."""
        param = self.get_semester_param()
        if param.isdigit():
            db = Semestr.objects.filter(pk=int(param)).first()
            if db:
                return db.start_date, db.end_date, db.name
        if param in ("std:1", "std:2"):
            return semester_range(day, int(param.split(":")[1]))
        return semester_range(day)

    def get_lessons(self, day):
        qs = Dars.objects.filter(date=day).select_related("group", "teacher", "schedule")
        user = self.request.user
        if is_teacher(user):
            qs = qs.filter(group__teacher=user.teacher_profile)
        gid = self.get_group_id()
        if gid:
            qs = qs.filter(group_id=gid)
        return qs.order_by("start_time", "group__name", "id")

    def get_lesson_id(self, day):
        """?lesson=<id> faqat tanlangan kun va guruh doirasidagi dars bo'lsa qaytadi."""
        cache = getattr(self, "_lesson_id_cache", {})
        if day in cache:
            return cache[day]
        raw = (self.request.GET.get("lesson") or "").strip()
        lid = int(raw) if raw.isdigit() and self.get_lessons(day).filter(pk=int(raw)).exists() else None
        cache[day] = lid
        self._lesson_id_cache = cache
        return lid

    def get_selected_lesson(self, day):
        lid = self.get_lesson_id(day)
        if not lid:
            return None
        return self.get_lessons(day).filter(pk=lid).first()

    def get_group_rows(self, day, only_selected=False):
        """Tanlangan kun uchun guruhlar xulosasi.
        only_selected=True bo'lsa va guruh tanlangan bo'lsa, faqat shu guruh qaytadi."""
        groups = self.get_groups()
        gid = self.get_group_id()
        if only_selected and gid:
            groups = groups.filter(pk=gid)
        return build_group_rows(list(groups), self.get_students(), [day])[day]


# ---------- kiosk (talabalar uchun, login kerak emas) ----------

SIGHT_ONLY_THRESHOLD = 0.48
CORRIDOR_SIGHT_THRESHOLD = 0.55


def _handle_sight_only(
    student, best_d, liveness=None, camera_name="", camera_room="", camera_role="classroom"
):
    """Boshqa kamerada allaqachon o'tgan talabaning joylashuvini xavfsiz qayd etish.
    Davomat yozmaydi va yuz shablonini yangilamaydi."""
    if isinstance(liveness, dict):
        if liveness.get("screen_detected") or liveness.get("static_photo"):
            return {
                "ok": False,
                "sight_only": True,
                "spoof": True,
                "error": "Rasm/ekran rad etildi.",
            }
    limit = CORRIDOR_SIGHT_THRESHOLD if camera_role == "corridor" else SIGHT_ONLY_THRESHOLD
    if best_d >= limit:
        return {"ok": False, "sight_only": True, "error": "Aniq tanilmadi"}

    movement = update_student_presence(
        student,
        camera_role=camera_role,
        camera_name=camera_name,
        camera_room=camera_room,
        allow_create=False,
    )
    sight_room = camera_room or (movement.get("room", "") if movement else "")
    sight = record_camera_sighting(
        student, camera_name=camera_name, camera_room=sight_room
    )
    res = {
        "ok": True,
        "sight_only": True,
        "already": True,
        "student_id": student.pk,
        "name": student.full_name,
        "group": student.group.name if student.group else "",
        "camera_name": sight.camera_name,
        "room": sight.room,
        "time": timezone.localtime(sight.seen_at).strftime("%H:%M"),
    }
    if movement:
        res["movement"] = movement
    return res


def _is_admin_user(user):
    return bool(user.is_authenticated and (user.is_staff or user.is_superuser))


def _active_rooms():
    return sorted({
        r.strip()
        for r in DarsJadvali.objects.filter(semester__is_active=True)
        .exclude(room="")
        .values_list("room", flat=True)
        if r.strip()
    })


class KioskView(TemplateView):
    template_name = "davomat/kiosk.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        is_admin = _is_admin_user(self.request.user)
        context["is_admin"] = is_admin
        context["rooms"] = _active_rooms() if is_admin else []
        context["active_room"] = KioskConfig.get_active_room()
        return context


class KioskConfigView(View):
    """Admin tanlagan faol xona va kamera sozlamasini saqlaydi."""
    http_method_names = ["get", "post"]

    def get(self, request, *args, **kwargs):
        if not _is_admin_user(request.user):
            return JsonResponse({"ok": False, "error": "Ruxsat yo'q"}, status=403)
        cfg = KioskConfig.get_active()
        return JsonResponse({
            "ok": True,
            "active_room": cfg.active_room if cfg else "",
            "camera_name": cfg.camera_name if cfg else "",
        })

    def post(self, request, *args, **kwargs):
        if not _is_admin_user(request.user):
            return JsonResponse({"ok": False, "error": "Ruxsat yo'q"}, status=403)
        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)

        active_room = " ".join(str(data.get("active_room") or "").split())[:50]
        camera_name = " ".join(str(data.get("camera_name") or "").split())[:60]
        cfg, _ = KioskConfig.objects.get_or_create(pk=1)
        cfg.active_room = active_room
        if active_room:
            if camera_name:
                cfg.camera_name = camera_name
        else:
            cfg.camera_name = ""
        cfg.save(update_fields=["active_room", "camera_name", "updated_at"])
        return JsonResponse({
            "ok": True,
            "active_room": cfg.active_room,
            "camera_name": cfg.camera_name,
        })


class KioskPresenceView(View):
    """Kiosk uchun jonli sinfdagi talabalar soni va chiqish-qaytish holatini qaytaradi."""
    http_method_names = ["get"]

    def get(self, request, *args, **kwargs):
        room = str(request.GET.get("room") or "").strip()[:50]
        camera_name = str(request.GET.get("camera_name") or "").strip()[:60]
        ping = request.GET.get("ping") == "1"
        timeout_events = (
            mark_stale_classroom_absences(room=room, camera_name=camera_name)
            if ping else []
        )
        stats = get_room_presence_stats(room=room)
        return JsonResponse({"ok": True, **stats, "timeout_events": timeout_events})


class CheckinView(View):
    http_method_names = ["post"]

    def mark(self, student):
        # davomat o'quvchining O'Z GURUHI darsiga yoziladi; admin faol xona tanlagan bo'lsa shu xona tekshiriladi
        return JsonResponse(mark_attendance(student, camera_room=KioskConfig.get_active_room()))

    def login_teacher(self, request, teacher):
        login(request, teacher.user, backend="django.contrib.auth.backends.ModelBackend")
        request.session.set_expiry(TEACHER_SESSION_SECONDS)
        return JsonResponse({
            "ok": True,
            "teacher": True,
            "name": teacher.full_name,
            "redirect": f"{reverse('profile')}?date={timezone.localdate():%Y-%m-%d}",
        })

    def check_pin(self, request, pin):
        key = f"pin_fails:{_client_ip(request)}"
        if cache.get(key, 0) >= MAX_FAILS:
            return JsonResponse(
                {"ok": False, "error": "Juda ko'p xato urinish. Birozdan keyin urinib ko'ring."},
                status=429,
            )
        student = Student.objects.filter(pin=pin, is_active=True).first()
        if not student:
            cache.add(key, 0, LOCK_SECONDS)
            try:
                cache.incr(key)
            except ValueError:
                cache.set(key, 1, LOCK_SECONDS)
            return JsonResponse({"ok": False, "error": "PIN topilmadi"})
        # Muvaffaqiyatli urinishda hisoblagich o'chirilmaydi (limitni aylanib o'tishning oldini oladi)
        return self.mark(student)

    def check_face(
        self,
        request,
        desc,
        liveness=None,
        teacher_only=False,
        strict=False,
        camera_room="",
        camera_name="",
        camera_role="classroom",
    ):
        if not _valid_descriptor(desc):
            return JsonResponse({"ok": False, "error": "Yuz aniqlanmadi"})

        role = "corridor" if camera_role == "corridor" else "classroom"
        if role != "corridor":
            live_ok, live_err = _verify_liveness(liveness, strict=strict or teacher_only)
            if not live_ok:
                return JsonResponse({"ok": False, "spoof": True, "error": live_err})

        index = get_face_index(
            include_students=not teacher_only,
            include_teachers=True,
        )
        if index.sample_count == 0:
            return JsonResponse({"ok": False, "error": "Tanilmadi"})

        kind, obj, best_d, second_d, limit = index.match(desc)
        if kind == "teacher":
            if role == "corridor":
                return JsonResponse({"ok": False, "error": "Talaba topilmadi"})
            return self.login_teacher(request, obj)
        if kind == "student":
            if role == "corridor":
                return JsonResponse(
                    _handle_sight_only(
                        obj,
                        best_d,
                        liveness=liveness,
                        camera_name=camera_name,
                        camera_room=camera_room,
                        camera_role="corridor",
                    )
                )
            res = mark_attendance(obj, camera_room=camera_room)
            _maybe_adapt_face(obj, desc, best_d, second_d, res)
            mv = None
            if res.get("ok"):
                mv = update_student_presence(
                    obj,
                    camera_role="classroom",
                    camera_name=camera_name,
                    camera_room=camera_room,
                    allow_create=True,
                )
                if mv:
                    res["movement"] = mv
            sight_room = camera_room or (mv.get("room", "") if mv else "")
            record_camera_sighting(obj, camera_name=camera_name, camera_room=sight_room)
            return JsonResponse(res)

        resp = {"ok": False, "error": "Tanilmadi"}
        if settings.DEBUG:  # faqat DEBUG=True da sabab ko'rinadi
            resp["debug"] = (
                f"masofa={best_d:.2f}, chegara={limit}, "
                f"ikkinchi={second_d:.2f}, nomzodlar={index.owner_count}"
            )
        return JsonResponse(resp)

    def check_batch(
        self,
        request,
        items,
        strict=False,
        default_room="",
        default_name="",
        default_role="classroom",
    ):
        """Bir nechta yuzni bir so'rovda tekshirish (100+ talaba uchun video oqimi)."""
        if len(items) > MAX_BATCH_FACES:
            items = items[:MAX_BATCH_FACES]

        slot_results = [None] * len(items)
        match_queue = []

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                slot_results[idx] = {"index": idx, "ok": False, "error": "Noto'g'ri element"}
                continue

            track_id = item.get("track_id")
            desc = item.get("descriptor")
            item_room = str(item.get("camera_room") or default_room or "").strip()[:50]
            item_name = str(item.get("camera_name") or default_name or "").strip()[:60]
            item_role = "corridor" if (item.get("camera_role") or default_role) == "corridor" else "classroom"
            sight_only = bool(item.get("sight_only")) or item_role == "corridor"
            if not _valid_descriptor(desc):
                slot_results[idx] = {"index": idx, "track_id": track_id, "ok": False, "error": "Yuz aniqlanmadi"}
                continue

            liveness = item.get("liveness")
            if not sight_only:
                live_ok, live_err = _verify_liveness(liveness, strict=strict)
                if not live_ok:
                    slot_results[idx] = {
                        "index": idx,
                        "track_id": track_id,
                        "ok": False,
                        "spoof": True,
                        "error": live_err,
                    }
                    continue

            distance_hint = bool(item.get("distance_hint"))
            match_queue.append((
                idx, track_id, desc, item_room, item_name, item_role, liveness, sight_only, distance_hint
            ))

        if match_queue:
            index = get_face_index(include_students=True, include_teachers=True)
            matches = index.match_many(
                [q[2] for q in match_queue],
                [q[8] for q in match_queue],
            )
        else:
            matches = []

        seen_students = {}
        seen_descriptors = {}
        for (idx, track_id, desc, item_room, item_name, item_role, liveness, sight_only, _distance_hint), (
            kind, obj, best_d, second_d, _limit
        ) in zip(match_queue, matches):
            if kind is None:
                resp = {"index": idx, "track_id": track_id, "ok": False, "error": "Tanilmadi"}
                if settings.DEBUG:
                    resp["debug"] = f"masofa={best_d:.2f}, ikkinchi={second_d:.2f}"
                slot_results[idx] = resp
                continue

            if kind == "teacher":
                if sight_only:
                    slot_results[idx] = {
                        "index": idx,
                        "track_id": track_id,
                        "ok": False,
                        "sight_only": True,
                        "error": "Talaba topilmadi",
                    }
                    continue
                teacher_redirect = None
                if not seen_students:
                    login(request, obj.user, backend="django.contrib.auth.backends.ModelBackend")
                    request.session.set_expiry(TEACHER_SESSION_SECONDS)
                    teacher_redirect = f"{reverse('profile')}?date={timezone.localdate():%Y-%m-%d}"
                slot_results[idx] = {
                    "index": idx,
                    "track_id": track_id,
                    "ok": True,
                    "teacher": True,
                    "name": obj.full_name,
                    **({"redirect": teacher_redirect} if teacher_redirect else {}),
                }
                continue

            seen_key = (obj.pk, item_name.casefold(), item_room.casefold(), item_role, sight_only)
            if seen_key in seen_students:
                if math.dist(desc, seen_descriptors[seen_key]) < DUPLICATE_FACE_DISTANCE:
                    prev = dict(seen_students[seen_key])
                    prev.update({"index": idx, "track_id": track_id})
                    slot_results[idx] = prev
                else:
                    slot_results[idx] = {
                        "index": idx,
                        "track_id": track_id,
                        "ok": False,
                        "error": "Tanilmadi",
                    }
                continue

            if sight_only:
                res = _handle_sight_only(
                    obj,
                    best_d,
                    liveness=liveness,
                    camera_name=item_name,
                    camera_room=item_room,
                    camera_role=item_role,
                )
                res.update({"index": idx, "track_id": track_id})
                seen_students[seen_key] = res
                seen_descriptors[seen_key] = desc
                slot_results[idx] = res
                continue

            res = mark_attendance(obj, camera_room=item_room)
            _maybe_adapt_face(obj, desc, best_d, second_d, res)
            mv = None
            if res.get("ok"):
                mv = update_student_presence(
                    obj,
                    camera_role="classroom",
                    camera_name=item_name,
                    camera_room=item_room,
                    allow_create=True,
                )
                if mv:
                    res["movement"] = mv
            sight_room = item_room or (mv.get("room", "") if mv else "")
            record_camera_sighting(obj, camera_name=item_name, camera_room=sight_room)
            res.update({"index": idx, "track_id": track_id, "student_id": obj.pk})
            seen_students[seen_key] = res
            seen_descriptors[seen_key] = desc
            slot_results[idx] = res

        payload = {"ok": True, "results": slot_results}
        if default_role == "classroom":
            payload["room_stats"] = get_room_presence_stats(room=default_room)
        return JsonResponse(payload)

    def _face_rate_limited(self, request):
        limit = getattr(settings, "FACE_RATE_LIMIT", FACE_RATE_LIMIT)
        window = getattr(settings, "FACE_RATE_WINDOW", FACE_RATE_WINDOW)
        key = f"face_rl:{_client_ip(request)}"
        cache.add(key, 0, window)
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, window)
            count = 1
        return count > limit

    def post(self, request, *args, **kwargs):
        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)

        pin = str(data.get("pin") or "").strip()
        if pin:
            return self.check_pin(request, pin)

        if self._face_rate_limited(request):
            return JsonResponse(
                {"ok": False, "error": "So'rovlar juda ko'p. Birozdan keyin urinib ko'ring."},
                status=429,
            )

        strict = bool(data.get("strict"))
        default_room = str(data.get("camera_room") or "").strip()[:50]
        default_name = str(data.get("camera_name") or "").strip()[:60]
        default_role = "corridor" if data.get("camera_role") == "corridor" else "classroom"
        if default_role == "classroom" and not default_room:
            cfg = KioskConfig.get_active()
            if cfg and cfg.active_room:
                default_room = cfg.active_room.strip()[:50]
                if cfg.camera_name and (not default_name or default_name in ("Kamera", "Kamera 1")):
                    default_name = cfg.camera_name.strip()[:60]
        items = data.get("items")
        if isinstance(items, list):
            return self.check_batch(
                request,
                items,
                strict=strict,
                default_room=default_room,
                default_name=default_name,
                default_role=default_role,
            )

        return self.check_face(
            request,
            data.get("descriptor"),
            liveness=data.get("liveness"),
            teacher_only=bool(data.get("teacher_only")),
            strict=strict,
            camera_room=default_room,
            camera_name=default_name,
            camera_role=default_role,
        )


# ---------- ustoz/admin uchun video davomat (kamera + video fayl) ----------

class VideoAttendanceView(StaffOrTeacherMixin, TemplateView):
    template_name = "davomat/video_attendance.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        is_admin = _is_admin_user(self.request.user)
        context["is_admin"] = is_admin
        context["groups"] = self.get_groups()
        context["group_id"] = self.get_group_id()
        context["today"] = timezone.localdate()
        context["rooms"] = _active_rooms() if is_admin else []
        context["active_room"] = KioskConfig.get_active_room() if is_admin else ""
        return context


class VideoAttendanceBatchView(StaffOrTeacherMixin, View):
    """Ustoz/admin kameradan yoki yuklangan videodan bir vaqtda 100+ talabani belgilaydi."""
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        try:
            data = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)

        items = data.get("items")
        if not isinstance(items, list) or not items:
            return JsonResponse({"ok": False, "error": "Yuzlar ro'yxati bo'sh"}, status=400)
        if len(items) > MAX_VIDEO_BATCH_FACES:
            items = items[:MAX_VIDEO_BATCH_FACES]

        source = data.get("source") if data.get("source") in ("camera", "video_file") else "camera"
        strict = bool(data.get("strict"))
        default_room = str(data.get("camera_room") or "").strip()[:50]
        default_name = str(data.get("camera_name") or "").strip()[:60]

        students_qs = self.get_students().filter(group__isnull=False)
        raw_gid = str(data.get("group_id") or "")
        if raw_gid.isdigit():
            if not self.get_groups().filter(pk=int(raw_gid)).exists():
                return JsonResponse({"ok": False, "error": "Guruhga ruxsat yo'q"}, status=403)
            students_qs = students_qs.filter(group_id=int(raw_gid))

        index = get_face_index(students_qs=students_qs, include_teachers=False)
        if index.sample_count == 0:
            return JsonResponse({
                "ok": False,
                "error": "Yuzi kiritilgan talabalar topilmadi (avval guruh va talaba yuzini kiriting).",
            })

        slot_results = {}
        match_queue = []
        seen_students = {}
        seen_descriptors = {}
        summary = {
            "matched": 0, "marked_new": 0, "already": 0,
            "wrong_room": 0, "spoof": 0, "unknown": 0, "failed": 0,
        }

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            track_id = item.get("track_id")
            desc = item.get("descriptor")
            item_room = str(item.get("camera_room") or default_room or "").strip()[:50]
            item_name = str(item.get("camera_name") or default_name or "").strip()[:60]
            sight_only = bool(item.get("sight_only")) and source == "camera"
            if not _valid_descriptor(desc):
                summary["unknown"] += 1
                slot_results[idx] = {"index": idx, "track_id": track_id, "ok": False, "error": "Yuz noto'g'ri"}
                continue

            liveness = item.get("liveness")
            if source == "camera" and not sight_only:
                live_ok, live_err = _verify_liveness(liveness, strict=strict)
                if not live_ok:
                    summary["spoof"] += 1
                    slot_results[idx] = {
                        "index": idx, "track_id": track_id, "ok": False, "spoof": True, "error": live_err
                    }
                    continue
            elif source != "camera":
                frames = liveness.get("frames", 0) if isinstance(liveness, dict) else 0
                if not isinstance(frames, int) or isinstance(frames, bool) or frames < 2:
                    summary["unknown"] += 1
                    slot_results[idx] = {
                        "index": idx, "track_id": track_id, "ok": False,
                        "error": "Videoda yuz kamida 2 kadrda ko'rinishi kerak",
                    }
                    continue

            distance_hint = bool(item.get("distance_hint"))
            match_queue.append((
                idx, track_id, desc, item_room, item_name, liveness, sight_only, distance_hint
            ))

        matches = index.match_many(
            [q[2] for q in match_queue],
            [q[7] for q in match_queue],
        ) if match_queue else []
        for (idx, track_id, desc, item_room, item_name, liveness, sight_only, _distance_hint), (
            kind, obj, best_d, second_d, _limit
        ) in zip(match_queue, matches):
            if kind != "student":
                summary["unknown"] += 1
                slot_results[idx] = {"index": idx, "track_id": track_id, "ok": False, "error": "Tanilmadi"}
                continue

            seen_key = (obj.pk, item_name.casefold(), item_room.casefold(), sight_only)
            if seen_key in seen_students:
                if math.dist(desc, seen_descriptors[seen_key]) < DUPLICATE_FACE_DISTANCE:
                    prev = dict(seen_students[seen_key])
                    prev.update({"index": idx, "track_id": track_id})
                    slot_results[idx] = prev
                else:
                    summary["unknown"] += 1
                    slot_results[idx] = {
                        "index": idx,
                        "track_id": track_id,
                        "ok": False,
                        "error": "Tanilmadi",
                    }
                continue

            if sight_only:
                res = _handle_sight_only(
                    obj, best_d, liveness=liveness, camera_name=item_name, camera_room=item_room
                )
                res.update({"index": idx, "track_id": track_id})
                seen_students[seen_key] = res
                seen_descriptors[seen_key] = desc
                if res.get("ok"):
                    summary["matched"] += 1
                    summary["already"] += 1
                elif res.get("spoof"):
                    summary["spoof"] += 1
                else:
                    summary["failed"] += 1
                slot_results[idx] = res
                continue

            summary["matched"] += 1

            res = mark_attendance(obj, camera_room=item_room)
            sight_cam = item_name or ("Video fayl" if source == "video_file" else "Video kamera")
            if source == "camera":
                _maybe_adapt_face(obj, desc, best_d, second_d, res)
            mv = None
            if res.get("ok"):
                mv = update_student_presence(
                    obj,
                    camera_role="classroom",
                    camera_name=sight_cam,
                    camera_room=item_room,
                    allow_create=True,
                )
                if mv:
                    res["movement"] = mv
            sight_room = item_room or (mv.get("room", "") if mv else "")
            record_camera_sighting(obj, camera_name=sight_cam, camera_room=sight_room)
            res.update({"index": idx, "track_id": track_id, "student_id": obj.pk})
            if sight_room:
                res["room"] = sight_room
            seen_students[seen_key] = res
            seen_descriptors[seen_key] = desc
            if res.get("ok"):
                if res.get("already"):
                    summary["already"] += 1
                else:
                    summary["marked_new"] += 1
            elif res.get("wrong_room"):
                summary["wrong_room"] += 1
            else:
                summary["failed"] += 1
            slot_results[idx] = res

        results = [slot_results[i] for i in sorted(slot_results)]
        return JsonResponse({"ok": True, "results": results, "summary": summary})


# ---------- yuz kiritish (admin/staff va ustoz o'z o'quvchisi uchun) ----------

class EnrollPageView(StaffOrTeacherMixin, TemplateView):
    template_name = "davomat/enroll.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["student"] = get_object_or_404(
            self.get_students(), pk=self.kwargs["student_id"]
        )
        return context


def _parse_enroll_payload(request):
    try:
        descriptor = json.loads(request.POST.get("descriptor", ""))
    except json.JSONDecodeError:
        descriptor = None
    if not _valid_descriptor(descriptor):
        return None, None
    try:
        raw_samples = json.loads(request.POST.get("descriptors", "[]"))
    except json.JSONDecodeError:
        raw_samples = []
    if not isinstance(raw_samples, list):
        raw_samples = []
    return descriptor, select_diverse_samples(raw_samples, baseline=descriptor)


class SaveFaceView(StaffOrTeacherMixin, View):
    http_method_names = ["post"]

    def post(self, request, student_id):
        student = get_object_or_404(self.get_students(), pk=student_id)

        descriptor, samples = _parse_enroll_payload(request)
        if descriptor is None:
            return JsonResponse({"ok": False, "error": "Yuz ma'lumoti noto'g'ri"}, status=400)

        photo = request.FILES.get("photo")
        if photo:
            if photo.size > MAX_PHOTO_SIZE:
                return JsonResponse({"ok": False, "error": "Rasm 5 MB dan katta"}, status=400)
            if not photo.content_type.startswith("image/") or not _is_real_image(photo):
                return JsonResponse({"ok": False, "error": "Faqat rasm yuklang"}, status=400)
            if student.photo:
                student.photo.delete(save=False)
            student.photo.save(f"student_{student.id}.jpg", photo, save=False)

        student.face = descriptor
        student.face_samples = samples
        student.face_updated_at = timezone.now()
        student.face_adapt_count = 0
        student.save(update_fields=["face", "face_samples", "photo", "face_updated_at", "face_adapt_count"])
        return JsonResponse({"ok": True})


def _teacher_target(request, teacher_id):
    """Ustoz faqat o'zining yuzini kirita oladi; admin/staff istalgan ustozniki."""
    if is_teacher(request.user):
        own = request.user.teacher_profile
        if own.pk != teacher_id:
            raise Http404
        return own
    return get_object_or_404(Teacher, pk=teacher_id)


class TeacherEnrollPageView(StaffOrTeacherMixin, TemplateView):
    template_name = "davomat/enroll_teacher.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["teacher"] = _teacher_target(self.request, self.kwargs["teacher_id"])
        return context


class SaveTeacherFaceView(StaffOrTeacherMixin, View):
    http_method_names = ["post"]

    def post(self, request, teacher_id):
        teacher = _teacher_target(request, teacher_id)
        descriptor, samples = _parse_enroll_payload(request)
        if descriptor is None:
            return JsonResponse({"ok": False, "error": "Yuz ma'lumoti noto'g'ri"}, status=400)
        teacher.face = descriptor
        teacher.face_samples = samples
        teacher.save(update_fields=["face", "face_samples"])
        return JsonResponse({"ok": True})


class FaceLoginPageView(TemplateView):
    """Ustoz yuzini kameraga tutib profiliga kiradi (so'rov /checkin/ ga ketadi)."""
    template_name = "davomat/face_login.html"


# ---------- ustoz profili: har kun alohida ----------

class TeacherProfileView(TeacherOnlyMixin, DayMixin, TemplateView):
    template_name = "davomat/profile.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher = self.request.user.teacher_profile
        groups = list(self.get_groups())
        today = timezone.localdate()

        # ustozning dars jadvali (faol semestrlar bo'yicha)
        schedule_qs = (
            DarsJadvali.objects.filter(semester__is_active=True)
            .filter(Q(teacher=teacher) | Q(teacher__isnull=True, group__teacher=teacher))
            .select_related("semester", "group")
        )
        context["schedule"] = schedule_qs.order_by("semester", "weekday", "start_time")

        # tanlangan kun (?date=), tanlanmasa bugun: shu kunga tushadigan darslar
        sched_day = self.get_day()
        day_qs = schedule_qs.for_day(sched_day)
        sched_group = self.get_group_id()
        if sched_group:
            day_qs = day_qs.filter(group_id=sched_group)

        def day_url(d):
            params = {"date": f"{d:%Y-%m-%d}"}
            if sched_group:
                params["group"] = sched_group
            return "?" + urlencode(params)

        context.update({
            "day_schedule": day_qs.order_by("start_time"),
            "sched_day": sched_day,
            "sched_weekday": dict(DarsJadvali.WEEKDAYS)[sched_day.weekday()],
            "sched_in_semester": Semestr.objects.filter(
                is_active=True, start_date__lte=sched_day, end_date__gte=sched_day
            ).exists(),
            "sched_prev": day_url(sched_day - timedelta(days=1)),
            "sched_next": day_url(sched_day + timedelta(days=1)),
            "sched_today": day_url(today),
        })

        context["semesters"] = Semestr.objects.filter(is_active=True)
        context["weekdays"] = DarsJadvali.WEEKDAYS
        context["turlar"] = DarsJadvali.TURLAR

        # get_group_id() faqat ustozning o'z guruhini qaytaradi
        students_qs = self.get_group_students()
        group_id = self.get_group_id()

        # Sana tanlanmasa kunlik ro'yxatlar umuman ko'rsatilmaydi
        if not self.get_one_day():
            context.update({
                "teacher": teacher,
                "groups": groups,
                "group_id": group_id,
                "blocks": [],
                "one_day": None,
                "next_limit": 0,
                "has_today": False,
                "has_more": False,
            })
            return context

        students = list(students_qs.select_related("group").order_by("full_name"))

        one_day = self.get_one_day()
        try:
            limit = min(max(int(self.request.GET.get("limit", 14)), 1), 120)
        except ValueError:
            limit = 14

        if one_day:
            days = [one_day]
        else:
            # davomat yozilgan kunlar (dars kunlari) + bugun
            lesson_days = (
                Attendance.objects.filter(student__in=students_qs)
                .values_list("date", flat=True)
                .distinct()
                .order_by("-date")[:limit]
            )
            days = sorted(set(lesson_days) | {today}, reverse=True)[:limit]

        records = (
            Attendance.objects.filter(date__in=days, student__in=students_qs)
            .select_related("student", "student__group", "lesson")
            .order_by("checked_at")
        )
        by_day = defaultdict(list)
        for a in records:
            by_day[a.date].append(a)

        lessons = self.get_lessons_for_days(days, teacher, group_id)
        lessons_by_day = defaultdict(list)
        for l in lessons:
            lessons_by_day[l.date].append(l)

        blocks = []
        for d in days:
            came = by_day.get(d, [])
            came_ids = {a.student_id for a in came}
            absent = [s for s in students if s.id not in came_ids]
            blocks.append({
                "date": d,
                "came": came,
                "absent": absent,
                "lessons": lessons_by_day.get(d, []),
            })

        context.update({
            "teacher": teacher,
            "groups": groups,
            "group_id": group_id,
            "blocks": blocks,
            "one_day": one_day,
            "next_limit": limit + 14,
            "has_today": today in days,
            "has_more": not one_day and len(days) >= limit,
        })
        return context

    @staticmethod
    def get_lessons_for_days(days, teacher, group_id):
        qs = Dars.objects.filter(date__in=days, group__teacher=teacher).select_related(
            "group", "teacher"
        )
        if group_id:
            qs = qs.filter(group_id=group_id)
        return qs

class TeacherSelfEditView(TeacherOnlyMixin, View):
    """Ustoz o'z ismi, telefoni va rasmini o'zgartiradi."""
    http_method_names = ["post"]

    def post(self, request):
        t = request.user.teacher_profile
        name = request.POST.get("full_name", "").strip()
        if name:
            t.full_name = name[:200]
        t.phone = request.POST.get("phone", t.phone).strip()[:20]
        photo = request.FILES.get("photo")
        if photo:
            if (
                photo.size <= MAX_PHOTO_SIZE
                and photo.content_type.startswith("image/")
                and _is_real_image(photo)
            ):
                t.photo = photo
            else:
                messages.error(request, "Rasm noto'g'ri yoki 5 MB dan katta.")
        t.save()
        messages.success(request, "Profil yangilandi.")
        return redirect("profile")


def _profile_url(lesson):
    return f"{reverse('profile')}?date={lesson.date:%Y-%m-%d}&group={lesson.group_id}"


class LessonSaveView(TeacherOnlyMixin, View):
    """Dars mavzusini yozish. Jadvaldagi paraga (vaqti bilan) bog'lanadi.
    Forma: lesson_id (mavjud dars) YOKI group_id + date."""
    http_method_names = ["post"]

    def post(self, request):
        teacher = request.user.teacher_profile
        topic = request.POST.get("topic", "").strip()
        lesson_id = request.POST.get("lesson_id", "")
        group_id = request.POST.get("group_id", "")
        raw_date = request.POST.get("date", "")
        try:
            day = parse_date(raw_date) if raw_date else timezone.localdate()
        except ValueError:
            day = None

        if not topic or not day or not (lesson_id.isdigit() or group_id.isdigit()):
            messages.error(request, "Guruh, sana va mavzuni to'g'ri to'ldiring.")
            return redirect("profile")

        if lesson_id.isdigit():
            lesson = get_object_or_404(Dars, pk=lesson_id, group__teacher=teacher)
        else:
            group = get_object_or_404(Guruh, pk=group_id, teacher=teacher)
            slot = pick_slot(group, day, timezone.now())
            if slot:
                lesson = get_or_create_lesson(slot, day)
            else:  # jadvalda yo'q kun: vaqtsiz dars
                lesson = (
                    Dars.objects.filter(group=group, date=day, start_time__isnull=True).first()
                    or Dars.objects.create(group=group, date=day, teacher=teacher)
                )

        lesson.topic = topic[:255]
        lesson.teacher = teacher
        lesson.save(update_fields=["topic", "teacher"])
        messages.success(request, "Dars mavzusi saqlandi.")
        # sana bilan qaytamiz, aks holda profil sahifasi bo'sh ko'rinadi
        return redirect(_profile_url(lesson))


def _opt_date(raw):
    """Ixtiyoriy YYYY-MM-DD sana matnini date ga o'giradi; bo'sh bo'lsa None, xato bo'lsa ValueError."""
    val = (raw or "").strip()
    if not val:
        return None
    d = parse_date(val)
    if d is None:
        raise ValueError
    return d


class ScheduleCreateView(TeacherOnlyMixin, View):
    """Ustoz o'z guruhi uchun haftalik dars jadvaliga qator qo'shadi."""
    http_method_names = ["post"]

    def post(self, request):
        teacher = request.user.teacher_profile
        p = request.POST
        try:
            slot = DarsJadvali(
                semester=get_object_or_404(Semestr, pk=int(p.get("semester", "")), is_active=True),
                group=get_object_or_404(Guruh, pk=int(p.get("group", "")), teacher=teacher),
                teacher=teacher,
                weekday=int(p.get("weekday", "")),
                start_time=parse_time(p.get("start_time", "")),
                end_time=parse_time(p.get("end_time", "")),
                valid_from=_opt_date(p.get("valid_from")),
                valid_until=_opt_date(p.get("valid_until")),
                subject=p.get("subject", "").strip()[:150],
                room=p.get("room", "").strip()[:50],
                tur=p.get("tur", "amaliy"),
            )
            if slot.weekday not in range(7) or slot.tur not in dict(DarsJadvali.TURLAR):
                raise ValueError
            if not (slot.start_time and slot.end_time):
                raise ValueError
            slot.full_clean()
            slot.save()
            messages.success(request, "Dars jadvalga qo'shildi.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        except (ValueError, TypeError):
            messages.error(request, "Semestr, guruh, hafta kuni va vaqtni to'g'ri to'ldiring.")
        return redirect("profile")


class ScheduleDeleteView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        teacher = request.user.teacher_profile
        slot = get_object_or_404(
            DarsJadvali.objects.filter(Q(teacher=teacher) | Q(group__teacher=teacher)), pk=pk
        )
        slot.delete()
        messages.success(request, "Jadvaldan o'chirildi.")
        return redirect("profile")


class LessonDeleteView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        lesson = get_object_or_404(Dars, pk=pk, group__teacher=request.user.teacher_profile)
        if lesson.finalized_at or lesson.attendances.exists():
            messages.error(request, "Davomat yozilgan yoki yakunlangan darsni o'chirib bo'lmaydi.")
        else:
            lesson.delete()
            messages.success(request, "Dars o'chirildi.")
        return redirect(_profile_url(lesson))


# ---------- ustoz o'z guruhlari va o'quvchilarini boshqaradi ----------

class GroupsView(TeacherOnlyMixin, TemplateView):
    template_name = "davomat/groups.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher = self.request.user.teacher_profile
        context["groups"] = teacher.groups.prefetch_related("students")
        # hech qaysi guruhga kirmagan (o'zi qo'shgan yoki admin qo'shgan) talabalar
        context["free_students"] = Student.objects.filter(
            is_active=True, group__isnull=True
        ).filter(
            Q(created_by=teacher) | Q(created_by__isnull=True)
        ).order_by("full_name")
        return context


class GroupCreateView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        teacher = request.user.teacher_profile
        name = request.POST.get("name", "").strip()[:100]
        if not name:
            messages.error(request, "Guruh nomini yozing.")
        elif teacher.groups.filter(name__iexact=name).exists():
            messages.error(request, "Bunday guruh sizda allaqachon bor.")
        else:
            Guruh.objects.create(name=name, teacher=teacher)
            messages.success(request, f"«{name}» guruhi yaratildi.")

        # profil sahifasidan yuborilgan bo'lsa, profilga qaytamiz
        if request.POST.get("next") == "profile":
            return redirect(f"{reverse('profile')}?date={timezone.localdate():%Y-%m-%d}")
        return redirect("groups")


class GroupRenameView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        teacher = request.user.teacher_profile
        group = get_object_or_404(Guruh, pk=pk, teacher=teacher)
        name = request.POST.get("name", "").strip()[:100]
        if not name:
            messages.error(request, "Guruh nomini yozing.")
        elif teacher.groups.filter(name__iexact=name).exclude(pk=group.pk).exists():
            messages.error(request, "Bunday guruh sizda allaqachon bor.")
        else:
            group.name = name
            group.save(update_fields=["name"])
            messages.success(request, "Guruh nomi o'zgartirildi.")
        return redirect("groups")


class GroupDeleteView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        group = get_object_or_404(Guruh, pk=pk, teacher=request.user.teacher_profile)
        if group.lessons.filter(finalized_at__isnull=False).exists():
            messages.error(request, "Dars tarixi (qotirilgan davomat) bor guruhni o'chirib bo'lmaydi.")
            return redirect("groups")
        name = group.name
        group.delete()  # o'quvchilar o'chmaydi (guruhsiz qoladi); guruh darslari o'chadi
        messages.success(request, f"«{name}» guruhi o'chirildi.")
        return redirect("groups")


class StudentCreateView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        teacher = request.user.teacher_profile
        full_name = request.POST.get("full_name", "").strip()[:200]
        group_id = request.POST.get("group_id", "")
        if not full_name or not group_id.isdigit():
            messages.error(request, "F.I.SH. va guruhni tanlang.")
            return redirect("groups")
        group = get_object_or_404(Guruh, pk=group_id, teacher=teacher)
        student = Student.objects.create(
            full_name=full_name, group=group, pin=generate_pin(), created_by=teacher
        )
        messages.success(request, f"{student.full_name} qo'shildi. PIN: {student.pin}")
        return redirect("enroll", student_id=student.id)  # darhol yuzini kiritish


class StudentUpdateView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        teacher = request.user.teacher_profile
        student = get_object_or_404(Student, pk=pk, group__teacher=teacher)
        full_name = request.POST.get("full_name", "").strip()[:200]
        group_id = request.POST.get("group_id", "")
        if full_name:
            student.full_name = full_name
        if group_id.isdigit():
            student.group = get_object_or_404(Guruh, pk=group_id, teacher=teacher)
        if request.POST.get("new_pin"):
            student.pin = generate_pin()
            messages.info(request, f"Yangi PIN: {student.pin}")
        student.save()
        messages.success(request, "O'quvchi ma'lumoti saqlandi.")
        return redirect("groups")


class StudentDeleteView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        student = get_object_or_404(Student, pk=pk, group__teacher=request.user.teacher_profile)
        name = student.full_name
        student.delete()  # davomat tarixi ham o'chadi
        messages.success(request, f"{name} o'chirildi.")
        return redirect("groups")


class StudentAssignView(TeacherOnlyMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        teacher = request.user.teacher_profile
        student_id = request.POST.get("student_id", "")
        group_id = request.POST.get("group_id", "")

        if not student_id.isdigit():
            return redirect("groups")
        student = get_object_or_404(
            Student.objects.select_related("group"), pk=student_id, is_active=True
        )

        # faqat o'z guruhidagi yoki o'zi/admin qo'shgan guruhsiz talabani o'tkazish mumkin
        if student.group_id and student.group.teacher_id != teacher.id:
            messages.error(request, "Bu talaba boshqa ustozning guruhida.")
            return redirect("groups")
        if not student.group_id and student.created_by_id and student.created_by_id != teacher.id:
            messages.error(request, "Bu talaba boshqa ustozga tegishli.")
            return redirect("groups")

        if group_id == "":
            student.group = None
        elif group_id.isdigit():
            student.group = get_object_or_404(Guruh, pk=group_id, teacher=teacher)
        else:
            return redirect("groups")

        student.save(update_fields=["group"])
        messages.success(request, f"{student.full_name} saqlandi.")
        return redirect("groups")


class ExcuseToggleView(TeacherOnlyMixin, View):
    """Ustoz o'z o'quvchisini shu kun uchun sababli deb belgilaydi / bekor qiladi."""
    http_method_names = ["post"]

    def post(self, request, pk):
        teacher = request.user.teacher_profile
        student = get_object_or_404(
            Student, pk=pk, is_active=True, group__teacher=teacher
        )
        day = parse_date(request.POST.get("date", "") or "") or timezone.localdate()

        if Attendance.objects.filter(student=student, date=day).exists():
            messages.error(request, f"{student.full_name} shu kuni davomatdan o'tgan.")
        else:
            obj, created = Sababli.objects.get_or_create(
                student=student, date=day, defaults={"marked_by": request.user}
            )
            if created:
                messages.success(request, f"{student.full_name} sababli deb belgilandi.")
            else:
                obj.delete()
                messages.info(
                    request, f"{student.full_name} uchun sababli belgisi olib tashlandi."
                )

        if request.POST.get("next") == "student_detail":
            return redirect(
                f"{reverse('student_detail', args=[student.pk])}?date={day:%Y-%m-%d}"
            )
        return redirect(
            f"{reverse('absent_list')}?date={day:%Y-%m-%d}&group={student.group_id}"
        )


class StudentDetailView(StaffOrTeacherMixin, DayMixin, TemplateView):
    """Bitta talabaning to'liq ma'lumotlari hamda kunlik, haftalik va semestrdagi davomati."""
    template_name = "davomat/student_detail.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student = get_object_or_404(
            self.get_students().select_related("group", "group__teacher", "created_by"),
            pk=self.kwargs["pk"],
        )
        day = self.get_day()
        semester_val = self.get_semester_param()
        semesters = self.get_semesters()

        weekday_names = dict(DarsJadvali.WEEKDAYS)
        group = student.group

        # ---- 1. Kunlik ma'lumot (tanlangan sana) ----
        daily_att = list(
            Attendance.objects.filter(student=student, date=day)
            .select_related("lesson", "lesson__schedule")
            .order_by("lesson__start_time", "checked_at")
        )
        daily_excused = Sababli.objects.filter(student=student, date=day).exists()
        daily_wrong_rooms = list(
            WrongRoomSighting.objects.filter(student=student, date=day)
            .select_related("lesson")
            .order_by("-seen_at")
        )
        daily_presence = list(
            StudentPresence.objects.filter(student=student, date=day)
            .select_related("lesson")
            .order_by("-id")
        )
        daily_movements = list(
            StudentMovementEvent.objects.filter(student=student, date=day)
            .order_by("-occurred_at", "-id")
        )
        daily_sightings = list(
            CameraSighting.objects.filter(student=student, date=day)
            .order_by("-seen_at")
        )
        daily_lessons = list(
            Dars.objects.filter(group=group, date=day)
            .select_related("schedule")
            .order_by("start_time", "id")
        ) if group else []
        daily_slots = list(
            DarsJadvali.objects.for_day(day).filter(group=group).order_by("start_time")
        ) if group else []
        daily_group_came = (
            Attendance.objects.filter(date=day, student__group=group).exists()
            if group else False
        )
        daily_held = bool(daily_slots) or daily_group_came or any(l.topic for l in daily_lessons)

        att_by_lesson = {a.lesson_id: a for a in daily_att if a.lesson_id}
        wr_by_lesson = {}
        for wr in daily_wrong_rooms:
            wr_by_lesson.setdefault(wr.lesson_id, wr)
        daily_lesson_rows = []
        for l in daily_lessons:
            att_l = att_by_lesson.get(l.pk)
            wr_l = wr_by_lesson.get(l.pk) or wr_by_lesson.get(None)
            if att_l:
                st_code, st_label = "came", "Keldi"
            elif daily_excused:
                st_code, st_label = "excused", "Sababli"
            elif wr_l:
                st_code, st_label = "wrong_room", "Boshqa xonada aniqlandi"
            else:
                st_code, st_label = "absent", "Kelmagan"
            sched = getattr(l, "schedule", None)
            daily_lesson_rows.append({
                "lesson": l,
                "time_range": _lesson_time_range(l),
                "subject": sched.subject.strip() if sched and sched.subject else "",
                "topic": l.topic,
                "att": att_l,
                "wrong_room": wr_l,
                "status": st_code,
                "status_label": st_label,
            })

        if daily_lesson_rows:
            came_lessons_n = sum(1 for r in daily_lesson_rows if r["status"] == "came")
            if came_lessons_n == len(daily_lesson_rows):
                daily_status = "came"
                daily_status_label = "Keldi"
            elif came_lessons_n > 0:
                daily_status = "partial"
                daily_status_label = f"Qisman ({came_lessons_n}/{len(daily_lesson_rows)} para)"
            elif daily_excused:
                daily_status = "excused"
                daily_status_label = "Sababli"
            elif daily_wrong_rooms:
                daily_status = "wrong_room"
                daily_status_label = "Boshqa xonada aniqlandi"
            else:
                daily_status = "absent"
                daily_status_label = "Kelmagan"
        elif daily_att:
            daily_status = "came"
            daily_status_label = "Keldi"
        elif daily_excused:
            daily_status = "excused"
            daily_status_label = "Sababli"
        elif daily_wrong_rooms:
            daily_status = "wrong_room"
            daily_status_label = "Boshqa xonada aniqlandi"
        elif daily_held:
            daily_status = "absent"
            daily_status_label = "Kelmagan"
        else:
            daily_status = "no_lesson"
            daily_status_label = "Dars bo'lmagan"

        # ---- 2. Haftalik davomat (tanlangan kun kirgan Du-Ya haftasi, har bir para alohida) ----
        monday = day - timedelta(days=day.weekday())
        week_days = [monday + timedelta(days=i) for i in range(7)]
        week_att_list = list(
            Attendance.objects.filter(student=student, date__in=week_days)
            .select_related("lesson")
            .order_by("lesson__start_time", "checked_at")
        )
        week_att_by_lesson = {a.lesson_id: a for a in week_att_list if a.lesson_id}
        week_nolesson_by_day = defaultdict(list)
        for a in week_att_list:
            if not a.lesson_id:
                week_nolesson_by_day[a.date].append(a)
        week_excused = set(
            Sababli.objects.filter(student=student, date__in=week_days)
            .values_list("date", flat=True)
        )
        week_held_lessons_by_day = defaultdict(list)
        week_nolesson_held_days = set(week_nolesson_by_day.keys())
        if group:
            week_all_lessons = list(
                Dars.objects.filter(group=group, date__in=week_days)
                .select_related("schedule")
                .order_by("date", "start_time", "id")
            )
            week_group_att_lids = set(
                Attendance.objects.filter(
                    date__in=week_days, student__group=group, lesson__isnull=False
                ).values_list("lesson_id", flat=True)
            )
            week_held_lids = _held_lesson_ids(
                week_all_lessons, week_group_att_lids | set(week_att_by_lesson.keys())
            )
            for l in week_all_lessons:
                if l.pk in week_held_lids:
                    week_held_lessons_by_day[l.date].append(l)
            week_nolesson_held_days |= set(
                Attendance.objects.filter(
                    date__in=week_days, student__group=group, lesson__isnull=True
                ).values_list("date", flat=True).distinct()
            )

        week_rows = []
        week_came_count = 0
        week_exc_count = 0
        week_abs_count = 0
        week_total_days = 0
        for d_ in week_days:
            day_lessons = week_held_lessons_by_day.get(d_, [])
            if day_lessons:
                for l in day_lessons:
                    a = week_att_by_lesson.get(l.pk)
                    if a:
                        st_code, st_label = "came", "Keldi"
                        week_came_count += 1
                    elif d_ in week_excused:
                        st_code, st_label = "excused", "Sababli"
                        week_exc_count += 1
                    else:
                        st_code, st_label = "absent", "Kelmagan"
                        week_abs_count += 1
                    week_total_days += 1
                    week_rows.append({
                        "date": d_,
                        "weekday": weekday_names.get(d_.weekday(), ""),
                        "time_range": _lesson_time_range(l),
                        "status": st_code,
                        "status_label": st_label,
                        "times": [_hhmm(a.checked_at)] if a else [],
                        "topics": [l.topic] if l.topic else [],
                        "is_selected": d_ == day,
                    })
            else:
                atts_d = week_nolesson_by_day.get(d_, [])
                is_held = d_ in week_nolesson_held_days
                if atts_d:
                    st_code, st_label = "came", "Keldi"
                    week_came_count += 1
                    week_total_days += 1
                elif d_ in week_excused:
                    st_code, st_label = "excused", "Sababli"
                    week_exc_count += 1
                    if is_held:
                        week_total_days += 1
                elif is_held:
                    st_code, st_label = "absent", "Kelmagan"
                    week_abs_count += 1
                    week_total_days += 1
                else:
                    st_code, st_label = "no_lesson", "-"
                week_rows.append({
                    "date": d_,
                    "weekday": weekday_names.get(d_.weekday(), ""),
                    "time_range": "-",
                    "status": st_code,
                    "status_label": st_label,
                    "times": [_hhmm(a.checked_at) for a in atts_d],
                    "topics": [],
                    "is_selected": d_ == day,
                })
        week_pct = round(week_came_count * 100 / week_total_days) if week_total_days else 0

        # ---- 3. Semestrdagi davomat (har bir para alohida) ----
        sem_start, sem_end, sem_name = self.resolve_semester(day)
        sem_att_list = list(
            Attendance.objects.filter(student=student, date__range=(sem_start, sem_end))
            .select_related("lesson")
            .order_by("lesson__start_time", "checked_at")
        )
        sem_lessons_attended = len(sem_att_list)
        sem_att_by_lesson = {a.lesson_id: a for a in sem_att_list if a.lesson_id}
        sem_nolesson_by_day = defaultdict(list)
        for a in sem_att_list:
            if not a.lesson_id:
                sem_nolesson_by_day[a.date].append(a)
        sem_excused = set(
            Sababli.objects.filter(student=student, date__range=(sem_start, sem_end))
            .values_list("date", flat=True)
        )
        sem_held_lessons_by_day = defaultdict(list)
        sem_nolesson_held_days = set(sem_nolesson_by_day.keys())
        if group:
            sem_all_lessons = list(
                Dars.objects.filter(group=group, date__range=(sem_start, sem_end))
                .select_related("schedule")
                .order_by("date", "start_time", "id")
            )
            sem_group_att_lids = set(
                Attendance.objects.filter(
                    date__range=(sem_start, sem_end), student__group=group, lesson__isnull=False
                ).values_list("lesson_id", flat=True)
            )
            sem_held_lids = _held_lesson_ids(
                sem_all_lessons, sem_group_att_lids | set(sem_att_by_lesson.keys())
            )
            for l in sem_all_lessons:
                if l.pk in sem_held_lids:
                    sem_held_lessons_by_day[l.date].append(l)
            sem_nolesson_held_days |= set(
                Attendance.objects.filter(
                    date__range=(sem_start, sem_end), student__group=group, lesson__isnull=True
                ).values_list("date", flat=True).distinct()
            )

        sem_wrong_by_lesson = defaultdict(list)
        sem_wrong_nolesson_by_day = defaultdict(list)
        sem_wrong_by_day = defaultdict(list)
        for wr in WrongRoomSighting.objects.filter(
            student=student, date__range=(sem_start, sem_end)
        ).order_by("seen_at"):
            sem_wrong_by_day[wr.date].append(wr)
            if wr.lesson_id:
                sem_wrong_by_lesson[wr.lesson_id].append(wr)
            else:
                sem_wrong_nolesson_by_day[wr.date].append(wr)

        sem_exits = 0
        sem_away_sec = 0
        for p in StudentPresence.objects.filter(
            student=student, date__range=(sem_start, sem_end)
        ):
            sem_exits += p.exit_count or 0
            sem_away_sec += p.away_seconds_total or 0

        sem_came_days = 0
        sem_exc_days = 0
        sem_abs_days = 0
        sem_total_days = 0
        sem_rows = []
        all_sem_dates = sorted(
            set(sem_held_lessons_by_day.keys()) | sem_nolesson_held_days | sem_excused,
            reverse=True,
        )
        for d_ in all_sem_dates:
            day_lessons = sem_held_lessons_by_day.get(d_, [])
            if day_lessons:
                for l in sorted(day_lessons, key=lambda x: (x.start_time or time.min, x.pk), reverse=True):
                    a = sem_att_by_lesson.get(l.pk)
                    if a:
                        st_code, st_label = "came", "Keldi"
                        sem_came_days += 1
                    elif d_ in sem_excused:
                        st_code, st_label = "excused", "Sababli"
                        sem_exc_days += 1
                    else:
                        st_code, st_label = "absent", "Kelmagan"
                        sem_abs_days += 1
                    sem_total_days += 1
                    sem_rows.append({
                        "date": d_,
                        "weekday": weekday_names.get(d_.weekday(), ""),
                        "time_range": _lesson_time_range(l),
                        "status": st_code,
                        "status_label": st_label,
                        "times": [_hhmm(a.checked_at)] if a else [],
                        "topics": [l.topic] if l.topic else [],
                        "wrong_rooms": sem_wrong_by_lesson.get(l.pk, []) or sem_wrong_nolesson_by_day.get(d_, []),
                    })
            else:
                atts_d = sem_nolesson_by_day.get(d_, [])
                is_held = d_ in sem_nolesson_held_days
                if atts_d:
                    st_code, st_label = "came", "Keldi"
                    sem_came_days += 1
                    sem_total_days += 1
                elif d_ in sem_excused:
                    st_code, st_label = "excused", "Sababli"
                    if is_held:
                        sem_exc_days += 1
                        sem_total_days += 1
                else:
                    st_code, st_label = "absent", "Kelmagan"
                    sem_abs_days += 1
                    sem_total_days += 1
                sem_rows.append({
                    "date": d_,
                    "weekday": weekday_names.get(d_.weekday(), ""),
                    "time_range": "-",
                    "status": st_code,
                    "status_label": st_label,
                    "times": [_hhmm(a.checked_at) for a in atts_d],
                    "topics": [],
                    "wrong_rooms": sem_wrong_by_day.get(d_, []),
                })
        sem_pct = round(sem_came_days * 100 / sem_total_days) if sem_total_days else 0

        context.update({
            "student": student,
            "day": day,
            "prev_day": day - timedelta(days=1),
            "next_day": day + timedelta(days=1),
            "prev_week_day": day - timedelta(days=7),
            "next_week_day": day + timedelta(days=7),
            "today": timezone.localdate(),
            "semesters": semesters,
            "semester_val": semester_val,
            "sem_name": sem_name,
            "sem_start": sem_start,
            "sem_end": sem_end,
            "daily_att": daily_att,
            "daily_excused": daily_excused,
            "daily_wrong_rooms": daily_wrong_rooms,
            "daily_presence": daily_presence,
            "daily_movements": daily_movements,
            "daily_sightings": daily_sightings,
            "daily_lessons": daily_lessons,
            "daily_lesson_rows": daily_lesson_rows,
            "daily_slots": daily_slots,
            "daily_status": daily_status,
            "daily_status_label": daily_status_label,
            "week_start": week_days[0],
            "week_end": week_days[-1],
            "week_rows": week_rows,
            "week_total_days": week_total_days,
            "week_came_count": week_came_count,
            "week_exc_count": week_exc_count,
            "week_abs_count": week_abs_count,
            "week_pct": week_pct,
            "sem_rows": sem_rows,
            "sem_total_days": sem_total_days,
            "sem_came_days": sem_came_days,
            "sem_exc_days": sem_exc_days,
            "sem_abs_days": sem_abs_days,
            "sem_pct": sem_pct,
            "sem_lessons_attended": sem_lessons_attended,
            "sem_wrong_room_count": sum(len(v) for v in sem_wrong_by_day.values()),
            "sem_exits": sem_exits,
            "sem_away_minutes": round(sem_away_sec / 60) if sem_away_sec else 0,
        })
        return context


# ---------- bitta kun: o'tganlar / o'tmaganlar / tablo ----------

class PresentListView(StaffOrTeacherMixin, DayMixin, TemplateView):
    template_name = "davomat/present.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = self.get_day()
        context["day"] = day
        context["groups"] = self.get_groups()
        context["group_id"] = self.get_group_id()
        context["semesters"] = self.get_semesters()
        context["semester_val"] = self.get_semester_param()
        lessons = list(self.get_lessons(day))
        selected_lesson = self.get_selected_lesson(day)
        lesson_id = selected_lesson.pk if selected_lesson else None
        context["lessons"] = lessons
        context["selected_lesson"] = selected_lesson
        context["lesson_id"] = lesson_id

        # guruh tanlanmasa hamma o'quvchilar, tanlansa faqat shu guruh
        students = self.get_group_students()
        if selected_lesson:
            students = students.filter(group_id=selected_lesson.group_id)

        came_qs = (
            Attendance.objects.filter(date=day, student__in=students)
            .select_related(
                "student", "student__group", "student__group__teacher",
                "student__created_by", "lesson", "lesson__schedule",
            )
            .order_by("lesson__start_time", "checked_at")
        )
        if selected_lesson:
            came_qs = came_qs.filter(lesson_id=selected_lesson.pk)
        came = list(came_qs)
        context["came"] = came

        summary_lessons = [selected_lesson] if selected_lesson else lessons
        lesson_rows = build_lesson_rows(summary_lessons, students, day)
        if not context["group_id"] and not selected_lesson:
            lesson_rows = [r for r in lesson_rows if r["came"] > 0]
        context["lesson_rows"] = lesson_rows

        if selected_lesson:
            groups_for_summary = self.get_groups().filter(pk=selected_lesson.group_id)
        elif context["group_id"]:
            groups_for_summary = self.get_groups().filter(pk=context["group_id"])
        else:
            groups_for_summary = self.get_groups()
        group_rows = build_daily_summary_rows(
            summary_lessons,
            groups_for_summary,
            students,
            day,
            include_unscheduled=not selected_lesson,
        )
        if not context["group_id"] and not selected_lesson:
            group_rows = [r for r in group_rows if r["came"] > 0]
        context["group_rows"] = group_rows

        by_lesson = defaultdict(list)
        for a in came:
            by_lesson[a.lesson_id].append(a)
        lesson_sections = []
        for l in summary_lessons:
            items = by_lesson.get(l.pk, [])
            if items or selected_lesson:
                sched = getattr(l, "schedule", None)
                lesson_sections.append({
                    "lesson": l,
                    "group": l.group,
                    "time_range": _lesson_time_range(l),
                    "subject": sched.subject.strip() if sched and sched.subject else "",
                    "tur": sched.get_tur_display() if sched and sched.tur else "",
                    "topic": l.topic,
                    "items": items,
                })
        if None in by_lesson:
            lesson_sections.append({
                "lesson": None,
                "group": None,
                "time_range": "-",
                "subject": "",
                "tur": "",
                "topic": "",
                "items": by_lesson[None],
            })
        context["lesson_sections"] = lesson_sections

        came_student_ids = {a.student_id for a in came}
        # sababli deb belgilanganlar (o'zi kelib o'tgan bo'lsa, ikki marta chiqmaydi)
        context["excused"] = (
            Sababli.objects.filter(date=day, student__in=students)
            .exclude(student_id__in=came_student_ids)
            .select_related("student", "student__group", "student__group__teacher")
            .order_by("student__full_name")
        )
        return context


class AbsentListView(StaffOrTeacherMixin, DayMixin, TemplateView):
    template_name = "davomat/absent.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = self.get_day()
        lessons = list(self.get_lessons(day))
        selected_lesson = self.get_selected_lesson(day)
        lesson_id = selected_lesson.pk if selected_lesson else None
        students = self.get_group_students()
        if selected_lesson:
            students = students.filter(group_id=selected_lesson.group_id)

        students_list = list(
            students.select_related("group", "group__teacher", "created_by")
        )
        students_by_group = defaultdict(list)
        for s in students_list:
            students_by_group[s.group_id].append(s)

        excused_ids = set(
            Sababli.objects.filter(date=day, student__in=students)
            .values_list("student_id", flat=True)
        )

        wr_qs = WrongRoomSighting.objects.filter(date=day, student__in=students)
        if selected_lesson:
            wr_qs = wr_qs.filter(Q(lesson_id=selected_lesson.pk) | Q(lesson__isnull=True))
        wr_by_student_lesson = {}
        wr_by_student_any = {}
        for w in wr_qs.order_by("seen_at"):
            wr_by_student_lesson[(w.student_id, w.lesson_id)] = w
            wr_by_student_any.setdefault(w.student_id, w)

        summary_lessons = [selected_lesson] if selected_lesson else lessons
        att_by_lesson = defaultdict(set)
        if summary_lessons:
            for lid, sid in Attendance.objects.filter(
                date=day, lesson_id__in=[l.pk for l in summary_lessons], student__in=students
            ).values_list("lesson_id", "student_id"):
                att_by_lesson[lid].add(sid)
        nolesson_came_ids = set(
            Attendance.objects.filter(
                date=day, lesson__isnull=True, student__in=students
            ).values_list("student_id", flat=True)
        ) if not selected_lesson else set()

        lesson_absent_sections = []
        absent_list = []
        absent_seen_ids = set()

        for l in summary_lessons:
            came_l = att_by_lesson.get(l.pk, set())
            grp_students = students_by_group.get(l.group_id, [])
            sec_rows = []
            for s in grp_students:
                if s.id in came_l:
                    continue
                wr = wr_by_student_lesson.get((s.id, l.pk)) or wr_by_student_lesson.get((s.id, None))
                sec_rows.append({"student": s, "wrong_room": wr})
                if s.id not in absent_seen_ids:
                    s.wrong_room = wr
                    absent_list.append(s)
                    absent_seen_ids.add(s.id)
            if sec_rows or selected_lesson or self.get_group_id():
                sched = getattr(l, "schedule", None)
                lesson_absent_sections.append({
                    "lesson": l,
                    "group": l.group,
                    "time_range": _lesson_time_range(l),
                    "subject": sched.subject.strip() if sched and sched.subject else "",
                    "tur": sched.get_tur_display() if sched and sched.tur else "",
                    "topic": l.topic,
                    "total": len(grp_students),
                    "excused_count": len({s.id for s in grp_students if s.id in excused_ids and s.id not in came_l}),
                    "absent_list": sec_rows,
                })

        if not selected_lesson:
            lesson_group_ids = {l.group_id for l in summary_lessons}
            unscheduled_rows = []
            unscheduled_students = [
                s for s in students_list if s.group_id not in lesson_group_ids
            ]
            for s in unscheduled_students:
                if s.id in nolesson_came_ids:
                    continue
                wr = wr_by_student_any.get(s.id)
                unscheduled_rows.append({"student": s, "wrong_room": wr})
                if s.id not in absent_seen_ids:
                    s.wrong_room = wr
                    absent_list.append(s)
                    absent_seen_ids.add(s.id)
            if unscheduled_rows:
                lesson_absent_sections.append({
                    "lesson": None,
                    "group": None,
                    "time_range": "-",
                    "subject": "",
                    "tur": "",
                    "topic": "",
                    "total": len(unscheduled_students),
                    "excused_count": len({
                        s.id for s in unscheduled_students
                        if s.id in excused_ids and s.id not in nolesson_came_ids
                    }),
                    "absent_list": unscheduled_rows,
                })

        context["day"] = day
        context["groups"] = self.get_groups()
        context["group_id"] = self.get_group_id()
        context["semesters"] = self.get_semesters()
        context["semester_val"] = self.get_semester_param()
        context["lessons"] = lessons
        context["selected_lesson"] = selected_lesson
        context["lesson_id"] = lesson_id

        lesson_rows = build_lesson_rows(summary_lessons, students, day)
        if not context["group_id"] and not selected_lesson:
            lesson_rows = [r for r in lesson_rows if r["absent"] > 0 or r["excused"] > 0]
        context["lesson_rows"] = lesson_rows

        if selected_lesson:
            groups_for_summary = self.get_groups().filter(pk=selected_lesson.group_id)
        elif context["group_id"]:
            groups_for_summary = self.get_groups().filter(pk=context["group_id"])
        else:
            groups_for_summary = self.get_groups()
        group_rows = build_daily_summary_rows(
            summary_lessons,
            groups_for_summary,
            students,
            day,
            include_unscheduled=not selected_lesson,
        )
        if not context["group_id"] and not selected_lesson:
            group_rows = [r for r in group_rows if r["absent"] > 0 or r["excused"] > 0]
        context["group_rows"] = group_rows
        context["group_total"] = len(students_list)
        context["excused_ids"] = excused_ids
        context["excused_count"] = len(excused_ids)
        context["absent"] = absent_list
        context["lesson_absent_sections"] = lesson_absent_sections
        context["absent_entries_count"] = sum(len(sec["absent_list"]) for sec in lesson_absent_sections)
        return context


class BoardView(StaffOrTeacherMixin, DayMixin, TemplateView):
    template_name = "davomat/board.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = self.get_day()
        lessons = list(self.get_lessons(day))
        selected_lesson = self.get_selected_lesson(day)
        lesson_id = selected_lesson.pk if selected_lesson else None
        students = self.get_group_students()
        if selected_lesson:
            students = students.filter(group_id=selected_lesson.group_id)
        came = (
            Attendance.objects.filter(date=day, student__in=students)
            .select_related(
                "student", "student__group", "student__group__teacher", "student__created_by"
            )
            .order_by("-checked_at")
        )
        if selected_lesson:
            came = came.filter(lesson_id=selected_lesson.pk)
        came_ids = came.values_list("student_id", flat=True)
        excused_ids = set(
            Sababli.objects.filter(date=day, student__in=students)
            .values_list("student_id", flat=True)
        )
        excused = (
            Sababli.objects.filter(date=day, student__in=students)
            .exclude(student_id__in=came_ids)
            .select_related("student", "student__group", "student__group__teacher")
            .order_by("student__full_name")
        )
        # absent = sababsiz o'tmaganlar (sabablilar alohida ro'yxatda)
        absent = (
            students.exclude(id__in=came_ids)
            .exclude(id__in=excused_ids)
            .select_related("group", "group__teacher", "created_by")
        )

        wrong_room_list = (
            WrongRoomSighting.objects.filter(date=day, student__in=students)
            .exclude(student_id__in=came_ids)
            .select_related("student", "student__group", "lesson")
            .order_by("-seen_at")
        )
        if selected_lesson:
            wrong_room_list = wrong_room_list.filter(
                Q(lesson_id=selected_lesson.pk) | Q(lesson__isnull=True)
            )
        presences_qs = StudentPresence.objects.filter(date=day, student__in=students)
        in_room_count = presences_qs.filter(status=StudentPresence.STATUS_IN).count()
        out_room_count = presences_qs.filter(status=StudentPresence.STATUS_OUT).count()
        movement_list = (
            StudentMovementEvent.objects.filter(
                date=day,
                student__in=students,
                event__in=[StudentMovementEvent.EVENT_LEFT, StudentMovementEvent.EVENT_RETURNED],
            )
            .select_related("student", "student__group", "lesson")
            .order_by("-occurred_at", "-id")[:50]
        )
        if selected_lesson:
            movement_list = (
                StudentMovementEvent.objects.filter(
                    date=day,
                    student__in=students,
                    event__in=[StudentMovementEvent.EVENT_LEFT, StudentMovementEvent.EVENT_RETURNED],
                )
                .filter(Q(lesson_id=selected_lesson.pk) | Q(lesson__isnull=True))
                .select_related("student", "student__group", "lesson")
                .order_by("-occurred_at", "-id")[:50]
            )

        summary_lessons = [selected_lesson] if selected_lesson else lessons
        if selected_lesson:
            groups_for_summary = self.get_groups().filter(pk=selected_lesson.group_id)
        elif self.get_group_id():
            groups_for_summary = self.get_groups().filter(pk=self.get_group_id())
        else:
            groups_for_summary = self.get_groups()
        group_rows = build_daily_summary_rows(
            summary_lessons,
            groups_for_summary,
            students,
            day,
            include_unscheduled=not selected_lesson,
        )

        if summary_lessons and not selected_lesson:
            came_count = sum(r["came"] for r in group_rows)
            excused_count = sum(r["excused"] for r in group_rows)
            absent_count = sum(r["absent"] for r in group_rows)
        else:
            came_count = came.count()
            excused_count = excused.count()
            absent_count = absent.count()

        context.update({
            "day": day,
            "is_today": day == timezone.localdate(),
            "groups": self.get_groups(),
            "group_id": self.get_group_id(),
            "semesters": self.get_semesters(),
            "semester_val": self.get_semester_param(),
            "group_rows": group_rows,
            "lessons": lessons,
            "selected_lesson": selected_lesson,
            "lesson_id": lesson_id,
            "came": came,
            "absent": absent,
            "excused": excused,
            "wrong_room_list": wrong_room_list,
            "in_room_count": in_room_count,
            "out_room_count": out_room_count,
            "movement_list": movement_list,
            "came_count": came_count,
            "excused_count": excused_count,
            "absent_count": absent_count,
        })
        return context


class StudentLocateView(StaffOrTeacherMixin, DayMixin, TemplateView):
    """Barcha kameralar orqali talabaning joriy va kunlik joylashuvini qidirish."""
    template_name = "davomat/locate.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = self.get_day()
        is_today = day == timezone.localdate()
        now = timezone.now()

        q = self.request.GET.get("q", "").strip()[:100]
        room_filter = self.request.GET.get("room", "").strip()[:50]
        raw_sid = self.request.GET.get("student", "").strip()

        scoped_students = self.get_students().select_related(
            "group", "group__teacher", "created_by"
        )
        students_qs = self.get_group_students().select_related(
            "group", "group__teacher", "created_by"
        )
        if q:
            students_qs = students_qs.filter(
                Q(full_name__icontains=q) | Q(pin__icontains=q)
            )

        day_sightings = CameraSighting.objects.filter(
            date=day, student__in=scoped_students
        )
        rooms = sorted({
            *_active_rooms(),
            *{
                r.strip()
                for r in day_sightings.exclude(room="").values_list("room", flat=True)
                if r.strip()
            },
        })

        sightings_qs = (
            CameraSighting.objects.filter(date=day, student__in=students_qs)
            .select_related("student", "student__group", "student__group__teacher")
            .order_by("-seen_at", "-id")
        )
        if room_filter:
            sightings_qs = sightings_qs.filter(room__iexact=room_filter)

        all_rows = list(sightings_qs[:1500])
        latest_by_student = {}
        sight_counts = defaultdict(int)
        active_cameras = set()
        for s in all_rows:
            sight_counts[s.student_id] += 1
            if s.camera_name or s.room:
                active_cameras.add((s.camera_name, s.room))
            if s.student_id not in latest_by_student:
                latest_by_student[s.student_id] = s

        came_ids = set(
            Attendance.objects.filter(
                date=day, student_id__in=latest_by_student.keys()
            ).values_list("student_id", flat=True)
        )
        presence_by_student = {
            p.student_id: p
            for p in StudentPresence.objects.filter(
                date=day, student_id__in=latest_by_student.keys()
            ).order_by("-last_in_seen_at")
        }
        wrong_room_by_student = {
            w.student_id: w
            for w in WrongRoomSighting.objects.filter(
                date=day, student_id__in=latest_by_student.keys()
            ).order_by("-seen_at")
        }
        slot_room_cache = {}
        latest_rows = []
        for s in latest_by_student.values():
            wrong_room_record = wrong_room_by_student.get(s.student_id)
            expected_room = ""
            if wrong_room_record:
                expected_room = wrong_room_record.expected_room
            elif is_today and s.student.group_id:
                gid = s.student.group_id
                if gid not in slot_room_cache:
                    slot = find_current_slot(s.student.group, now)
                    slot_room_cache[gid] = slot.room.strip() if slot and slot.room else ""
                expected_room = slot_room_cache[gid]
            wrong_room = bool(wrong_room_record) or bool(
                s.room and expected_room and s.room.casefold() != expected_room.casefold()
            )
            presence = presence_by_student.get(s.student_id)
            latest_rows.append({
                "sighting": s,
                "student": s.student,
                "count": sight_counts[s.student_id],
                "came_today": s.student_id in came_ids,
                "presence": presence,
                "expected_room": expected_room,
                "wrong_room": wrong_room,
                "display_room": s.room or (presence.room if presence else ""),
                "wrong_room_seen": (
                    wrong_room_record.seen_room if wrong_room_record else s.room
                ),
            })

        selected_student = None
        if raw_sid.isdigit():
            selected_student = scoped_students.filter(pk=int(raw_sid)).first()
        elif q:
            matched_list = list(students_qs[:2])
            if len(matched_list) == 1:
                selected_student = matched_list[0]
        elif len(latest_rows) == 1:
            selected_student = latest_rows[0]["student"]

        timeline = []
        movement_timeline = []
        if selected_student is not None:
            timeline = list(
                CameraSighting.objects.filter(date=day, student=selected_student)
                .order_by("-seen_at", "-id")[:100]
            )
            selected_presence = (
                StudentPresence.objects.filter(date=day, student=selected_student)
                .order_by("-last_in_seen_at")
                .first()
            )
            for sighting in timeline:
                sighting.display_room = sighting.room or (
                    selected_presence.room if selected_presence else ""
                )
            movement_timeline = list(
                StudentMovementEvent.objects.filter(date=day, student=selected_student)
                .order_by("-occurred_at", "-id")[:100]
            )

        context.update({
            "day": day,
            "is_today": is_today,
            "groups": self.get_groups(),
            "group_id": self.get_group_id(),
            "rooms": rooms,
            "room_filter": room_filter,
            "q": q,
            "latest_rows": latest_rows,
            "total_seen_students": len(latest_rows),
            "total_sightings": len(all_rows),
            "active_camera_count": len(active_cameras),
            "selected_student": selected_student,
            "timeline": timeline,
            "movement_timeline": movement_timeline,
        })
        return context


class ReportView(StaffOrTeacherMixin, View):
    # eski manzil buzilmasligi uchun yo'naltiradi
    def get(self, request, *args, **kwargs):
        if is_teacher(request.user):
            return redirect("profile")
        return redirect("present_list")


# ---------- PDF umumiy yordamchilar ----------

WEEKDAYS = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"]
_FONTS = None

# fonts/ papkasida Font-Regular.ttf va Font-Bold.ttf bo'lmasa, tizimdagi shriftlar qidiriladi
_SYSTEM_FONTS = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf",
     "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
]


def _pdf_fonts():
    """Shriftlarni bir marta ro'yxatdan o'tkazadi. Kirill va o'zbekcha belgilar (oʻ, gʻ)
    chiqishi uchun TTF shrift kerak; topilmasa Helvetica ishlatiladi."""
    global _FONTS
    if _FONTS:
        return _FONTS
    candidates = [(
        Path(settings.BASE_DIR) / "fonts" / "Font-Regular.ttf",
        Path(settings.BASE_DIR) / "fonts" / "Font-Bold.ttf",
    )] + [(Path(r), Path(b)) for r, b in _SYSTEM_FONTS]
    for regular, bold in candidates:
        if regular.exists() and bold.exists():
            pdfmetrics.registerFont(TTFont("AppFont", str(regular)))
            pdfmetrics.registerFont(TTFont("AppFont-Bold", str(bold)))
            _FONTS = ("AppFont", "AppFont-Bold")
            return _FONTS
    _FONTS = ("Helvetica", "Helvetica-Bold")
    return _FONTS


def _hhmm(dt):
    """Kelgan vaqt (datetime) -> mahalliy (Toshkent) soat:daqiqa."""
    return timezone.localtime(dt).strftime("%H:%M")


def _pdf_styles():
    font, font_bold = _pdf_fonts()
    return {
        "font": font,
        "bold": font_bold,
        "small": ParagraphStyle("small", fontName=font, fontSize=8, leading=10),
        "title": ParagraphStyle("title", fontName=font_bold, fontSize=14, leading=18),
        "info": ParagraphStyle("info", fontName=font, fontSize=10, leading=14),
    }


def _base_table_style(st):
    return [
        ("FONTNAME", (0, 0), (-1, -1), st["font"]),
        ("FONTNAME", (0, 0), (-1, 0), st["bold"]),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]


def _footer_row_style(st, last):
    return [
        ("FONTNAME", (0, last), (-1, last), st["bold"]),
        ("BACKGROUND", (0, last), (-1, last), colors.HexColor("#f2f2f2")),
    ]


def _pdf_response(title, filename, rows, styles, col_widths, info):
    """Jadvalni yig'ib, A4 landshaft PDF qaytaradi."""
    st = _pdf_styles()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm,
        title=title,
    )
    table = Table(rows, repeatRows=1, colWidths=col_widths, hAlign="LEFT")
    table.setStyle(TableStyle(styles))
    doc.build([
        Paragraph(escape(title), st["title"]),
        *[Paragraph(line, st["info"]) for line in info],
        Spacer(1, 6 * mm),
        table,
    ])
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class PdfBaseView(StaffOrTeacherMixin, DayMixin, View):
    """PDF'lar uchun umumiy: ruxsat doirasidagi o'quvchilar va guruh nomi."""

    def scope(self):
        students_qs = self.get_group_students()
        group_name = "Barcha guruhlar"
        gid = self.get_group_id()
        if gid:
            group = self.get_groups().filter(pk=gid).first()
            if group:
                group_name = group.name
        return students_qs, group_name


# ---------- kunlik PDF (o'tgan vaqti bilan) ----------

class DailyPdfView(PdfBaseView):
    """?date=YYYY-MM-DD (bo'lmasa bugun), ?group=<id>, ?lesson=<id>, ?status=present|absent, ?format=pdf|xlsx.
    Har bir o'quvchi: davomatdan o'tgan vaqti, dars vaqti, holati (Keldi / Sababli / Kelmagan)."""

    def get(self, request, *args, **kwargs):
        day = self.get_day()
        status_filter = request.GET.get("status", "").strip().lower()
        if status_filter not in ("present", "absent"):
            status_filter = ""
        fmt = request.GET.get("format", "pdf").strip().lower()

        students_qs, group_name = self.scope()
        selected_lesson = self.get_selected_lesson(day)
        lesson_tag = ""
        lesson_info = ""
        if selected_lesson:
            students_qs = students_qs.filter(group_id=selected_lesson.group_id)
            group_name = selected_lesson.group.name
            lesson_tag = (
                f"_{selected_lesson.start_time:%H%M}"
                if selected_lesson.start_time else f"_dars{selected_lesson.pk}"
            )
            lesson_info = _lesson_label(selected_lesson)

        students = list(
            students_qs.select_related("group", "group__teacher")
            .order_by("group__name", "full_name")
        )
        show_teachers = not is_teacher(request.user)

        if selected_lesson:
            lessons_by_group = {selected_lesson.group_id: [selected_lesson]}
        else:
            lessons_by_group = defaultdict(list)
            for l in self.get_lessons(day):
                lessons_by_group[l.group_id].append(l)

        att_by_student_lesson = {}
        unscheduled_atts = defaultdict(list)
        att_qs = Attendance.objects.filter(date=day, student__in=students_qs)
        if selected_lesson:
            att_qs = att_qs.filter(lesson_id=selected_lesson.pk)
        for a in att_qs.select_related("lesson").order_by("lesson__start_time", "checked_at"):
            if a.lesson_id:
                att_by_student_lesson[(a.student_id, a.lesson_id)] = a
            else:
                unscheduled_atts[a.student_id].append(a)
        excused = set(
            Sababli.objects.filter(date=day, student__in=students_qs)
            .values_list("student_id", flat=True)
        )

        # Guruh va darslar kesimida qatorlar (ketma-ket darslar alohida chiqadi)
        students_by_group = defaultdict(list)
        group_order = []
        for s in students:
            if s.group_id not in students_by_group:
                group_order.append(s.group_id)
            students_by_group[s.group_id].append(s)

        entries = []
        for gid in group_order:
            grp_students = students_by_group[gid]
            grp_lessons = lessons_by_group.get(gid, [])
            if grp_lessons:
                for l in grp_lessons:
                    for s in grp_students:
                        entries.append((s, l, att_by_student_lesson.get((s.id, l.pk))))
                if not selected_lesson:
                    for s in grp_students:
                        for a in unscheduled_atts.get(s.id, []):
                            entries.append((s, None, a))
            else:
                for s in grp_students:
                    items = unscheduled_atts.get(s.id, [])
                    if items:
                        for a in items:
                            entries.append((s, a.lesson, a))
                    else:
                        entries.append((s, None, None))

        if status_filter == "absent":
            return self._export_absent(
                day, group_name, entries, excused, students_qs,
                show_teachers, fmt, selected_lesson=selected_lesson,
                lesson_tag=lesson_tag, lesson_info=lesson_info,
            )

        st = _pdf_styles()
        header = ["T/r", "F.I.SH.", "Guruh"]
        if show_teachers:
            header.append("Ustoz")
        header += ["Dars vaqti", "O'tgan vaqti", "Holati"]
        last_col = len(header) - 1
        rows = [header]
        xlsx_rows = []
        styles = _base_table_style(st) + [("ALIGN", (last_col - 2, 0), (-1, -1), "CENTER")]

        n_came = n_exc = n_abs = 0
        row_num = 0
        for s, lesson, a in entries:
            if status_filter == "present" and a is None:
                continue
            row_num += 1
            teacher = s.group.teacher.full_name if s.group and s.group.teacher else "-"
            lead = [
                str(row_num),
                Paragraph(escape(s.full_name), st["small"]),
                Paragraph(escape(s.group.name) if s.group else "-", st["small"]),
            ]
            if show_teachers:
                lead.append(Paragraph(escape(teacher), st["small"]))

            xlsx_lead = [
                (row_num, 3, True),
                (s.full_name, 2, False),
                (s.group.name if s.group else "-", 3, False),
            ]
            if show_teachers:
                xlsx_lead.append((teacher, 2, False))

            if lesson and lesson.start_time and lesson.end_time:
                lesson_time = f"{lesson.start_time:%H:%M} - {lesson.end_time:%H:%M}"
            else:
                lesson_time = "-"

            if a is not None:
                n_came += 1
                checked = _hhmm(a.checked_at)
                rows.append(lead + [lesson_time, checked, "Keldi"])
                styles.append(("BACKGROUND", (last_col, len(rows) - 1), (last_col, len(rows) - 1),
                               colors.HexColor("#d9f2e0")))
                xlsx_rows.append(
                    xlsx_lead
                    + [(lesson_time, 3, False), (checked, 3, False), ("Keldi", 4, False)]
                )
            elif s.id in excused:
                n_exc += 1
                rows.append(lead + [lesson_time, "-", "Sababli"])
                styles.append(("BACKGROUND", (last_col, len(rows) - 1), (last_col, len(rows) - 1),
                               colors.HexColor("#fde7b0")))
                xlsx_rows.append(xlsx_lead + [(lesson_time, 3, False), ("-", 3, False), ("Sababli", 6, False)])
            else:
                n_abs += 1
                rows.append(lead + [lesson_time, "-", "Kelmagan"])
                styles.append(("TEXTCOLOR", (last_col, len(rows) - 1), (last_col, len(rows) - 1),
                               colors.HexColor("#b42318")))
                xlsx_rows.append(xlsx_lead + [(lesson_time, 3, False), ("-", 3, False), ("Kelmagan", 5, False)])

        is_present_only = status_filter == "present"
        file_prefix = "otganlar" if is_present_only else "kunlik_davomat"
        title = (
            f"Davomatdan o'tganlar {day:%d.%m.%Y}"
            if is_present_only else f"Kunlik davomat {day:%d.%m.%Y}"
        )

        if fmt == "xlsx":
            xlsx_widths = [6, 36, 20]
            if show_teachers:
                xlsx_widths.append(26)
            xlsx_widths += [16, 14, 14]
            return _xlsx_response(
                sheet_name=f"{'Otganlar' if is_present_only else 'Kunlik'} {day:%d.%m}",
                filename=f"{file_prefix}_{day:%Y-%m-%d}{lesson_tag}.xlsx",
                header=header,
                data_rows=xlsx_rows,
                col_widths=xlsx_widths,
            )

        widths = [10 * mm, 70 * mm, 36 * mm]
        if show_teachers:
            widths.append(50 * mm)
        widths += [32 * mm, 28 * mm, 28 * mm]

        info_line = (
            f"Sana: {day:%d.%m.%Y} &nbsp;|&nbsp; Guruh: {escape(group_name)} "
            f"&nbsp;|&nbsp; Yozuvlar: {row_num}"
        )
        if lesson_info:
            info_line += f" &nbsp;|&nbsp; Dars: {escape(lesson_info)}"
        info = [info_line]
        if not is_present_only:
            info.append(f"O'tgan: {n_came} &nbsp;|&nbsp; Sababli: {n_exc} &nbsp;|&nbsp; Kelmagan: {n_abs}")

        return _pdf_response(
            title=title,
            filename=f"{file_prefix}_{day:%Y-%m-%d}{lesson_tag}.pdf",
            rows=rows, styles=styles, col_widths=widths, info=info,
        )

    def _export_absent(
        self, day, group_name, entries, excused, students_qs,
        show_teachers, fmt, selected_lesson=None, lesson_tag="", lesson_info="",
    ):
        wr_by_student_lesson = {}
        wr_by_student_any = {}
        wr_qs = WrongRoomSighting.objects.filter(date=day, student__in=students_qs)
        if selected_lesson:
            wr_qs = wr_qs.filter(Q(lesson_id=selected_lesson.pk) | Q(lesson__isnull=True))
        for w in wr_qs.order_by("seen_at"):
            wr_by_student_lesson[(w.student_id, w.lesson_id)] = w
            wr_by_student_any.setdefault(w.student_id, w)

        st = _pdf_styles()
        header = ["T/r", "F.I.SH.", "Guruh"]
        if show_teachers:
            header.append("Ustoz")
        header += ["Dars vaqti", "Holati", "Izoh"]
        status_col = len(header) - 2
        rows = [header]
        xlsx_rows = []
        styles = _base_table_style(st) + [("ALIGN", (status_col - 1, 0), (status_col, -1), "CENTER")]

        n_exc = n_abs = row_num = 0
        for s, lesson, a in entries:
            if a is not None:
                continue
            row_num += 1
            teacher = s.group.teacher.full_name if s.group and s.group.teacher else "-"
            is_exc = s.id in excused
            if lesson:
                wr = wr_by_student_lesson.get((s.id, lesson.pk)) or wr_by_student_lesson.get((s.id, None))
            else:
                wr = wr_by_student_any.get(s.id)
            if lesson and lesson.start_time and lesson.end_time:
                lesson_time = f"{lesson.start_time:%H:%M} - {lesson.end_time:%H:%M}"
            else:
                lesson_time = "-"
            if is_exc:
                n_exc += 1
                status_text = "Sababli"
            else:
                n_abs += 1
                status_text = "Kelmagan"
            note = f"{wr.seen_room} xonada aniqlandi ({_hhmm(wr.seen_at)})" if wr else "-"

            row = [
                str(row_num),
                Paragraph(escape(s.full_name), st["small"]),
                Paragraph(escape(s.group.name) if s.group else "-", st["small"]),
            ]
            if show_teachers:
                row.append(Paragraph(escape(teacher), st["small"]))
            row += [lesson_time, status_text, Paragraph(escape(note), st["small"])]
            rows.append(row)

            r_idx = len(rows) - 1
            if is_exc:
                styles.append(("BACKGROUND", (status_col, r_idx), (status_col, r_idx), colors.HexColor("#fde7b0")))
            else:
                styles.append(("TEXTCOLOR", (status_col, r_idx), (status_col, r_idx), colors.HexColor("#b42318")))

            xrow = [
                (row_num, 3, True),
                (s.full_name, 2, False),
                (s.group.name if s.group else "-", 3, False),
            ]
            if show_teachers:
                xrow.append((teacher, 2, False))
            xrow += [
                (lesson_time, 3, False),
                (status_text, 6 if is_exc else 5, False),
                (note, 2, False),
            ]
            xlsx_rows.append(xrow)

        if fmt == "xlsx":
            xlsx_widths = [6, 36, 20]
            if show_teachers:
                xlsx_widths.append(26)
            xlsx_widths += [16, 16, 34]
            return _xlsx_response(
                sheet_name=f"Otmaganlar {day:%d.%m}",
                filename=f"otmaganlar_{day:%Y-%m-%d}{lesson_tag}.xlsx",
                header=header,
                data_rows=xlsx_rows,
                col_widths=xlsx_widths,
            )

        widths = [10 * mm, 66 * mm, 34 * mm]
        if show_teachers:
            widths.append(46 * mm)
        widths += [28 * mm, 26 * mm, 54 * mm]

        info_line = (
            f"Sana: {day:%d.%m.%Y} &nbsp;|&nbsp; Guruh: {escape(group_name)} "
            f"&nbsp;|&nbsp; Jami o'tmaganlar: {row_num}"
        )
        if lesson_info:
            info_line += f" &nbsp;|&nbsp; Dars: {escape(lesson_info)}"

        return _pdf_response(
            title=f"Davomatdan o'tmaganlar {day:%d.%m.%Y}",
            filename=f"otmaganlar_{day:%Y-%m-%d}{lesson_tag}.pdf",
            rows=rows,
            styles=styles,
            col_widths=widths,
            info=[
                info_line,
                f"Sababli: {n_exc} &nbsp;|&nbsp; Sababsiz kelmagan: {n_abs}",
            ],
        )


# ---------- haftalik PDF ----------

class WeeklyPdfView(PdfBaseView):
    """?date=YYYY-MM-DD (shu sana kirgan hafta), ?week=prev (o'tgan hafta), ?group=<id>.
    Har bir para alohida ko'rsatiladi; bir kunda ketma-ket darslar bo'lsa katakda har biri chiqadi."""

    def get(self, request, *args, **kwargs):
        day = self.get_day()
        if request.GET.get("week") == "prev":
            day = day - timedelta(days=7)
        monday = day - timedelta(days=day.weekday())
        week = [monday + timedelta(days=i) for i in range(7)]

        students_qs, group_name = self.scope()
        students = list(
            students_qs.select_related("group").order_by("group__name", "full_name")
        )
        group_of = {s.id: s.group_id for s in students}

        atts = list(
            Attendance.objects.filter(date__in=week, student__in=students_qs)
            .select_related("lesson")
            .order_by("lesson__start_time", "checked_at")
        )
        att_by_student_lesson = {}
        nolesson_att = {}
        att_lesson_ids = set()
        nolesson_held = set()
        for a in atts:
            if a.lesson_id:
                att_by_student_lesson[(a.student_id, a.lesson_id)] = a
                att_lesson_ids.add(a.lesson_id)
            else:
                nolesson_att.setdefault((a.student_id, a.date), a)
                nolesson_held.add((group_of.get(a.student_id), a.date))

        all_lessons = list(
            Dars.objects.filter(date__in=week, group__in=self.get_groups())
            .order_by("start_time", "id")
        )
        held_lids = _held_lesson_ids(all_lessons, att_lesson_ids)
        held_lessons = defaultdict(list)
        for l in all_lessons:
            if l.pk in held_lids:
                held_lessons[(l.group_id, l.date)].append(l)

        excused = set(
            Sababli.objects.filter(date__in=week, student__in=students_qs)
            .values_list("student_id", "date")
        )

        st = _pdf_styles()
        header = ["T/r", "F.I.SH.", "Guruh"] + [
            f"{WEEKDAYS[i]}\n{d:%d.%m}" for i, d in enumerate(week)
        ] + ["Jami"]
        rows = [header]
        styles = _base_table_style(st) + [("ALIGN", (3, 0), (-1, -1), "CENTER")]

        day_totals = [0] * 7
        for n, s in enumerate(students, start=1):
            row = [
                str(n),
                Paragraph(escape(s.full_name), st["small"]),
                Paragraph(escape(s.group.name) if s.group else "-", st["small"]),
            ]
            count = 0
            total_lessons = 0
            for i, d in enumerate(week):
                day_lessons = held_lessons.get((s.group_id, d), [])
                cell = (3 + i, n)
                if day_lessons:
                    lines = []
                    n_ok = 0
                    n_exc = 0
                    for l in day_lessons:
                        a = att_by_student_lesson.get((s.id, l.pk))
                        if a:
                            lines.append(_hhmm(a.checked_at))
                            n_ok += 1
                        elif (s.id, d) in excused:
                            lines.append("Sababli")
                            n_exc += 1
                        else:
                            lines.append("-")
                    row.append("\n".join(lines))
                    count += n_ok
                    day_totals[i] += n_ok
                    total_lessons += len(day_lessons)
                    if n_ok == len(day_lessons):
                        styles.append(("BACKGROUND", cell, cell, colors.HexColor("#d9f2e0")))
                    elif n_ok > 0:
                        styles.append(("BACKGROUND", cell, cell, colors.HexColor("#fff4c2")))
                    elif n_exc > 0:
                        styles.append(("BACKGROUND", cell, cell, colors.HexColor("#fde7b0")))
                        styles.append(("TEXTCOLOR", cell, cell, colors.HexColor("#8a5200")))
                    else:
                        styles.append(("TEXTCOLOR", cell, cell, colors.HexColor("#b42318")))
                else:
                    a = nolesson_att.get((s.id, d))
                    is_held = (s.group_id, d) in nolesson_held
                    if a:
                        row.append(_hhmm(a.checked_at))
                        count += 1
                        day_totals[i] += 1
                        total_lessons += 1
                        styles.append(("BACKGROUND", cell, cell, colors.HexColor("#d9f2e0")))
                    elif (s.id, d) in excused:
                        row.append("Sababli")
                        if is_held:
                            total_lessons += 1
                        styles.append(("BACKGROUND", cell, cell, colors.HexColor("#fde7b0")))
                        styles.append(("TEXTCOLOR", cell, cell, colors.HexColor("#8a5200")))
                    else:
                        row.append("-")
                        if is_held:
                            total_lessons += 1
                        styles.append(("TEXTCOLOR", cell, cell, colors.HexColor("#b42318")))
            row.append(f"{count}/{total_lessons}")
            rows.append(row)

        rows.append(["", "Kunlik jami o'tganlar", ""] + [str(x) for x in day_totals] + [""])
        styles += _footer_row_style(st, len(rows) - 1)

        return _pdf_response(
            title=f"Haftalik davomat {monday:%d.%m.%Y}",
            filename=f"haftalik_davomat_{monday:%Y-%m-%d}.pdf",
            rows=rows, styles=styles,
            col_widths=[10 * mm, 62 * mm, 32 * mm] + [20 * mm] * 7 + [16 * mm],
            info=[
                f"Hafta: {week[0]:%d.%m.%Y} - {week[-1]:%d.%m.%Y} &nbsp;|&nbsp; "
                f"Guruh: {escape(group_name)} &nbsp;|&nbsp; O'quvchilar: {len(students)}",
                '<font color="#12805c">Yashil</font> - barcha paraga kelgan &nbsp;|&nbsp; '
                '<font color="#8a7a00">Sariq</font> - qisman kelgan &nbsp;|&nbsp; '
                '<font color="#8a5200">To\'q sariq</font> - sababli &nbsp;|&nbsp; '
                '<font color="#b42318">-</font> - kelmagan (Jami: o\'tgan/darslar)',
            ],
        )


# ---------- semestr PDF ----------

def semester_range(day, sem=None):
    """(boshlanish, tugash, nom). Avval bazadagi Semestr (admin'da kiritilgan sanalar),
    topilmasa: 1-semestr 1-sentyabr - 31-yanvar, 2-semestr 1-fevral - 30-iyun.
    ?sem=1 yoki ?sem=2 bilan standart oraliqni qo'lda tanlash mumkin."""
    if sem not in (1, 2):
        db = (
            Semestr.objects.filter(start_date__lte=day, end_date__gte=day)
            .order_by("-is_active", "-start_date").first()
        )
        if db:
            return db.start_date, db.end_date, db.name
        sem = 1 if (day.month >= 9 or day.month == 1) else 2
    if sem == 1:
        year = day.year if day.month >= 9 else day.year - 1
        return date(year, 9, 1), date(year + 1, 1, 31), "1-semestr"
    year = day.year + 1 if day.month >= 9 else day.year
    return date(year, 2, 1), date(year, 6, 30), "2-semestr"


class SemesterPdfView(PdfBaseView):
    """?date=YYYY-MM-DD (shu sana kirgan semestr), ?semester=<id>|std:1|std:2, ?group=<id>"""

    def get(self, request, *args, **kwargs):
        day = self.get_day()
        start, end, sem_name = self.resolve_semester(day)

        students_qs, group_name = self.scope()
        students = list(
            students_qs.select_related("group").order_by("group__name", "full_name")
        )
        group_of = {s.id: s.group_id for s in students}

        # Har bir dars (para) alohida hisoblanadi; jadvalsiz davomatlar esa kuniga 1 birlik
        att_lessons = defaultdict(set)
        att_nolesson_days = defaultdict(set)
        att_lesson_ids = set()
        nolesson_held_days = defaultdict(set)
        lesson_date_map = {}

        for sid, lid, d, l_date in (
            Attendance.objects.filter(date__range=(start, end), student__in=students_qs)
            .values_list("student_id", "lesson_id", "date", "lesson__date")
        ):
            if lid is not None:
                att_lessons[sid].add(lid)
                att_lesson_ids.add(lid)
                lesson_date_map[lid] = l_date or d
            else:
                att_nolesson_days[sid].add(d)
                nolesson_held_days[group_of.get(sid)].add(d)

        all_lessons = list(
            Dars.objects.filter(date__range=(start, end), group__in=self.get_groups())
            .order_by("date", "start_time", "id")
        )
        held_lids = _held_lesson_ids(all_lessons, att_lesson_ids)
        held_lessons_by_group = defaultdict(dict)
        for l in all_lessons:
            if l.pk in held_lids:
                held_lessons_by_group[l.group_id][l.pk] = l.date
                lesson_date_map[l.pk] = l.date

        excused = defaultdict(set)
        for sid, d in Sababli.objects.filter(
            date__range=(start, end), student__in=students_qs
        ).values_list("student_id", "date"):
            excused[sid].add(d)

        st = _pdf_styles()
        header = ["T/r", "F.I.SH.", "Guruh", "Dars (para)", "O'tgan", "Sababli", "O'tmagan", "Foiz"]
        rows = [header]
        styles = _base_table_style(st) + [("ALIGN", (3, 0), (-1, -1), "CENTER")]

        tot = defaultdict(int)
        for n, s in enumerate(students, start=1):
            held_map = held_lessons_by_group.get(s.group_id, {})
            student_lids = att_lessons.get(s.id, set())
            all_lids = set(held_map.keys()) | student_lids
            lesson_dates = {lesson_date_map[lid] for lid in all_lids}

            student_nolesson = att_nolesson_days.get(s.id, set()) - lesson_dates
            held_nolesson = (nolesson_held_days.get(s.group_id, set()) | student_nolesson) - lesson_dates

            total_lessons = len(all_lids) + len(held_nolesson)
            n_came = len(student_lids) + len(student_nolesson)
            exc_dates = excused.get(s.id, set())
            n_exc = (
                sum(1 for lid in all_lids if lid not in student_lids and lesson_date_map[lid] in exc_dates)
                + sum(1 for d in held_nolesson if d not in student_nolesson and d in exc_dates)
            )
            n_abs = max(total_lessons - n_came - n_exc, 0)
            pct = round(n_came * 100 / total_lessons) if total_lessons else 0

            rows.append([
                str(n),
                Paragraph(escape(s.full_name), st["small"]),
                Paragraph(escape(s.group.name) if s.group else "-", st["small"]),
                str(total_lessons), str(n_came), str(n_exc), str(n_abs), f"{pct}%",
            ])
            bg = "#d9f2e0" if pct >= 80 else "#fff4c2" if pct >= 60 else "#ffd9b3"
            if total_lessons:
                styles.append(("BACKGROUND", (7, n), (7, n), colors.HexColor(bg)))
            if n_abs:
                styles.append(("TEXTCOLOR", (6, n), (6, n), colors.HexColor("#b42318")))
            tot["came"] += n_came
            tot["exc"] += n_exc
            tot["abs"] += n_abs

        rows.append(["", "Jami", "", "", str(tot["came"]), str(tot["exc"]), str(tot["abs"]), ""])
        styles += _footer_row_style(st, len(rows) - 1)

        return _pdf_response(
            title=f"{sem_name} davomati {start:%d.%m.%Y} - {end:%d.%m.%Y}",
            filename=f"semestr_davomat_{start:%Y-%m-%d}_{end:%Y-%m-%d}.pdf",
            rows=rows, styles=styles,
            col_widths=[10 * mm, 80 * mm, 40 * mm, 24 * mm, 24 * mm, 24 * mm, 26 * mm, 22 * mm],
            info=[
                f"Davr: {start:%d.%m.%Y} - {end:%d.%m.%Y} &nbsp;|&nbsp; "
                f"Guruh: {escape(group_name)} &nbsp;|&nbsp; O'quvchilar: {len(students)}",
                "Dars (para) - guruhda o'tilgan darslar soni (ketma-ket darslar alohida hisoblanadi). "
                '<font color="#12805c">Yashil</font> - 80% va undan yuqori &nbsp;|&nbsp; '
                '<font color="#8a7a00">Sariq</font> - 60-79% &nbsp;|&nbsp; '
                '<font color="#b45309">Shaftoli</font> - 60% dan past',
            ],
        )


def _safe_filename_part(name, default="guruh"):
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    return (slug[:40] or default).lower()


def _csv_cell(value):
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "@", "\t", "\r"):
        return "'" + text
    return text


_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_text(value):
    return escape(_XML_CTRL_RE.sub("", str(value if value is not None else "")))


def _col_letter(idx):
    out = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _xlsx_response(sheet_name, filename, header, data_rows, col_widths):
    """Tashqi kutubxonasiz to'liq formatlangan .xlsx jadval qaytaradi."""
    clean_sheet = re.sub(r"[\[\]:*?/\\]", "_", sheet_name or "Royxat").strip()[:31] or "Royxat"

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths)
    )

    rows_xml = []
    # Sarlavha qatori
    hdr_cells = []
    for c_idx, title in enumerate(header):
        ref = f"{_col_letter(c_idx)}1"
        hdr_cells.append(f'<c r="{ref}" t="inlineStr" s="1"><is><t>{_xml_text(title)}</t></is></c>')
    rows_xml.append(f'<row r="1" ht="22" customHeight="1">{"".join(hdr_cells)}</row>')

    # Ma'lumot qatorlari: har bir katak (value, style_id, is_num)
    for r_idx, row in enumerate(data_rows, start=2):
        cells = []
        for c_idx, cell in enumerate(row):
            val, style_id, is_num = cell
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if is_num:
                cells.append(f'<c r="{ref}" s="{style_id}"><v>{val}</v></c>')
            else:
                cells.append(
                    f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t>{_xml_text(val)}</t></is></c>'
                )
        rows_xml.append(f'<row r="{r_idx}" ht="19" customHeight="1">{"".join(cells)}</row>')

    last_ref = f"{_col_letter(len(header) - 1)}{max(1, len(data_rows) + 1)}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_ref}"/>'
        '<sheetViews><sheetView tabSelected="1" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        '</worksheet>'
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="5">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FF14532D"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFB42318"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FF8A5200"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="6">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF7"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFD9F2E0"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFDE2E2"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFFDE7B0"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FF999999"/></left>'
        '<right style="thin"><color rgb="FF999999"/></right>'
        '<top style="thin"><color rgb="FF999999"/></top>'
        '<bottom style="thin"><color rgb="FF999999"/></bottom>'
        '<diagonal/>'
        '</border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="7">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="3" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="4" fillId="5" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>'
        '</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>'
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )

    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_xml_text(clean_sheet)}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


class GroupRosterExportView(PdfBaseView):
    """Guruh ro'yxati, PIN kodlari va yuz kiritilganlik holatini PDF, Excel (.xlsx) yoki CSV da yuklab olish.
    ?group=<id> (ixtiyoriy, bo'lmasa barcha ruxsat etilgan guruhlar), ?format=pdf|xlsx|csv"""

    def get(self, request, *args, **kwargs):
        raw_gid = request.GET.get("group", "").strip()
        if raw_gid and self.get_group_id() is None:
            raise Http404

        students_qs, group_name = self.scope()
        students = list(
            students_qs.select_related("group", "group__teacher")
            .order_by("group__name", "full_name")
        )
        show_teachers = not is_teacher(request.user)
        fmt = request.GET.get("format", "pdf").strip().lower()
        file_base = f"guruh_royxati_{_safe_filename_part(group_name, 'barcha')}"

        if fmt == "xlsx":
            header = ["T/r", "F.I.SH.", "Guruh"]
            if show_teachers:
                header.append("Ustoz")
            header += ["PIN", "Yuz holati", "Yangilangan"]

            max_name = max([len(s.full_name or "") for s in students] + [12])
            max_group = max([len(s.group.name if s.group else "-") for s in students] + [10])
            widths = [6, min(46, max_name + 4), min(28, max_group + 4)]
            if show_teachers:
                max_teacher = max(
                    [len(s.group.teacher.full_name if s.group and s.group.teacher else "-") for s in students] + [12]
                )
                widths.append(min(32, max_teacher + 4))
            widths += [12, 16, 20]

            data_rows = []
            for n, s in enumerate(students, start=1):
                has_face = bool(s.face)
                updated = (
                    timezone.localtime(s.face_updated_at).strftime("%d.%m.%Y %H:%M")
                    if has_face and s.face_updated_at else "-"
                )
                row = [
                    (n, 3, True),
                    (s.full_name, 2, False),
                    (s.group.name if s.group else "-", 3, False),
                ]
                if show_teachers:
                    teacher = s.group.teacher.full_name if s.group and s.group.teacher else "-"
                    row.append((teacher, 2, False))
                row += [
                    (s.pin, 3, False),
                    ("Kiritilgan" if has_face else "Kiritilmagan", 4 if has_face else 5, False),
                    (updated, 3, False),
                ]
                data_rows.append(row)

            return _xlsx_response(
                sheet_name=group_name,
                filename=f"{file_base}.xlsx",
                header=header,
                data_rows=data_rows,
                col_widths=widths,
            )

        if fmt == "csv":
            buf = io.StringIO()
            buf.write("\ufeff")  # Excel uchun UTF-8 BOM
            writer = csv.writer(buf, delimiter=";")
            header = ["T/r", "F.I.SH.", "Guruh"]
            if show_teachers:
                header.append("Ustoz")
            header += ["PIN", "Yuz holati", "Yangilangan"]
            writer.writerow(header)

            for n, s in enumerate(students, start=1):
                has_face = bool(s.face)
                updated = (
                    timezone.localtime(s.face_updated_at).strftime("%d.%m.%Y %H:%M")
                    if has_face and s.face_updated_at else "-"
                )
                row = [
                    n,
                    _csv_cell(s.full_name),
                    _csv_cell(s.group.name if s.group else "-"),
                ]
                if show_teachers:
                    teacher = s.group.teacher.full_name if s.group and s.group.teacher else "-"
                    row.append(_csv_cell(teacher))
                row += [
                    _csv_cell(s.pin),
                    "Kiritilgan" if has_face else "Kiritilmagan",
                    updated,
                ]
                writer.writerow(row)

            response = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="{file_base}.csv"'
            return response

        st = _pdf_styles()
        header = ["T/r", "F.I.SH.", "Guruh"]
        if show_teachers:
            header.append("Ustoz")
        header += ["PIN", "Yuz holati", "Yangilangan"]
        face_col = len(header) - 2
        rows = [header]
        styles = _base_table_style(st) + [("ALIGN", (face_col - 1, 0), (-1, -1), "CENTER")]

        n_enrolled = 0
        n_missing = 0
        for n, s in enumerate(students, start=1):
            has_face = bool(s.face)
            if has_face:
                n_enrolled += 1
            else:
                n_missing += 1
            updated = (
                timezone.localtime(s.face_updated_at).strftime("%d.%m.%Y %H:%M")
                if has_face and s.face_updated_at else "-"
            )
            row = [
                str(n),
                Paragraph(escape(s.full_name), st["small"]),
                Paragraph(escape(s.group.name) if s.group else "-", st["small"]),
            ]
            if show_teachers:
                teacher = s.group.teacher.full_name if s.group and s.group.teacher else "-"
                row.append(Paragraph(escape(teacher), st["small"]))
            row += [
                s.pin,
                "Kiritilgan" if has_face else "Kiritilmagan",
                updated,
            ]
            rows.append(row)
            r_idx = len(rows) - 1
            if has_face:
                styles.append(("BACKGROUND", (face_col, r_idx), (face_col, r_idx), colors.HexColor("#d9f2e0")))
            else:
                styles.append(("BACKGROUND", (face_col, r_idx), (face_col, r_idx), colors.HexColor("#fde2e2")))
                styles.append(("TEXTCOLOR", (face_col, r_idx), (face_col, r_idx), colors.HexColor("#b42318")))

        widths = [10 * mm, 76 * mm, 38 * mm]
        if show_teachers:
            widths.append(48 * mm)
        widths += [24 * mm, 32 * mm, 34 * mm]

        return _pdf_response(
            title=f"Guruh ro'yxati: {group_name}",
            filename=f"{file_base}.pdf",
            rows=rows,
            styles=styles,
            col_widths=widths,
            info=[
                f"Guruh: {escape(group_name)} &nbsp;|&nbsp; Jami o'quvchilar: {len(students)}",
                f"Yuzi kiritilgan: {n_enrolled} &nbsp;|&nbsp; Yuzi kiritilmagan: {n_missing}",
            ],
        )


# ---------- Dars jadvali (aSc uslubida: Guruhlar va O'qituvchilar) ----------

class TimetableView(TemplateView):
    """Hamma uchun ochiq haftalik dars jadvali (guruhlar va o'qituvchilar kesimida)."""
    template_name = "davomat/timetable.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(resolve_timetable_selection(self.request))
        return ctx


class TimetablePdfView(View):
    """Tanlangan (yoki barcha) guruh/o'qituvchi jadvalini A4 albom PDF qilib yuklab beradi."""

    def get(self, request):
        ctx = resolve_timetable_selection(request)
        tab = ctx["tab"]
        sem_id = ctx["semester_id"]
        sem_label = ctx["semester_label"]
        export_all = request.GET.get("all") == "1"

        grids = []
        if tab == "teachers":
            if export_all:
                for t in ctx["teachers"]:
                    if t.pk in ctx["scheduled_teacher_ids"]:
                        grids.append(get_teacher_timetable(t, semester_id=sem_id, semester_label=sem_label))
                doc_title = "O'qituvchilar dars jadvali"
                raw_name = "jadval_oqituvchilar"
            elif ctx["selected_teacher"]:
                grids.append(get_teacher_timetable(ctx["selected_teacher"], semester_id=sem_id, semester_label=sem_label))
                doc_title = f"Dars jadvali — {ctx['selected_teacher'].full_name}"
                raw_name = f"jadval_{ctx['selected_teacher'].full_name}"
        else:
            if export_all:
                for g in ctx["groups"]:
                    if g.pk in ctx["scheduled_group_ids"]:
                        grids.append(get_group_timetable(g, semester_id=sem_id, semester_label=sem_label))
                doc_title = "Guruhlar dars jadvali"
                raw_name = "jadval_guruhlar"
            elif ctx["selected_group"]:
                grids.append(get_group_timetable(ctx["selected_group"], semester_id=sem_id, semester_label=sem_label))
                doc_title = f"Dars jadvali — {ctx['selected_group'].name}"
                raw_name = f"jadval_{ctx['selected_group'].name}"

        if not grids:
            raise Http404("Eksport qilish uchun dars jadvali topilmadi.")

        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_name).strip("_") or "dars_jadvali"
        pdf_bytes = build_timetable_pdf(grids, fonts=_pdf_fonts(), doc_title=doc_title)
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{safe_name}.pdf"'
        return response
