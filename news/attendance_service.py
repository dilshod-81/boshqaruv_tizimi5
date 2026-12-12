"""Davomat mantig'i: jadvaldan dars topish, davomat yozish, darsni yakunlash."""
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Q
from django.utils import timezone

from .models import (
    Attendance, CameraSighting, Dars, DarsJadvali, Sababli, Student, WrongRoomSighting,
)

# settings.py da o'zgartirish mumkin
EARLY_MINUTES = getattr(settings, "ATT_EARLY_MINUTES", 15)  # dars boshlanishidan oldin qabul


def _aware(day, t):
    return timezone.make_aware(datetime.combine(day, t))


def active_slots(group, day):
    """Guruhning shu kundagi jadval qatorlari (faol semestr ichida)."""
    return DarsJadvali.objects.filter(
        group=group,
        weekday=day.weekday(),
        semester__is_active=True,
        semester__start_date__lte=day,
        semester__end_date__gte=day,
    ).select_related("group", "teacher").order_by("start_time")


def find_current_slot(group, now):
    """Hozir qabul ochiq bo'lgan jadval qatori (boshlanishidan EARLY_MINUTES oldin -> tugashigacha)."""
    day = timezone.localdate(now)
    for slot in active_slots(group, day):
        opens = _aware(day, slot.start_time) - timedelta(minutes=EARLY_MINUTES)
        closes = _aware(day, slot.end_time)
        if opens <= now < closes:
            return slot
    return None


def pick_slot(group, day, now):
    """Ustoz mavzu yozayotganda qaysi para ekanini aniqlash."""
    slots = list(active_slots(group, day))
    if not slots:
        return None
    if day == timezone.localdate(now):
        running = find_current_slot(group, now)
        if running:
            return running
        upcoming = [s for s in slots if _aware(day, s.start_time) > now]
        return upcoming[0] if upcoming else slots[-1]
    for s in slots:  # boshqa kun: mavzusi yo'q birinchi para
        if not Dars.objects.filter(
            group=group, date=day, start_time=s.start_time
        ).exclude(topic="").exists():
            return s
    return slots[0]


def get_or_create_lesson(slot, day):
    lesson, _ = Dars.objects.get_or_create(
        group=slot.group,
        date=day,
        start_time=slot.start_time,
        defaults={
            "schedule": slot,
            "teacher": slot.teacher or slot.group.teacher,
            "end_time": slot.end_time,
        },
    )
    return lesson


def _result(att, student, already, lesson=None):
    local = timezone.localtime(att.checked_at)
    if lesson and lesson.ends_at:
        end_ts = int(lesson.ends_at.timestamp() * 1000)
    else:
        end_ts = int(_aware(att.date, time(23, 59, 59)).timestamp() * 1000)
    return {
        "ok": True,
        "student_id": student.pk,
        "name": student.full_name,
        "already": already,
        "time": local.strftime("%H:%M"),
        "group": student.group.name if student.group else "",
        "lesson_id": lesson.pk if lesson else None,
        "lesson_start": lesson.start_time.strftime("%H:%M") if lesson and lesson.start_time else "",
        "lesson_end": lesson.end_time.strftime("%H:%M") if lesson and lesson.end_time else "",
        "lesson_end_ts": end_ts,
    }


def _get_or_create_attendance(student, day, lesson=None):
    try:
        if lesson is None:
            return Attendance.objects.get_or_create(student=student, date=day, lesson=None)
        return Attendance.objects.get_or_create(
            student=student, lesson=lesson, defaults={"date": day}
        )
    except IntegrityError:
        if lesson is None:
            return Attendance.objects.get(student=student, date=day, lesson=None), False
        return Attendance.objects.get(student=student, lesson=lesson), False


def _clean_room(room):
    return " ".join((room or "").split())


def record_camera_sighting(student, camera_name="", camera_room="", now=None):
    """Talabaning qaysi kamera va xonada ko'ringanini saqlaydi (60 soniyalik spam filtr bilan)."""
    now = now or timezone.now()
    day = timezone.localdate(now)
    cam_name = _clean_room(camera_name)[:60]
    cam_room = _clean_room(camera_room)[:50]
    if not cam_name and not cam_room:
        cam_name = "Kamera"

    latest = CameraSighting.objects.filter(student=student, date=day).order_by("-seen_at").first()
    if (
        latest is not None
        and latest.camera_name.casefold() == cam_name.casefold()
        and latest.room.casefold() == cam_room.casefold()
        and (now - latest.seen_at) <= timedelta(seconds=60)
    ):
        latest.seen_at = now
        latest.save(update_fields=["seen_at"])
        return latest

    return CameraSighting.objects.create(
        student=student,
        date=day,
        camera_name=cam_name,
        room=cam_room,
        seen_at=now,
    )


def mark_attendance(student, now=None, camera_room=""):
    """O'quvchi davomatini uning O'Z GURUHI darsiga yozadi. dict qaytaradi (ok / error)."""
    now = now or timezone.now()
    day = timezone.localdate(now)
    group = student.group

    if group is None:
        return {"ok": False, "error": "Talaba birorta guruhga biriktirilmagan"}

    # Jadvali umuman kiritilmagan guruh: kuniga bir marta
    if not DarsJadvali.objects.filter(
        group=group, semester__is_active=True,
        semester__start_date__lte=day, semester__end_date__gte=day,
    ).exists():
        att, created = _get_or_create_attendance(student, day, lesson=None)
        return _result(att, student, not created)

    slot = find_current_slot(group, now)
    if slot is None:
        times = ", ".join(
            f"{s.start_time:%H:%M}-{s.end_time:%H:%M}" for s in active_slots(group, day)
        )
        msg = (
            f"Hozir guruhingizning darsi yo'q. Bugungi dars: {times}"
            if times else "Bugun guruhingizda dars yo'q"
        )
        return {"ok": False, "error": msg}

    lesson = get_or_create_lesson(slot, day)
    cam_room = _clean_room(camera_room)
    slot_room = _clean_room(slot.room)

    # Xona nazorati: agar dars xonasi va kamera xonasi ko'rsatilgan bo'lsa va mos kelmasa
    if cam_room and slot_room and cam_room.casefold() != slot_room.casefold():
        # Agar talaba o'z xonasida allaqachon davomatdan o'tgan bo'lsa, qayta wrong_room yozmaymiz
        if Attendance.objects.filter(student=student, lesson=lesson).exists():
            att = Attendance.objects.get(student=student, lesson=lesson)
            return _result(att, student, True, lesson)

        try:
            WrongRoomSighting.objects.update_or_create(
                student=student,
                lesson=lesson,
                seen_room=cam_room[:50],
                defaults={"date": day, "expected_room": slot_room[:50]},
            )
        except IntegrityError:
            pass

        end_ts = int(_aware(day, slot.end_time).timestamp() * 1000)
        return {
            "ok": False,
            "wrong_room": True,
            "student_id": student.pk,
            "name": student.full_name,
            "group": group.name,
            "expected_room": slot_room,
            "seen_room": cam_room,
            "lesson_id": lesson.pk,
            "lesson_start": slot.start_time.strftime("%H:%M"),
            "lesson_end": slot.end_time.strftime("%H:%M"),
            "lesson_end_ts": end_ts,
            "time": timezone.localtime(now).strftime("%H:%M"),
            "error": f"Darsda yo'q ({slot_room}), {cam_room} xonada aniqlandi!",
        }

    att, created = _get_or_create_attendance(student, day, lesson=lesson)
    WrongRoomSighting.objects.filter(student=student, lesson=lesson).delete()
    return _result(att, student, not created, lesson)


def finalize_lesson(lesson, now=None):
    """Dars tugaganda davomatni qotiradi: kim keldi / kelmadi hisobotini saqlaydi."""
    if lesson.finalized_at:
        return
    now = now or timezone.now()
    students = list(Student.objects.filter(is_active=True, group=lesson.group))
    att = {a.student_id: a for a in lesson.attendances.all()}
    excused = set(
        Sababli.objects.filter(date=lesson.date, student__in=students)
        .values_list("student_id", flat=True)
    )
    absent_ids = [s.id for s in students if s.id not in att and s.id not in excused]
    lesson.summary = {
        "total": len(students),
        "came": len(att),
        "excused": sum(1 for s in students if s.id not in att and s.id in excused),
        "absent": len(absent_ids),
        "absent_ids": absent_ids,
    }
    lesson.finalized_at = now
    lesson.save(update_fields=["summary", "finalized_at"])


def finalize_due_lessons(now=None):
    """Vaqti o'tgan, hali yakunlanmagan darslarni yakunlaydi. Sahifalar ochilganda
    yoki `manage.py finalize_lessons` (cron) orqali chaqiriladi."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    due = Dars.objects.filter(finalized_at__isnull=True, end_time__isnull=False).filter(
        Q(date__lt=local.date()) | Q(date=local.date(), end_time__lte=local.time())
    ).select_related("group")
    n = 0
    for lesson in due:
        finalize_lesson(lesson, now)
        n += 1
    return n