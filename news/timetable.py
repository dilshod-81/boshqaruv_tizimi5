"""Guruhlar va o'qituvchilar uchun aSc uslubidagi haftalik dars jadvali (web + PDF)."""

import io
import zlib
from collections import defaultdict
from datetime import date, time
from xml.sax.saxutils import escape

from django.db.models import Q
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import DarsJadvali, Guruh, Semestr
from users.models import Teacher

# Standart 1–8 paralar (rasmdagi jadval tuzilishi bilan bir xil)
STANDARD_PARAS = [
    (1, time(8, 30), time(9, 50)),
    (2, time(10, 0), time(11, 20)),
    (3, time(11, 30), time(12, 50)),
    (4, time(13, 30), time(14, 50)),
    (5, time(15, 0), time(16, 20)),
    (6, time(16, 30), time(17, 50)),
    (7, time(18, 0), time(19, 20)),
    (8, time(19, 30), time(20, 50)),
]

WEEKDAY_SHORT = {
    0: "Du",
    1: "Se",
    2: "Ch",
    3: "Pa",
    4: "Ju",
    5: "Sh",
    6: "Ya",
}

TUR_CODES = {
    "maruza": "M",
    "amaliy": "A",
    "lab": "L",
}

# Yuqori kontrastli pastel ranglar (fan nomi bo'yicha barqaror tanlanadi)
SUBJECT_PALETTE = [
    "#b89ce8",  # binafsha
    "#e4f7c5",  # och yashil
    "#e884b1",  # pushti
    "#aef5f9",  # havorang
    "#ffd8a8",  # shaftoli
    "#b5d8ff",  # ko'k
    "#b8f2d8",  # yalpiz
    "#ffb8b8",  # och qizil
    "#fff1a8",  # sariq
    "#c7ceea",  # nilufar
]


def subject_color_index(subject: str) -> int:
    """Fan nomidan doimiy (deterministic) palitra indeksini qaytaradi."""
    key = " ".join((subject or "").strip().lower().split())
    if not key:
        return -1
    return zlib.crc32(key.encode("utf-8")) % len(SUBJECT_PALETTE)


def subject_color(subject: str) -> str:
    """Fan nomidan doimiy (deterministic) pastel fon rangi qaytaradi."""
    idx = subject_color_index(subject)
    return SUBJECT_PALETTE[idx] if idx >= 0 else "#e5e7eb"


def _short_period(slot: DarsJadvali) -> str:
    """Qisman semestr darslari uchun ixcham muddat yozuvi."""
    if slot.valid_from and slot.valid_until:
        if slot.valid_from == slot.valid_until:
            return f"{slot.valid_from:%d.%m}"
        return f"{slot.valid_from:%d.%m}–{slot.valid_until:%d.%m}"
    if slot.valid_from:
        return f"{slot.valid_from:%d.%m} dan"
    if slot.valid_until:
        return f"{slot.valid_until:%d.%m} gacha"
    return ""


def _time_label(start: time, end: time) -> str:
    return f"{start.hour}:{start.minute:02d} - {end.hour}:{end.minute:02d}"


def _match_para_key(start: time, end: time, standard_keys):
    """Dars vaqtini 1–8 paralardan biriga moslaydi; mos kelmasa maxsus ustun kalitini qaytaradi."""
    exact = (start, end)
    if exact in standard_keys:
        return exact
    for s, e in standard_keys:
        if start == s:
            return (s, e)
    for s, e in standard_keys:
        if start < e and end > s:
            return (s, e)
    return exact


def _effective_teacher_name(slot: DarsJadvali) -> str:
    if slot.teacher_id and slot.teacher:
        return slot.teacher.full_name
    if slot.group_id and slot.group.teacher_id and slot.group.teacher:
        return slot.group.teacher.full_name
    return ""


def _build_card(slot: DarsJadvali, mode: str, footer_text: str) -> dict:
    tur_code = TUR_CODES.get(slot.tur, "")
    subj = (slot.subject or "").strip() or slot.get_tur_display()
    title = f"({tur_code}) {subj.upper()}" if tur_code else subj.upper()
    period = _short_period(slot)
    c_idx = subject_color_index(subj)
    return {
        "subject": subj,
        "title": title,
        "room": (slot.room or "").strip(),
        "period": period,
        "is_partial": bool(period),
        "footer": footer_text.upper() if mode == "group" else footer_text,
        "color": SUBJECT_PALETTE[c_idx] if c_idx >= 0 else "#e5e7eb",
        "color_class": f"tt-c{c_idx}" if c_idx >= 0 else "tt-c-default",
        "tur": slot.tur,
        "semester": slot.semester.name if slot.semester_id else "",
    }


def _group_shared_lectures(slots, mode: str):
    """O'qituvchi jadvalida bir xil vaqtdagi umumiy ma'ruzalarni bitta katakka birlashtiradi."""
    if mode != "teacher":
        return [
            _build_card(s, mode, _effective_teacher_name(s))
            for s in slots
        ]

    merged = []
    lecture_buckets = {}
    for s in slots:
        if s.tur == "maruza":
            key = (
                s.weekday,
                s.start_time,
                s.end_time,
                (s.subject or "").strip().lower(),
                (s.room or "").strip().lower(),
                s.valid_from,
                s.valid_until,
            )
            if key in lecture_buckets:
                group_name = s.group.name
                if group_name not in lecture_buckets[key]["groups"]:
                    lecture_buckets[key]["groups"].append(group_name)
                continue
            item = {"slot": s, "groups": [s.group.name]}
            lecture_buckets[key] = item
            merged.append(item)
        else:
            merged.append({"slot": s, "groups": [s.group.name]})

    return [
        _build_card(item["slot"], mode, ", ".join(item["groups"]))
        for item in merged
    ]


def build_timetable_grid(slots, title: str, mode: str, semester_label: str = "") -> dict:
    """Berilgan DarsJadvali yozuvlaridan haftalik jadval (setka) tuzadi."""
    slots = list(slots)
    standard_keys = [(s, e) for _, s, e in STANDARD_PARAS]

    # Ustunlar: avval 1–8 paralar, agar noan'anaviy vaqt bo'lsa oxiriga qo'shiladi
    columns = [
        {"num": num, "start": s, "end": e, "label": _time_label(s, e), "key": (s, e)}
        for num, s, e in STANDARD_PARAS
    ]
    col_keys = {c["key"] for c in columns}
    extra_keys = sorted({
        _match_para_key(sl.start_time, sl.end_time, standard_keys)
        for sl in slots
    } - col_keys)
    for idx, (s, e) in enumerate(extra_keys, start=len(columns) + 1):
        columns.append({
            "num": idx,
            "start": s,
            "end": e,
            "label": _time_label(s, e),
            "key": (s, e),
        })

    # Kataklarni (weekday, col_key) bo'yicha yig'ish
    by_cell = defaultdict(list)
    has_sunday = False
    for sl in slots:
        if sl.weekday == 6:
            has_sunday = True
        col_key = _match_para_key(sl.start_time, sl.end_time, standard_keys)
        by_cell[(sl.weekday, col_key)].append(sl)

    weekdays = list(range(7 if has_sunday else 6))
    rows = []
    for wd in weekdays:
        cells = []
        for col in columns:
            raw_slots = sorted(
                by_cell.get((wd, col["key"]), []),
                key=lambda x: (x.valid_from or date.min, x.start_time, x.pk),
            )
            cards = _group_shared_lectures(raw_slots, mode)
            cells.append({"cards": cards})
        rows.append({
            "weekday": wd,
            "day_label": WEEKDAY_SHORT[wd],
            "cells": cells,
        })

    return {
        "title": title.upper() if mode == "teacher" else title,
        "mode": mode,
        "columns": columns,
        "rows": rows,
        "has_lessons": bool(slots),
        "lesson_count": len(slots),
        "valid_date": timezone.localdate(),
        "semester_label": semester_label,
    }


def get_active_semesters():
    return Semestr.objects.filter(is_active=True).order_by("-start_date")


def get_schedule_queryset(semester_id=None):
    qs = (
        DarsJadvali.objects.filter(semester__is_active=True)
        .select_related("semester", "group", "group__teacher", "teacher")
        .order_by("weekday", "start_time", "group__name")
    )
    if semester_id:
        qs = qs.filter(semester_id=semester_id)
    return qs


def get_group_timetable(group: Guruh, semester_id=None, semester_label: str = "") -> dict:
    slots = get_schedule_queryset(semester_id).filter(group=group)
    return build_timetable_grid(slots, title=group.name, mode="group", semester_label=semester_label)


def get_teacher_timetable(teacher: Teacher, semester_id=None, semester_label: str = "") -> dict:
    slots = get_schedule_queryset(semester_id).filter(
        Q(teacher=teacher) | Q(teacher__isnull=True, group__teacher=teacher)
    )
    return build_timetable_grid(slots, title=teacher.full_name, mode="teacher", semester_label=semester_label)


def _parse_pos_int(raw):
    try:
        val = int(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def resolve_timetable_selection(request) -> dict:
    """So'rov parametrlaridan tab, semestr, tanlangan guruh/o'qituvchi va jadval ma'lumotlarini tayyorlaydi."""
    tab = request.GET.get("tab", "groups").strip().lower()
    if tab not in ("groups", "teachers"):
        tab = "groups"

    semesters = list(get_active_semesters())
    sem_map = {s.pk: s for s in semesters}
    req_sem = _parse_pos_int(request.GET.get("semester"))
    selected_semester = sem_map.get(req_sem) if req_sem else None
    semester_id = selected_semester.pk if selected_semester else None
    semester_label = selected_semester.name if selected_semester else "Faol semestrlar"

    base_qs = get_schedule_queryset(semester_id)

    groups = list(Guruh.objects.order_by("name"))
    teachers = list(Teacher.objects.filter(is_active=True).order_by("full_name"))

    # Jadvali bor guruh/ustozlarni birinchi tanlov sifatida afzal ko'rish
    scheduled_group_ids = set(base_qs.values_list("group_id", flat=True).distinct())
    scheduled_teacher_ids = set(
        t_id for t_id in base_qs.values_list("teacher_id", flat=True).distinct() if t_id
    ) | set(
        t_id for t_id in base_qs.filter(teacher__isnull=True).values_list("group__teacher_id", flat=True).distinct() if t_id
    )

    group_map = {g.pk: g for g in groups}
    teacher_map = {t.pk: t for t in teachers}

    selected_group = group_map.get(_parse_pos_int(request.GET.get("group")))
    if selected_group is None and groups:
        selected_group = next((g for g in groups if g.pk in scheduled_group_ids), groups[0])

    selected_teacher = teacher_map.get(_parse_pos_int(request.GET.get("teacher")))
    if selected_teacher is None and teachers:
        own_teacher = getattr(request.user, "teacher_profile", None) if request.user.is_authenticated else None
        if own_teacher and own_teacher.pk in teacher_map:
            selected_teacher = teacher_map[own_teacher.pk]
        else:
            selected_teacher = next((t for t in teachers if t.pk in scheduled_teacher_ids), teachers[0])

    grid = None
    if tab == "groups" and selected_group is not None:
        grid = get_group_timetable(selected_group, semester_id=semester_id, semester_label=semester_label)
    elif tab == "teachers" and selected_teacher is not None:
        grid = get_teacher_timetable(selected_teacher, semester_id=semester_id, semester_label=semester_label)

    return {
        "tab": tab,
        "semesters": semesters,
        "selected_semester": selected_semester,
        "semester_id": semester_id,
        "semester_label": semester_label,
        "groups": groups,
        "teachers": teachers,
        "selected_group": selected_group,
        "selected_teacher": selected_teacher,
        "scheduled_group_ids": scheduled_group_ids,
        "scheduled_teacher_ids": scheduled_teacher_ids,
        "grid": grid,
    }


# ---------- PDF generatsiya (A4 albom / landscape) ----------

def _pdf_card_flowable(card: dict, mode: str, col_width: float, card_height: float, styles: dict):
    """Bitta dars katagini rangli ichki jadval sifatida yasaydi."""
    room = escape(card["room"])
    period = escape(card["period"])
    title = escape(card["title"])
    footer = escape(card["footer"])

    if mode == "teacher":
        top_left, top_right = period, room
    else:
        top_left, top_right = room, period

    if top_left and top_right:
        inner_w = max(10, col_width - 4)
        top_row = [
            Paragraph(f"<b>{top_left}</b>", styles["cell_meta_left"]),
            Paragraph(f"<b>{top_right}</b>", styles["cell_meta_right"]),
        ]
        top_table = Table([top_row], colWidths=[inner_w * 0.5, inner_w * 0.5])
        top_table.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        top_elem = top_table
    elif top_right:
        top_elem = Paragraph(f"<b>{top_right}</b>", styles["cell_meta_right"])
    else:
        top_elem = Paragraph(f"<b>{top_left or ' '}</b>", styles["cell_meta_left"])

    subj_style = styles["cell_subject_sm"] if len(card["title"]) > 36 else styles["cell_subject"]
    mid_elem = Paragraph(title, subj_style)
    bot_style = styles["cell_meta_left"] if mode == "teacher" else styles["cell_footer_center"]
    bot_elem = Paragraph(footer or " ", bot_style)

    # Kichik ichki jadval: yuqori (meta), o'rta (fan), pastki (ustoz / guruh)
    top_h = 4.2 * mm
    bot_h = 4.2 * mm
    mid_h = max(6 * mm, card_height - top_h - bot_h)
    inner = Table(
        [[top_elem], [mid_elem], [bot_elem]],
        colWidths=[col_width],
        rowHeights=[top_h, mid_h, bot_h],
    )
    inner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(card["color"])),
        ("VALIGN", (0, 0), (0, 0), "TOP"),
        ("VALIGN", (0, 1), (0, 1), "MIDDLE"),
        ("VALIGN", (0, 2), (0, 2), "BOTTOM"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    return inner


def _pdf_cell_content(cards: list, mode: str, col_width: float, row_height: float, styles: dict):
    if not cards:
        return ""
    if len(cards) == 1:
        c = cards[0]
        # Agar qisman muddatli dars bo'lsa (va bitta bo'lsa), yarmicha ixcham ko'rinadi
        if c["is_partial"]:
            h = row_height * 0.54
            spacer_h = row_height - h
            wrap = Table(
                [[_pdf_card_flowable(c, mode, col_width, h, styles)], [""]],
                colWidths=[col_width],
                rowHeights=[h, spacer_h],
            )
            wrap.setStyle(TableStyle([
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("LINEABOVE", (0, 1), (0, 1), 0.4, colors.HexColor("#444444")),
            ]))
            return wrap
        return _pdf_card_flowable(c, mode, col_width, row_height, styles)

    # Bir katakda bir nechta dars bo'lsa, teng bo'linadi
    each_h = row_height / len(cards)
    sub_rows = [[_pdf_card_flowable(c, mode, col_width, each_h, styles)] for c in cards]
    wrap = Table(sub_rows, colWidths=[col_width], rowHeights=[each_h] * len(cards))
    style_cmds = [
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]
    for idx in range(1, len(cards)):
        style_cmds.append(("LINEABOVE", (0, idx), (0, idx), 0.5, colors.HexColor("#333333")))
    wrap.setStyle(TableStyle(style_cmds))
    return wrap


def build_timetable_pdf(grids: list, fonts: tuple, doc_title: str) -> bytes:
    """Bir yoki bir nechta jadval (har biri alohida sahifada) uchun A4 albom PDF bytes qaytaradi."""
    font, font_bold = fonts
    styles = {
        "header_title": ParagraphStyle(
            "tt_title", fontName=font_bold, fontSize=20, leading=24, alignment=TA_CENTER,
        ),
        "col_num": ParagraphStyle(
            "tt_col_num", fontName=font, fontSize=12, leading=14, alignment=TA_CENTER,
        ),
        "col_time": ParagraphStyle(
            "tt_col_time", fontName=font, fontSize=7.2, leading=9, alignment=TA_CENTER,
        ),
        "day": ParagraphStyle(
            "tt_day", fontName=font, fontSize=13, leading=16, alignment=TA_CENTER,
        ),
        "cell_meta_left": ParagraphStyle(
            "tt_meta_l", fontName=font_bold, fontSize=6.2, leading=7.5, alignment=TA_LEFT,
        ),
        "cell_meta_right": ParagraphStyle(
            "tt_meta_r", fontName=font_bold, fontSize=6.2, leading=7.5, alignment=TA_RIGHT,
        ),
        "cell_subject": ParagraphStyle(
            "tt_subj", fontName=font_bold, fontSize=6.6, leading=8.0, alignment=TA_CENTER,
        ),
        "cell_subject_sm": ParagraphStyle(
            "tt_subj_sm", fontName=font_bold, fontSize=5.8, leading=6.8, alignment=TA_CENTER,
        ),
        "cell_footer_center": ParagraphStyle(
            "tt_foot_c", fontName=font, fontSize=6.2, leading=7.4, alignment=TA_CENTER,
        ),
        "foot_left": ParagraphStyle(
            "tt_doc_l", fontName=font, fontSize=7.5, leading=9, alignment=TA_LEFT,
        ),
        "foot_right": ParagraphStyle(
            "tt_doc_r", fontName=font, fontSize=7.5, leading=9, alignment=TA_RIGHT,
        ),
    }

    buffer = io.BytesIO()
    page_w, page_h = landscape(A4)
    margin = 10 * mm
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=margin,
        rightMargin=margin,
        topMargin=9 * mm,
        bottomMargin=8 * mm,
        title=doc_title,
    )

    usable_w = page_w - 2 * margin
    day_col_w = 18 * mm

    story = []
    for idx, grid in enumerate(grids):
        if idx > 0:
            story.append(PageBreak())

        cols = grid["columns"]
        n_cols = len(cols)
        para_col_w = (usable_w - day_col_w) / max(1, n_cols)
        col_widths = [day_col_w] + [para_col_w] * n_cols

        n_days = len(grid["rows"])
        header_h = 12 * mm
        # A4 albom balandligi (210mm) - chetlar (17mm) - sarlavha (12mm) - pastki qator (8mm) ≈ 173mm
        row_h = min(25 * mm, (page_h - 46 * mm - header_h) / max(1, n_days))

        header_row = [""] + [
            [
                Paragraph(str(c["num"]), styles["col_num"]),
                Paragraph(escape(c["label"]), styles["col_time"]),
            ]
            for c in cols
        ]

        table_rows = [header_row]
        for r in grid["rows"]:
            row_cells = [Paragraph(escape(r["day_label"]), styles["day"])]
            for cell in r["cells"]:
                row_cells.append(
                    _pdf_cell_content(cell["cards"], grid["mode"], para_col_w, row_h, styles)
                )
            table_rows.append(row_cells)

        grid_table = Table(
            table_rows,
            colWidths=col_widths,
            rowHeights=[header_h] + [row_h] * n_days,
            hAlign="CENTER",
        )
        grid_table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.7, colors.HexColor("#222222")),
            ("BOX", (0, 0), (-1, -1), 1.0, colors.HexColor("#111111")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (1, 0), (-1, 0), 2),
            ("BOTTOMPADDING", (1, 0), (-1, 0), 2),
        ]))

        footer_tbl = Table(
            [[
                Paragraph(f"Amal qilish sanasi: {grid['valid_date']:%d.%m.%Y}", styles["foot_left"]),
                Paragraph(escape(grid["semester_label"]), styles["foot_right"]),
            ]],
            colWidths=[usable_w * 0.5, usable_w * 0.5],
        )
        footer_tbl.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))

        story.append(Paragraph(escape(grid["title"]), styles["header_title"]))
        story.append(Spacer(1, 3 * mm))
        story.append(grid_table)
        story.append(footer_tbl)

    doc.build(story)
    return buffer.getvalue()
