"""Davomat mantig'i: jadvaldan dars topish, davomat yozish, darsni yakunlash."""
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError
from django.db.models import Q
from django.utils import timezone

from .models import (
    Attendance, CameraSighting, Dars, DarsJadvali, Sababli, Student,
    StudentMovementEvent, StudentPresence, WrongRoomSighting,
)

# settings.py da o'zgartirish mumkin
EARLY_MINUTES = getattr(settings, "ATT_EARLY_MINUTES", 15)  # dars boshlanishidan oldin qabul
CLASSROOM_ABSENCE_TIMEOUT_SECONDS = getattr(settings, "CLASSROOM_ABSENCE_TIMEOUT_SECONDS", 60)
MIN_REENTRY_SECONDS = getattr(settings, "CLASSROOM_REENTRY_MIN_SECONDS", 4)


def _aware(day, t):
    return timezone.make_aware(datetime.combine(day, t))


def active_slots(group, day):
    """Guruhning shu kundagi jadval qatorlari (faol semestr va muddat ichida)."""
    return (
        DarsJadvali.objects.for_day(day)
        .filter(group=group)
        .select_related("group", "teacher")
        .order_by("start_time")
    )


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

    # Jadvali umuman kiritilmagan guruh: kuniga bir marta.
    # Agar guruhga faol semestrda jadval kiritilgan bo'lsa (hatto muddati tugagan bo'lsa ham),
    # jadvalsiz kunlik davomatga tushib qolmaydi.
    if not DarsJadvali.objects.filter(
        group=group,
        semester__is_active=True,
        semester__start_date__lte=day,
        semester__end_date__gte=day,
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
        return {"ok": False, "schedule_closed": True, "error": msg}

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


def _resolve_active_lesson_for_student(student, now):
    """Talabaning hozirgi darsini va kutilgan xonasini aniqlaydi -> (lesson, expected_room, is_open)."""
    group = student.group
    if group is None:
        return None, "", False
    day = timezone.localdate(now)
    has_schedule = DarsJadvali.objects.filter(
        group=group,
        semester__is_active=True,
        semester__start_date__lte=day,
        semester__end_date__gte=day,
    ).exists()
    if not has_schedule:
        return None, "", True
    slot = find_current_slot(group, now)
    if slot is None:
        return None, "", False
    return get_or_create_lesson(slot, day), _clean_room(slot.room), True


def _current_schedule_slots(day, now, room=""):
    """Hozirgi jadval oralig'idagi dars qatorlarini qaytaradi."""
    clean_room = _clean_room(room)
    slots = DarsJadvali.objects.for_day(day).select_related("group")
    if clean_room:
        slots = slots.filter(room__iexact=clean_room)

    current = []
    for slot in slots:
        opens = _aware(day, slot.start_time) - timedelta(minutes=EARLY_MINUTES)
        closes = _aware(day, slot.end_time)
        if opens <= now < closes:
            current.append(slot)
    return current


def _current_lesson_ids(day, now, room=""):
    """Hozirgi jadval oralig'idagi mavjud Dars yozuvlari IDlarini qaytaradi."""
    lesson_ids = []
    for slot in _current_schedule_slots(day, now, room):
        lesson_id = (
            Dars.objects.filter(
                group=slot.group,
                date=day,
                start_time=slot.start_time,
            )
            .values_list("pk", flat=True)
            .first()
        )
        if lesson_id:
            lesson_ids.append(lesson_id)
    return lesson_ids


def update_student_presence(
    student,
    camera_role="classroom",
    camera_name="",
    camera_room="",
    now=None,
    allow_create=True,
):
    """Sinf va koridor kameralari asosida talabaning chiqib-qaytish holatini yangilaydi."""
    now = now or timezone.now()
    day = timezone.localdate(now)
    role = "corridor" if camera_role == "corridor" else "classroom"
    cam_name = _clean_room(camera_name)[:60] or ("Koridor" if role == "corridor" else "Sinf kamerasi")
    cam_room = _clean_room(camera_room)[:50]

    lesson, expected_room, is_open = _resolve_active_lesson_for_student(student, now)
    if not is_open:
        return None

    qs = StudentPresence.objects.filter(student=student)
    if lesson is not None:
        presence = qs.filter(lesson=lesson).first()
    else:
        presence = qs.filter(date=day, lesson__isnull=True).first()

    if role == "corridor":
        if presence is None:
            return None
        if presence.status == StudentPresence.STATUS_IN:
            presence.status = StudentPresence.STATUS_OUT
            presence.last_out_at = now
            presence.exit_count += 1
            presence.save(update_fields=["status", "last_out_at", "exit_count"])
            StudentMovementEvent.objects.create(
                student=student,
                lesson=lesson,
                date=day,
                event=StudentMovementEvent.EVENT_LEFT,
                source=StudentMovementEvent.SOURCE_CORRIDOR,
                room=cam_room or presence.room,
                camera_name=cam_name,
                occurred_at=now,
            )
            return {
                "student_id": student.pk,
                "name": student.full_name,
                "status": StudentPresence.STATUS_OUT,
                "event": StudentMovementEvent.EVENT_LEFT,
                "source": StudentMovementEvent.SOURCE_CORRIDOR,
                "room": presence.room,
                "time": timezone.localtime(now).strftime("%H:%M"),
            }
        return {
            "student_id": student.pk,
            "name": student.full_name,
            "status": StudentPresence.STATUS_OUT,
            "event": None,
            "room": presence.room,
        }

    # Sinf kamerasi: boshqa xonada ko'rinsa "sinfda" deb belgilamaymiz
    if expected_room and cam_room and cam_room.casefold() != expected_room.casefold():
        return None

    room_label = (cam_room or expected_room)[:50]

    if presence is None:
        if not allow_create:
            return None
        try:
            presence = StudentPresence.objects.create(
                student=student,
                lesson=lesson,
                date=day,
                room=room_label,
                status=StudentPresence.STATUS_IN,
                last_in_seen_at=now,
            )
        except IntegrityError:
            presence = (
                qs.filter(lesson=lesson).first()
                if lesson is not None
                else qs.filter(date=day, lesson__isnull=True).first()
            )
            if presence is None:
                return None
        StudentMovementEvent.objects.create(
            student=student,
            lesson=lesson,
            date=day,
            event=StudentMovementEvent.EVENT_ENTERED,
            source=StudentMovementEvent.SOURCE_CLASSROOM,
            room=presence.room,
            camera_name=cam_name,
            occurred_at=now,
        )
        return {
            "student_id": student.pk,
            "name": student.full_name,
            "status": StudentPresence.STATUS_IN,
            "event": StudentMovementEvent.EVENT_ENTERED,
            "source": StudentMovementEvent.SOURCE_CLASSROOM,
            "room": presence.room,
            "time": timezone.localtime(now).strftime("%H:%M"),
        }

    if presence.status == StudentPresence.STATUS_IN:
        update_fields = []
        if (now - presence.last_in_seen_at).total_seconds() >= 5:
            presence.last_in_seen_at = now
            update_fields.append("last_in_seen_at")
        if not presence.room and room_label:
            presence.room = room_label
            update_fields.append("room")
        if update_fields:
            presence.save(update_fields=update_fields)
        return {
            "student_id": student.pk,
            "name": student.full_name,
            "status": StudentPresence.STATUS_IN,
            "event": None,
            "room": presence.room,
        }

    if presence.last_out_at and (now - presence.last_out_at).total_seconds() < MIN_REENTRY_SECONDS:
        return {
            "student_id": student.pk,
            "name": student.full_name,
            "status": StudentPresence.STATUS_OUT,
            "event": None,
            "room": presence.room,
        }

    away_secs = max(0, int((now - presence.last_out_at).total_seconds())) if presence.last_out_at else 0
    presence.status = StudentPresence.STATUS_IN
    presence.last_in_seen_at = now
    presence.away_seconds_total += away_secs
    update_fields = ["status", "last_in_seen_at", "away_seconds_total"]
    if not presence.room and room_label:
        presence.room = room_label
        update_fields.append("room")
    presence.save(update_fields=update_fields)

    StudentMovementEvent.objects.create(
        student=student,
        lesson=lesson,
        date=day,
        event=StudentMovementEvent.EVENT_RETURNED,
        source=StudentMovementEvent.SOURCE_CLASSROOM,
        room=presence.room,
        camera_name=cam_name,
        duration_seconds=away_secs,
        occurred_at=now,
    )
    return {
        "student_id": student.pk,
        "name": student.full_name,
        "status": StudentPresence.STATUS_IN,
        "event": StudentMovementEvent.EVENT_RETURNED,
        "source": StudentMovementEvent.SOURCE_CLASSROOM,
        "away_seconds": away_secs,
        "room": presence.room,
        "time": timezone.localtime(now).strftime("%H:%M"),
    }


def mark_stale_classroom_absences(room="", camera_name="", now=None, timeout_seconds=None):
    """Koridor kamerasi o'tkazib yuborsa, sinf kamerasida uzoq ko'rinmaganlarni Chiqdi deb belgilaydi."""
    now = now or timezone.now()
    day = timezone.localdate(now)
    timeout = CLASSROOM_ABSENCE_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    cutoff = now - timedelta(seconds=timeout)
    clean_room = _clean_room(room)
    cam_name = _clean_room(camera_name)[:60] or "Sinf kamerasi"

    lesson_ids = _current_lesson_ids(day, now, clean_room)
    if not lesson_ids:
        return []

    qs = (
        StudentPresence.objects.filter(
            date=day,
            status=StudentPresence.STATUS_IN,
            last_in_seen_at__lt=cutoff,
        )
        .filter(lesson_id__in=lesson_ids)
        .select_related("student", "lesson")
    )

    if clean_room:
        qs = qs.filter(room__iexact=clean_room)

    events = []
    for presence in qs:
        presence.status = StudentPresence.STATUS_OUT
        presence.last_out_at = now
        presence.exit_count += 1
        presence.save(update_fields=["status", "last_out_at", "exit_count"])
        ev = StudentMovementEvent.objects.create(
            student=presence.student,
            lesson=presence.lesson,
            date=day,
            event=StudentMovementEvent.EVENT_LEFT,
            source=StudentMovementEvent.SOURCE_TIMEOUT,
            room=presence.room,
            camera_name=cam_name,
            occurred_at=now,
        )
        events.append({
            "id": ev.pk,
            "student_id": presence.student_id,
            "name": presence.student.full_name,
            "event": ev.event,
            "source": ev.source,
            "room": presence.room,
            "time": timezone.localtime(now).strftime("%H:%M"),
        })
    return events


def get_room_presence_stats(room="", now=None):
    """Xonadagi joriy talabalar soni, tashqaridagilar va oxirgi chiqish-qaytishlarni qaytaradi."""
    now = now or timezone.now()
    day = timezone.localdate(now)
    clean_room = _clean_room(room)
    current_slots = _current_schedule_slots(day, now, clean_room)
    current_lesson_ids = _current_lesson_ids(day, now, clean_room)

    pres_qs = StudentPresence.objects.filter(
        date=day,
        lesson_id__in=current_lesson_ids,
    )
    if clean_room:
        pres_qs = pres_qs.filter(room__iexact=clean_room)

    in_room = pres_qs.filter(status=StudentPresence.STATUS_IN).count()
    out_count = pres_qs.filter(status=StudentPresence.STATUS_OUT).count()

    # Shu xonada hozir darsi bor guruh(lar)ning jami talabalari
    active_group_ids = set()
    for slot in current_slots:
        active_group_ids.add(slot.group_id)

    group_total = (
        Student.objects.filter(is_active=True, group_id__in=active_group_ids).count()
        if active_group_ids else 0
    )

    events_qs = (
        StudentMovementEvent.objects.filter(
            date=day,
            event__in=[StudentMovementEvent.EVENT_LEFT, StudentMovementEvent.EVENT_RETURNED],
        )
        .filter(lesson_id__in=current_lesson_ids)
        .select_related("student")
        .order_by("-occurred_at", "-id")
    )
    if clean_room:
        events_qs = events_qs.filter(room__iexact=clean_room)

    recent_events = [
        {
            "id": ev.pk,
            "student_id": ev.student_id,
            "name": ev.student.full_name,
            "event": ev.event,
            "source": ev.source,
            "room": ev.room,
            "duration_seconds": ev.duration_seconds,
            "time": timezone.localtime(ev.occurred_at).strftime("%H:%M"),
        }
        for ev in events_qs[:10]
    ]

    return {
        "room": clean_room,
        "in_room": in_room,
        "out": out_count,
        "marked": in_room + out_count,
        "group_total": group_total,
        "recent_events": recent_events,
        "schedule_closed": not current_lesson_ids,
    }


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