"""15 slaydli investitsion taqdimot generatori (16:9 PDF + interaktiv HTML).

Ishga tushirish:
    .venv_win\\Scripts\\python.exe taqdimot/build_presentation.py
"""
from html import escape
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent
PDF_PATH = OUT_DIR / "taqdimot_15_slayd.pdf"
HTML_PATH = OUT_DIR / "taqdimot.html"

# 16:9 widescreen (PowerPoint 13.333 x 7.5 in = 960 x 540 pt)
W, H = 960.0, 540.0

FONT_REG = "PresentationReg"
FONT_BOLD = "PresentationBold"

# Rang palitrasi (Executive Dark Navy + Cyan/Emerald/Indigo)
BG_DARK = colors.HexColor("#09101E")
BG_CARD = colors.HexColor("#111B30")
BG_CARD_ALT = colors.HexColor("#15223D")
BORDER = colors.HexColor("#223457")
TEXT_MAIN = colors.HexColor("#F1F5F9")
TEXT_MUTED = colors.HexColor("#94A3B8")
TEXT_DIM = colors.HexColor("#64748B")
CYAN = colors.HexColor("#38BDF8")
EMERALD = colors.HexColor("#22C55E")
INDIGO = colors.HexColor("#818CF8")
AMBER = colors.HexColor("#F59E0B")
ROSE = colors.HexColor("#F43F5E")


def register_fonts():
    reg_path = ROOT / "fonts" / "Font-Regular.ttf"
    bold_path = ROOT / "fonts" / "Font-Bold.ttf"
    pdfmetrics.registerFont(TTFont(FONT_REG, str(reg_path)))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(bold_path)))


def st(size=11, bold=False, color=TEXT_MAIN, leading=None, align=TA_LEFT):
    return ParagraphStyle(
        name=f"s_{size}_{bold}_{align}",
        fontName=FONT_BOLD if bold else FONT_REG,
        fontSize=size,
        leading=leading or round(size * 1.38),
        textColor=color,
        alignment=align,
    )


def draw_para(c, text, x, y_top, width, style):
    """y_top (yuqoridan pastga qarab emas, PDF koordinatida yuqori chegara) bo'yicha matn chizadi."""
    p = Paragraph(text, style)
    _, h = p.wrap(width, 400)
    p.drawOn(c, x, y_top - h)
    return h


def draw_card(c, x, y, w, h, fill=BG_CARD, stroke=BORDER, radius=12, accent_top=None, accent_left=None):
    c.saveState()
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(1)
    c.roundRect(x, y, w, h, radius, stroke=1, fill=1)
    if accent_top:
        c.setFillColor(accent_top)
        c.roundRect(x, y + h - 4, w, 4, 2, stroke=0, fill=1)
    if accent_left:
        c.setFillColor(accent_left)
        c.roundRect(x, y + 8, 4, h - 16, 2, stroke=0, fill=1)
    c.restoreState()


def draw_pill(c, x, y_top, text, bg=colors.HexColor("#122B4A"), fg=CYAN):
    c.saveState()
    c.setFont(FONT_BOLD, 9)
    tw = c.stringWidth(text, FONT_BOLD, 9)
    pw = tw + 20
    ph = 20
    c.setFillColor(bg)
    c.setStrokeColor(fg)
    c.setLineWidth(0.7)
    c.roundRect(x, y_top - ph, pw, ph, 10, stroke=1, fill=1)
    c.setFillColor(fg)
    c.drawString(x + 10, y_top - 13.5, text)
    c.restoreState()
    return pw


def draw_bg(c, page_num, total_pages=15, section="", title="", subtitle=""):
    c.saveState()
    c.setFillColor(BG_DARK)
    c.rect(0, 0, W, H, stroke=0, fill=1)

    # Dekorativ yumshoq geometrik shakllar
    c.setFillColor(colors.HexColor("#0E1A33"))
    c.circle(W - 40, H - 30, 170, stroke=0, fill=1)
    c.setFillColor(colors.HexColor("#0D1B2E"))
    c.circle(50, 30, 130, stroke=0, fill=1)

    # Nozik yuqori va pastki chiziqlar
    c.setStrokeColor(colors.HexColor("#1B2B4B"))
    c.setLineWidth(0.8)
    c.line(40, H - 36, W - 40, H - 36)
    c.line(40, 34, W - 40, 34)
    c.restoreState()

    if page_num == 1:
        return

    # Yuqori panel: bo'lim va slayd raqami
    c.saveState()
    c.setFont(FONT_BOLD, 9)
    c.setFillColor(CYAN)
    c.drawString(40, H - 25, section.upper())
    c.setFont(FONT_REG, 9)
    c.setFillColor(TEXT_DIM)
    c.drawRightString(W - 40, H - 25, f"{page_num:02d} / {total_pages:02d}")
    c.restoreState()

    # Slayd sarlavhasi
    if title:
        draw_para(c, escape(title), 40, H - 48, W - 80, st(22, bold=True, color=TEXT_MAIN, leading=26))
    if subtitle:
        draw_para(c, escape(subtitle), 40, H - 78, W - 80, st(11, color=TEXT_MUTED, leading=15))

    # Pastki kolontitul
    c.saveState()
    c.setFont(FONT_REG, 8.5)
    c.setFillColor(TEXT_DIM)
    c.drawString(40, 15, "Aqlli Video Davomat va Kampus Monitoring Tizimi  •  Investitsion Taqdimot (2026)")
    # Progress chizig'i
    bar_w = 180
    bar_x = W - 40 - bar_w
    c.setFillColor(colors.HexColor("#1B2B4B"))
    c.roundRect(bar_x, 16, bar_w, 4, 2, stroke=0, fill=1)
    c.setFillColor(CYAN)
    c.roundRect(bar_x, 16, bar_w * (page_num / total_pages), 4, 2, stroke=0, fill=1)
    c.restoreState()


def finish_slide(c):
    c.showPage()


# ------------------ 15 ta slayd ------------------

def slide_01_cover(c):
    draw_bg(c, 1)
    # Katta qahramon kartasi va o'ng tarafda vizual preview
    draw_pill(c, 52, H - 68, "STARTAPP • 1-O'RIN UCHUN TAQDIMOT  •  EDTECH & AI", colors.HexColor("#112945"), CYAN)

    draw_para(
        c,
        "Aqlli Video Davomat va<br/>Kampus Monitoring Tizimi",
        52, H - 110, 520,
        st(33, bold=True, color=TEXT_MAIN, leading=40),
    )
    draw_para(
        c,
        "Startapp uchun 1-o'rinlik yechim: oddiy veb-kameralar orqali 100+ talabani real vaqtda tanish, "
        "soxta rasm/ekranlarni bloklash, xona-koridor harakatini kuzatish va avtomatik hisobot "
        "shakllantirish platformasi.",
        52, H - 208, 500,
        st(13, color=TEXT_MUTED, leading=19),
    )

    # 3 ta tezkor KPI karta pastda chapda
    kpis = [
        ("100+", "Parallel yuz tanish", CYAN),
        ("4 qatlam", "Anti-Spoofing himoya", EMERALD),
        ("1-o'rin", "Startapp maqsadi", INDIGO),
    ]
    kx = 52
    for val, lbl, col in kpis:
        draw_card(c, kx, 118, 156, 84, fill=BG_CARD, accent_top=col)
        draw_para(c, val, kx + 14, 184, 128, st(20, bold=True, color=col))
        draw_para(c, lbl, kx + 14, 152, 128, st(10, color=TEXT_MUTED))
        kx += 170

    # O'ng tarafdagi "Live System Preview" paneli
    px, py, pw, ph = 590, 96, 320, 375
    draw_card(c, px, py, pw, ph, fill=BG_CARD_ALT, stroke=colors.HexColor("#2B4470"), radius=16)
    draw_para(c, "ISHLAB TURGAN TIZIM HOLATI", px + 20, py + ph - 22, pw - 40, st(9.5, bold=True, color=CYAN))

    # Simulyatsiya qilingan kamera ramkasi
    c.saveState()
    c.setFillColor(colors.HexColor("#080E1A"))
    c.setStrokeColor(EMERALD)
    c.setLineWidth(1.5)
    c.roundRect(px + 20, py + 175, pw - 40, 150, 10, stroke=1, fill=1)
    # Yuz ramkalari
    c.setStrokeColor(EMERALD)
    c.setLineWidth(2)
    c.rect(px + 42, py + 215, 68, 78, stroke=1, fill=0)
    c.setFillColor(EMERALD)
    c.rect(px + 42, py + 293, 98, 16, stroke=0, fill=1)
    c.setFillColor(BG_DARK)
    c.setFont(FONT_BOLD, 7.5)
    c.drawString(px + 47, py + 298, "Aliyev V. ✓ Keldi")

    c.setStrokeColor(CYAN)
    c.rect(px + 160, py + 205, 64, 74, stroke=1, fill=0)
    c.setFillColor(CYAN)
    c.rect(px + 160, py + 279, 108, 16, stroke=0, fill=1)
    c.setFillColor(BG_DARK)
    c.drawString(px + 165, py + 284, "Karimova M. ✓ Jonli")
    c.restoreState()

    rows = [
        ("Pilot bazada talabalar", "133 ta (80 ta yuz profili)"),
        ("Avtomatik testlar", "41 ta test — 100% OK"),
        ("Jadval va davomatlar", "38 slot • 252 qayd"),
        ("PDF hisobotlar", "Kunlik / Haftalik / Semestr"),
    ]
    ry = py + 148
    for k, v in rows:
        draw_para(c, f"<b>{k}:</b> <font color='#94A3B8'>{v}</font>", px + 20, ry, pw - 40, st(10, color=TEXT_MAIN))
        ry -= 26

    # Footer
    c.saveState()
    c.setFont(FONT_REG, 9.5)
    c.setFillColor(TEXT_DIM)
    c.drawString(52, 48, "Texnologiya: Django 6.1 • TensorFlow.js / Face-API • scikit-learn NearestNeighbors • ReportLab")
    c.drawRightString(W - 52, 48, "2026 • O'zbekiston")
    c.restoreState()
    finish_slide(c)


def slide_02_problem(c):
    draw_bg(
        c, 2, 15, "01 • Muammo va ehtiyoj",
        "An'anaviy davomatda 4 ta tizimli yo'qotish",
        "Ta'lim muassasalari va o'quv markazlarida nazorat qo'lda yoki eskirgan usullarda qolib ketmoqda.",
    )
    problems = [
        ("01", "Vaqt yo'qotilishi", "Har bir dars boshida 5–10 daqiqa qo'lda yo'qlama qilishga ketadi. Yiliga bir guruhda o'nlab soat dars vaqti yo'qoladi.", ROSE),
        ("02", "Soxta davomat xavfi", "Qog'oz jurnalda bir talaba o'rniga boshqasi belgilashi, oddiy foto/video tizimlarda esa telefon ekranidan rasm ko'rsatib aldash mumkin.", AMBER),
        ("03", "Dars paytidagi nazoratsizlik", "Talaba dars boshida ko'rinib, 10 daqiqadan so'ng xonadan chiqib ketsa yoki boshqa xonada yursa, standart tizimlar buni bilmaydi.", INDIGO),
        ("04", "Hisobot va integratsiya kechikishi", "Qog'oz va Excel jadvallarini umumlashtirish ko'p mehnat talab qiladi, dekanat va ota-onalarga ma'lumot kech yetib boradi.", CYAN),
    ]
    coords = [(40, 258), (490, 258), (40, 62), (490, 62)]
    for (num, ttl, desc, col), (x, y) in zip(problems, coords):
        draw_card(c, x, y, 430, 174, fill=BG_CARD, accent_left=col)
        draw_pill(c, x + 20, y + 154, f"MUAMMO {num}", colors.HexColor("#17233B"), col)
        draw_para(c, ttl, x + 20, y + 122, 390, st(15, bold=True, color=TEXT_MAIN))
        draw_para(c, desc, x + 20, y + 92, 390, st(11, color=TEXT_MUTED, leading=16))
    finish_slide(c)


def slide_03_solution(c):
    draw_bg(
        c, 3, 15, "02 • Yechim konsepsiyasi",
        "Yagona veb-platforma: Kamera -> AI Tahlil -> Nazorat -> Hisobot",
        "Maxsus qimmat apparat terminallarisiz, istalgan kompyuter va oddiy kamera orqali to'liq avtomatlashtirish.",
    )
    steps = [
        ("1. Kiritish", "Talaba/ustoz yuzi 5 ta kadr yoki rasm orqali 1 daqiqada bazaga kiritiladi.", CYAN),
        ("2. Jonli aniqlash", "Kiosk yoki o'qituvchi kamerasi bir vaqtda 40–150 yuzni ajratib, jonlilikni tekshiradi.", EMERALD),
        ("3. Aqlli qayd", "Jadval, xona va koridor kameralari solishtirilib davomat hamda harakat tarixi yoziladi.", INDIGO),
        ("4. Tayyor hisobot", "Real-vaqt tablo va bir bosishda Kunlik, Haftalik, Semestrlik PDF hujjatlar chiqadi.", AMBER),
    ]
    sx = 40
    for i, (ttl, desc, col) in enumerate(steps):
        draw_card(c, sx, 224, 205, 196, fill=BG_CARD, accent_top=col)
        draw_para(c, ttl, sx + 16, 396, 173, st(14, bold=True, color=col))
        draw_para(c, desc, sx + 16, 362, 173, st(10.5, color=TEXT_MUTED, leading=15))
        if i < 3:
            c.saveState()
            c.setStrokeColor(TEXT_DIM)
            c.setLineWidth(2)
            ax = sx + 209
            c.line(ax, 322, ax + 12, 322)
            c.line(ax + 7, 327, ax + 12, 322)
            c.line(ax + 7, 317, ax + 12, 322)
            c.restoreState()
        sx += 225

    draw_card(c, 40, 64, W - 80, 134, fill=BG_CARD_ALT, stroke=colors.HexColor("#24436D"))
    draw_para(c, "NIMA UCHUN AYNAN SHU YECHIM?", 60, 180, 300, st(10.5, bold=True, color=CYAN))
    bullets = [
        "• <b>Apparatsiz iqtisod:</b> $500–$1,500 lik turniket va biometrik terminallar o'rniga oddiy USB/IP kameralar ishlaydi.",
        "• <b>100% brauzerda AI:</b> Yuzni aniqlash foydalanuvchi qurilmasida (Edge) bajariladi — serverga og'ir video oqimi yuklanmaydi.",
        "• <b>Tashqi internetga bog'liq emas (Local/LAN):</b> Ichki tarmoqda barqaror ishlaydi, kechikish minimal.",
    ]
    by = 154
    for b in bullets:
        draw_para(c, b, 60, by, W - 120, st(11, color=TEXT_MAIN))
        by -= 26
    finish_slide(c)


def slide_04_features(c):
    draw_bg(
        c, 4, 15, "03 • Tizim modullari",
        "Loyihaning 6 ta asosiy funksional moduli",
        "Talaba kirishidan tortib rahbariyat hisobotigacha bo'lgan barcha jarayonlar yagona tizimda.",
    )
    feats = [
        ("Video Kiosk (Ko'p kamerali)", "Bir ekranda bir nechta sinf va koridor kameralari, navbatsiz ommaviy qabul, zaxira PIN kirish.", CYAN),
        ("Video Fayldan Davomat", "Yozib olingan MP4/WebM/MOV dars videosini yuklab, 150 tagacha yuzni avtomatik tahlil qilish.", EMERALD),
        ("Anti-Spoofing Himoya", "Ko'z yumib-ochish (EAR), 3D bosh burish, telefon ekrani ramkasi va harakatsiz rasmni aniqlash.", ROSE),
        ("Talabani Topish & Harakat", "Sinfga kirish, chiqib ketish, qaytish va boshqa xonada yurish holatlarini vaqti bilan qayd etish.", INDIGO),
        ("Moslashuvchan Dars Jadvali", "Semestrlar, kun/vaqt kesishuvi, umumiy ma'ruza va kunduzgi/sirtqi oqimlar uchun muddat (valid_from/until).", AMBER),
        ("Tablo va PDF Hisobotlar", "Jonli statistika paneli, sababli belgilash, kunlik, haftalik va semestrlik tayyor PDF jadvallar.", CYAN),
    ]
    for idx, (ttl, desc, col) in enumerate(feats):
        col_i = idx % 3
        row_i = idx // 3
        x = 40 + col_i * 300
        y = 248 if row_i == 0 else 64
        draw_card(c, x, y, 280, 166, fill=BG_CARD, accent_top=col)
        draw_para(c, ttl, x + 16, y + 144, 248, st(13, bold=True, color=col))
        draw_para(c, desc, x + 16, y + 112, 248, st(10.5, color=TEXT_MUTED, leading=15))
    finish_slide(c)


def slide_05_architecture(c):
    draw_bg(
        c, 5, 15, "04 • Texnologik arxitektura",
        "Edge AI + Django Backend gibrid arxitekturasi",
        "Og'ir neyrotarmoq hisoblashlari brauzerda, tezkor qidiruv va biznes mantiq serverda bajariladi.",
    )
    # 3 ustunli arxitektura diagrammasi
    cols = [
        ("1. MIJOZ QATLAMI (Edge AI)", CYAN, [
            "• @vladmandic/face-api (1.7.12)",
            "• TensorFlow.js: WebGL → WASM → CPU avtomatik zaxira",
            "• SSD MobileNetV1 / TinyFaceDetector",
            "• 68-nuqtali Landmark + 128D Deskriptor",
            "• DavomatLiveness (JS anti-spoofing)",
            "• Video emas, faqat 128 ta son (JSON) uzatiladi",
        ]),
        ("2. SERVER QATLAMI (Backend)", EMERALD, [
            "• Python + Django 6.1 (CBV & Mixins)",
            "• scikit-learn NearestNeighbors (FaceIndex)",
            "• Keshlangan ko'p namunali vektor qidiruv",
            "• attendance_service: jadval, xona va harakat",
            "• SecurityHeadersMiddleware (CSP, CORP, PP)",
            "• Rate limiting (600 so'rov/daq) & Brute-force lock",
        ]),
        ("3. MA'LUMOT VA HISOBOT", INDIGO, [
            "• RDBMS ORM (SQLite -> PostgreSQL tayyor)",
            "• Modellar: Guruh, Semestr, DarsJadvali, Dars",
            "• Student, Attendance, Sababli, CameraSighting",
            "• StudentPresence & StudentMovementEvent",
            "• WrongRoomSighting (boshqa xona nazorati)",
            "• ReportLab PDF generator (Font-Regular/Bold)",
        ]),
    ]
    cx = 40
    for idx, (ttl, col, items) in enumerate(cols):
        draw_card(c, cx, 128, 280, 294, fill=BG_CARD, accent_top=col)
        draw_para(c, ttl, cx + 16, 400, 248, st(12, bold=True, color=col))
        iy = 368
        for it in items:
            h = draw_para(c, it, cx + 16, iy, 248, st(10, color=TEXT_MAIN, leading=14))
            iy -= max(h + 8, 24)
        if idx < 2:
            c.saveState()
            c.setStrokeColor(CYAN)
            c.setLineWidth(2)
            ax = cx + 284
            c.line(ax, 275, ax + 12, 275)
            c.line(ax + 7, 280, ax + 12, 275)
            c.line(ax + 7, 270, ax + 12, 275)
            c.restoreState()
        cx += 300

    draw_card(c, 40, 56, W - 80, 52, fill=BG_CARD_ALT)
    draw_para(
        c,
        "<b>Tarmoq tejamkorligi:</b> 1 ta kamera Full-HD video oqimi (~4 Mbps) o'rniga serverga faqat 128 o'lchamli vektor (~1.5 KB JSON) yuboriladi — "
        "bitta oddiy server o'nlab xonalarni bemalol ko'tara oladi.",
        58, 92, W - 116, st(10.5, color=TEXT_MAIN),
    )
    finish_slide(c)


def slide_06_ai_matching(c):
    draw_bg(
        c, 6, 15, "05 • Sun'iy intellekt va biometrika",
        "Yuqori aniqlikdagi yuz tanish va o'z-o'zini yangilash",
        "Talabalar ko'rinishi, yorug'lik va rakurs o'zgarganda ham tizim barqaror taniydi.",
    )
    # Chap karta: Asosiy parametrlar
    draw_card(c, 40, 68, 430, 354, fill=BG_CARD, accent_top=CYAN)
    draw_para(c, "Matematik model va chegaralar", 60, 400, 390, st(14, bold=True, color=CYAN))
    metrics = [
        ("128-o'lchamli vektor", "Har bir yuz Evklid fazosida 128 ta float qiymat bilan kodlanadi.", CYAN),
        ("THRESHOLD = 0.59 (Ustoz: 0.57)", "Minimal masofa chegarasi — begona shaxsni adashib tanishni keskin kamaytiradi.", EMERALD),
        ("MARGIN = 0.05", "Eng yaqin va 2-yaqin nomzod orasidagi minimal farq — egizaklar/o'xshashlarda xato bo'lmaydi.", INDIGO),
        ("Ko'p namunali profil (5+1)", "5 ta turli rakursdagi kadr + asosiy vektor (face_samples) saqlanadi.", AMBER),
    ]
    my = 362
    for ttl, desc, col in metrics:
        draw_card(c, 60, my - 64, 390, 62, fill=BG_CARD_ALT, accent_left=col, radius=8)
        draw_para(c, ttl, 76, my - 10, 360, st(11, bold=True, color=col))
        draw_para(c, desc, 76, my - 30, 360, st(9.5, color=TEXT_MUTED, leading=13))
        my -= 74

    # O'ng karta: 85/15 Adaptatsiya + Scikit-learn
    draw_card(c, 490, 68, 430, 354, fill=BG_CARD, accent_top=EMERALD)
    draw_para(c, "85% / 15% Avtomatik Yuz Moslashuvi", 510, 400, 390, st(14, bold=True, color=EMERALD))
    draw_para(
        c,
        "Talaba sochini oldirsa, ko'zoynak taqsa yoki yorug'lik o'zgarsa, tizim faqat juda ishonchli tanishda "
        "(masofa ≤ 0.42 va farq ≥ 0.12) bazadagi vektorni avtomatik yangilaydi:",
        510, 368, 390, st(10.5, color=TEXT_MUTED, leading=15),
    )

    # Formula qutisi
    draw_card(c, 510, 232, 390, 72, fill=colors.HexColor("#0B1426"), stroke=EMERALD, radius=8)
    draw_para(
        c,
        "Yangi vektor = 0.85 × Eski vektor + 0.15 × Yangi kadr",
        522, 290, 366, st(11, bold=True, color=EMERALD, align=TA_CENTER),
    )
    draw_para(
        c,
        "Shuningdek, yetarlicha farqli kadrlar face_samples ga qo'shilib boradi (min. masofa ≥ 0.14).",
        522, 266, 366, st(9.5, color=TEXT_MUTED, leading=13, align=TA_CENTER),
    )

    draw_para(c, "Tezkor qidiruv: scikit-learn NearestNeighbors", 510, 214, 390, st(12, bold=True, color=TEXT_MAIN))
    draw_para(
        c,
        "• FaceIndex barcha vektorlarni xotirada keshlab, bir so'rovdagi 40–150 yuzni vektorlashgan matritsa orqali millisekundlarda moslashtiradi.<br/>"
        "• Talaba/guruh/ustoz o'zgarsa Django signallari (post_save/post_delete) kesh versiyasini darhol yangilaydi.<br/>"
        "• Guruhsiz talabalar avtomatik chetlatiladi — noto'g'ri tanishga xalaqit bermaydi.",
        510, 188, 390, st(10, color=TEXT_MUTED, leading=14.5),
    )
    finish_slide(c)


def slide_07_security(c):
    draw_bg(
        c, 7, 15, "06 • Xavfsizlik va Anti-Spoofing",
        "4 qatlamli jonlilik himoyasi — rasm va telefonni bloklash",
        "Tizim nafaqat yuzni taniydi, balki kamera qarshisida tirik inson turganini ham isbotlaydi.",
    )
    layers = [
        ("1-QATLAM", "Ko'z yumib-ochish (EAR)", "Ko'z ochiqligi nisbati (Eye Aspect Ratio) kamida 20% pasayishi (>= 0.036) kuzatiladi. Qattiq rejimda majburiy.", CYAN),
        ("2-QATLAM", "3D Bosh burish & Deformatsiya", "Uzoq masofada ko'z mayda bo'lsa, bosh burilishi (yaw >= 0.095 / pitch >= 0.085) va yuz nuqtalari 3D siljishi (non_rigid >= 0.035) tekshiriladi.", EMERALD),
        ("3-QATLAM", "Telefon ekrani detektori", "Kadrdagi yuz atrofidagi parallel vertikal/gorizontal ramka chiziqlarini (detectPhoneScreen) aniqlab, telefon ekranini rad etadi.", ROSE),
        ("4-QATLAM", "Harakatsiz piksel tahlili", "Yuz sohasi piksellarining o'zgarishi (avgPixelDiff < 0.35) va geometriya o'zgarmasligini aniqlab chop etilgan suratni bloklaydi.", AMBER),
    ]
    lx = 40
    for tag, ttl, desc, col in layers:
        draw_card(c, lx, 160, 205, 260, fill=BG_CARD, accent_top=col)
        draw_pill(c, lx + 16, 400, tag, colors.HexColor("#17233B"), col)
        draw_para(c, ttl, lx + 16, 366, 173, st(13, bold=True, color=TEXT_MAIN, leading=17))
        draw_para(c, desc, lx + 16, 322, 173, st(10.5, color=TEXT_MUTED, leading=15))
        lx += 225

    draw_card(c, 40, 58, W - 80, 82, fill=BG_CARD_ALT, stroke=colors.HexColor("#334155"))
    draw_para(
        c,
        "<b>Qo'shimcha kiberxavfsizlik:</b> Zaxira PIN kiritishda brute-force himoyasi (5 xato urinish → 5 daqiqa IP blok), "
        "qat'iy Content-Security-Policy (CSP), Permissions-Policy (camera=(self)), CSRF himoyasi va tasdiqlangan ustoz roli izolyatsiyasi.",
        60, 120, W - 120, st(10.5, color=TEXT_MAIN, leading=15),
    )
    finish_slide(c)


def slide_08_multicam(c):
    draw_bg(
        c, 8, 15, "07 • Ko'p kamerali Kiosk va Video tahlil",
        "Bir vaqtda ko'p kamera va 150 tagacha yuzni ommaviy tahlil",
        "Navbatsiz kirish (Kiosk) va yozib olingan dars videolaridan avtomatik davomat olish.",
    )
    # Chap: Kiosk
    draw_card(c, 40, 68, 430, 354, fill=BG_CARD, accent_top=CYAN)
    draw_para(c, "Jonli Kiosk Rejimi (/)", 60, 400, 390, st(15, bold=True, color=CYAN))
    kiosk_pts = [
        "• <b>Yonma-yon kamera gridi:</b> Bitta kompyuterga ulangan bir nechta USB/IP kamerani parallel boshqarish (+ Kamera qo'shish).",
        "• <b>Rol va xona bog'lash:</b> Har bir kameraga xona (G-5, G-7) va rol (Sinf xonasi yoki Koridor) biriktiriladi.",
        "• <b>Virtual kamera filtri:</b> OBS, ManyCam kabi virtual kameralarni avtomatik chetlab, haqiqiy kamerani tanlaydi.",
        "• <b>Keshlangan takror nazorati:</b> Bir marta o'tgan talaba dars tugaguncha qayta serverga so'rov yubormaydi (cooldown).",
        "• <b>Zaxira PIN + Ommaviy paket:</b> Bitta so'rovda 40 tagacha yuz va 600 so'rov/daqiqa tezlik.",
    ]
    ky = 365
    for pt in kiosk_pts:
        h = draw_para(c, pt, 60, ky, 390, st(10.5, color=TEXT_MAIN, leading=15))
        ky -= h + 14

    # O'ng: Video davomat
    draw_card(c, 490, 68, 430, 354, fill=BG_CARD, accent_top=EMERALD)
    draw_para(c, "Ustoz Video Davomati (/video-attendance/)", 510, 400, 390, st(15, bold=True, color=EMERALD))
    vid_pts = [
        "• <b>Ikki rejim:</b> Jonli ko'p kamera oqimi YOKI tayyor video fayl (MP4, WebM, MOV) yuklash.",
        "• <b>150 yuz/paket:</b> Katta auditoriya va oqim ma'ruzalari uchun videoni kadrma-kadr skanerlab barcha talabalarni ajratadi.",
        "• <b>Guruh kesimida tahlil:</b> Ustoz faqat o'z guruhi yoki barcha guruhlar kesimida avtomatik belgilaydi.",
        "• <b>Harakat va xona qaydnomasi:</b> Video fayl tahlili ham CameraSighting va StudentPresence jurnallariga yoziladi.",
        "• <b>Jonli natija jadvali:</b> Yangi kelganlar, allaqachon o'tganlar va rad etilgan soxta kadrlar hisoblagichi.",
    ]
    vy = 365
    for pt in vid_pts:
        h = draw_para(c, pt, 510, vy, 390, st(10.5, color=TEXT_MAIN, leading=15))
        vy -= h + 14
    finish_slide(c)


def slide_09_presence(c):
    draw_bg(
        c, 9, 15, "08 • Xona nazorati va Talabani topish",
        "Sinf, Koridor va Boshqa xona harakatlarini jonli kuzatish",
        "Talaba darsda haqiqatan qatnashdimi yoki koridor/boshqa xonada yuribdimi — tizim aniq ko'rsatadi.",
    )
    # 3 ta karta
    cards = [
        ("Noto'g'ri xona nazorati", AMBER, [
            "Agar guruh jadvali G-6 xonada bo'lsa-yu, talaba G-7 xona kamerasiga tushsa:",
            "• Davomat yozilmaydi!",
            "• WrongRoomSighting qayd etiladi.",
            "• Tablo va O'tmaganlar ro'yxatida ogohlantirish chiqadi.",
            "• O'z xonasiga kirishi bilan davomat yoziladi va ogohlantirish o'chadi.",
        ]),
        ("Sinf ↔ Koridor harakati", CYAN, [
            "Sinf va koridor kameralari birgalikda ishlaydi:",
            "• Sinf kamerasi → <b>Kirdi</b> (in_room).",
            "• Koridor kamerasi → <b>Chiqdi</b> (out_room).",
            "• Koridor kamerasi ko'rmasa ham 60 sek ko'rinmasa timeout orqali <b>Chiqdi</b> deb belgilanadi.",
            "• Qaytganda tashqarida bo'lgan daqiqalar hisoblanadi.",
        ]),
        ("Talabani topish (/locate/)", EMERALD, [
            "Rahbariyat va ustozlar uchun tezkor qidiruv:",
            "• Ism, PIN, guruh va xona bo'yicha qidirish.",
            "• Talaba oxirgi marta qaysi kamera va xonada ko'ringanini ko'rish.",
            "• Kunlik to'liq <b>harakat xronologiyasi</b> (kirdi / chiqdi / qaytdi, vaqt va davomiylik).",
        ]),
    ]
    cx = 40
    for ttl, col, items in cards:
        draw_card(c, cx, 72, 280, 350, fill=BG_CARD, accent_top=col)
        draw_para(c, ttl, cx + 16, 400, 248, st(13.5, bold=True, color=col))
        iy = 365
        for it in items:
            h = draw_para(c, it, cx + 16, iy, 248, st(10.5, color=TEXT_MUTED if "•" in it else TEXT_MAIN, leading=14.5))
            iy -= h + 12
        cx += 300
    finish_slide(c)


def slide_10_schedule(c):
    draw_bg(
        c, 10, 15, "09 • Dars jadvali va Avtomatlashtirish",
        "Moslashuvchan jadval: Kunduzgi, Sirtqi va Umumiy ma'ruzalar",
        "Universitet va kollejlardagi murakkab real jadval talablari inobatga olingan.",
    )
    left_pts = [
        ("Kolliziya nazorati", "Bir vaqtda bir guruhga, ustozga yoki xonaga ikki xil dars qo'yilishiga yo'l qo'yilmaydi."),
        ("Umumiy ma'ruza (Potok)", "Bir xil fan, xona va vaqtdagi Maruza uchun bir nechta guruhni bitta ustozga qo'yish mumkin."),
        ("Sana muddati (valid_from / valid_until)", "Kunduzgi kurs tugab (13.12), sirtqi guruh boshlansa (14.12–26.12), bir ustoz va xonaga ketma-ket jadval biriktiriladi."),
        ("Erta kirish oynasi (15 daqiqa)", "Talabalar dars boshlanishidan 15 daqiqa oldin davomatdan o'tishni boshlay oladi."),
    ]
    draw_card(c, 40, 68, 445, 354, fill=BG_CARD, accent_top=AMBER)
    draw_para(c, "Haftalik va muddatli jadval mantiqi", 60, 400, 405, st(14, bold=True, color=AMBER))
    ly = 364
    for ttl, desc in left_pts:
        draw_para(c, f"<b>{ttl}</b>", 60, ly, 405, st(11, bold=True, color=TEXT_MAIN))
        h = draw_para(c, desc, 60, ly - 17, 405, st(10, color=TEXT_MUTED, leading=14))
        ly -= h + 30

    draw_card(c, 505, 68, 415, 354, fill=BG_CARD, accent_top=INDIGO)
    draw_para(c, "Darsni avtomatik yakunlash va himoya", 525, 400, 375, st(14, bold=True, color=INDIGO))
    right_pts = [
        "• <b>Avtomatik qotirish (finalize_due_lessons):</b> Dars tugash vaqti o'tishi bilan kelgan, sababli va kelmaganlar hisoboti JSON (summary) va finalized_at bilan muhrlanadi.",
        "• <b>Tarix daxlsizligi:</b> Yakunlangan dars davomati va guruhini oddiy ustoz o'zgartira yoki o'chira olmaydi — hisobotlar shaffof qoladi.",
        "• <b>Mavzu va jurnal:</b> Ustoz har bir paraga mavzu yozadi, mavzular PDF hisobotlarda aks etadi.",
        "• <b>Cron tayyorligi:</b> manage.py finalize_lessons buyrug'i fon rejimida ham ishlaydi.",
    ]
    ry = 362
    for pt in right_pts:
        h = draw_para(c, pt, 525, ry, 375, st(10.5, color=TEXT_MAIN, leading=15))
        ry -= h + 16
    finish_slide(c)


def slide_11_reports(c):
    draw_bg(
        c, 11, 15, "10 • Boshqaruv va PDF hisobotlar",
        "Ustoz, Dekanat va Rahbariyat uchun qulay interfeys",
        "Yuz bilan kirishdan tortib bir bosishda chop etiladigan rasmiy PDF jadvallargacha.",
    )
    items = [
        ("Yuz bilan kirish (Face Login)", "Ustoz parol terib o'tirmay, kameraga qarab 15 daqiqalik xavfsiz sessiyaga kiradi.", CYAN),
        ("Davomat Tablosi (/board/)", "Kelganlar, kelmaganlar, sabablilar, hozir sinfda/tashqarida soni va noto'g'ri xona ogohlantirishlari.", EMERALD),
        ("Guruhlar va Sababli belgilash", "Ustoz o'z guruhlari, PIN kodlar, yuz holatini boshqaradi va uzrli sababni bir tugma bilan belgilaydi.", INDIGO),
    ]
    ix = 40
    for ttl, desc, col in items:
        draw_card(c, ix, 260, 280, 160, fill=BG_CARD, accent_top=col)
        draw_para(c, ttl, ix + 16, 400, 248, st(13, bold=True, color=col))
        draw_para(c, desc, ix + 16, 366, 248, st(10.5, color=TEXT_MUTED, leading=15))
        ix += 300

    # Pastda PDF hisobotlar bo'limi
    draw_card(c, 40, 62, W - 80, 174, fill=BG_CARD_ALT, accent_left=EMERALD)
    draw_para(c, "3 xil rasmiy PDF Hisobot (ReportLab, A4 Landshaft)", 64, 218, 600, st(14, bold=True, color=EMERALD))
    pdfs = [
        ("Kunlik PDF", "Har bir talabaning dars vaqti, kelgan daqiqasi va holati (Keldi / Sababli / Kelmagan)."),
        ("Haftalik PDF", "Dushanba–Yakshanba matritsasi: har kun uchun kelish vaqti va rangli holat (yashil/sariq/qizil)."),
        ("Semestrlik PDF", "Butun semestr bo'yicha o'tilgan darslar, kelgan/sababli/kelmagan soni va davomat % ko'rsatkichi."),
    ]
    px = 64
    for pttl, pdesc in pdfs:
        draw_card(c, px, 80, 265, 108, fill=BG_CARD, stroke=colors.HexColor("#2B4168"), radius=10)
        draw_para(c, pttl, px + 14, 172, 237, st(12, bold=True, color=TEXT_MAIN))
        draw_para(c, pdesc, px + 14, 148, 237, st(9.5, color=TEXT_MUTED, leading=13.5))
        px += 282
    finish_slide(c)


def slide_12_traction(c):
    draw_bg(
        c, 12, 15, "11 • Amaldagi natijalar va Pilot ko'rsatkichlari",
        "Loyiha g'oya bosqichida emas — ishlab turgan tayyor tizim",
        "Haqiqiy ma'lumotlar bazasi va 41 ta avtomatlashtirilgan test bilan tasdiqlangan holat.",
    )
    stats = [
        ("133", "Faol talaba (pilot bazada)", CYAN),
        ("80", "Biometrik yuz profili", EMERALD),
        ("11", "Guruhlar soni", INDIGO),
        ("38", "Jadval dars slotlari", AMBER),
        ("252", "Qayd etilgan davomatlar", CYAN),
        ("41 / 41", "Avtomatik testlar (100% OK)", EMERALD),
    ]
    for i, (num, lbl, col) in enumerate(stats):
        col_i = i % 3
        row_i = i // 3
        x = 40 + col_i * 300
        y = 266 if row_i == 0 else 132
        draw_card(c, x, y, 280, 114, fill=BG_CARD, accent_left=col)
        draw_para(c, num, x + 20, y + 92, 240, st(26, bold=True, color=col))
        draw_para(c, lbl, x + 20, y + 46, 240, st(11, color=TEXT_MUTED))

    draw_card(c, 40, 56, W - 80, 58, fill=BG_CARD_ALT, stroke=EMERALD)
    draw_para(
        c,
        "<b>Pilot tayyorlik xulosasi:</b> Tizim real dars jadvallari (kunduzgi va sirtqi), ko'p kamerali sinovlar hamda "
        "xavfsizlik testlaridan muvaffaqiyatli o'tgan — investitsiya to'g'ridan-to'g'ri masshtablashtirishga yo'naltiriladi.",
        58, 95, W - 116, st(10.5, color=TEXT_MAIN, leading=14.5),
    )
    finish_slide(c)


def slide_13_comparison(c):
    draw_bg(
        c, 13, 15, "12 • Raqobat ustunligi va Iqtisodiy samara",
        "Nima uchun xorijiy apparat terminallaridan 90% tejamkor?",
        "Mavjud yechimlar bilan texnik va moliyaviy taqqoslash.",
    )
    table_data = [
        ["Mezon", "Qog'oz jurnal", "Apparat FaceID terminal", "Bizning Video Tizim"],
        ["1 xona / kirish narxi", "0 (lekin vaqt yo'qotish)", "$500 – $1,500 + montaj", "~$40–$80 (oddiy kamera)"],
        ["100+ kishini birga olish", "Yo'q (navbat / 10 daqiqa)", "Yo'q (bitta-bitta navbat)", "Ha (parallel, 150 yuzgacha)"],
        ["Anti-Spoofing (rasm/ekran)", "Yo'q", "Qisman (qimmat modellar)", "Ha (4 qatlamli jonli himoya)"],
        ["Darsdan chiqib ketish nazorati", "Yo'q", "Yo'q (faqat kirish)", "Ha (Sinf + Koridor + Timeout)"],
        ["Noto'g'ri xonani aniqlash", "Yo'q", "Yo'q", "Ha (WrongRoomSighting)"],
        ["PDF hisobot va mahalliy til", "Qo'lda teriladi", "Cheklangan / xorijiy", "Ha (100% O'zbekcha, 1 klik)"],
    ]
    t = Table(table_data, colWidths=[210, 195, 225, 250], rowHeights=[34] + [40] * 6)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), FONT_REG),
        ("FONTNAME", (0, 0), (-1, 0), FONT_BOLD),
        ("FONTNAME", (3, 1), (3, -1), FONT_BOLD),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TEXTCOLOR", (0, 0), (-1, -1), TEXT_MAIN),
        ("TEXTCOLOR", (3, 0), (3, -1), EMERALD),
        ("TEXTCOLOR", (1, 1), (2, -1), TEXT_MUTED),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#152442")),
        ("BACKGROUND", (0, 1), (2, -1), BG_CARD),
        ("BACKGROUND", (3, 0), (3, -1), colors.HexColor("#0F2828")),
        ("GRID", (0, 0), (-1, -1), 0.7, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    t.wrapOn(c, W - 80, 320)
    t.drawOn(c, 40, 134)

    draw_card(c, 40, 56, W - 80, 60, fill=BG_CARD_ALT)
    draw_para(
        c,
        "<b>ROI (Xarajatni qoplash):</b> 30 ta auditoriyali bitta kollej yoki fakultetda apparat terminallari o'rniga "
        "ushbu tizimni joriy etish kamida <b>$15,000–$35,000</b> boshlang'ich apparat xarajatini tejaydi.",
        58, 96, W - 116, st(11, color=TEXT_MAIN, leading=15),
    )
    finish_slide(c)


def slide_14_budget_roadmap(c):
    draw_bg(
        c, 14, 15, "13 • Mablag' taqsimoti va Rivojlanish xaritasi",
        "50 mln so'm yutuq puli qayerga ishlatiladi?",
        "Tavsiya etilgan Startapp grant byudjeti va 6 oylik amaliy bajarish bosqichlari.",
    )
    # Chap: Byudjet taqsimoti (progress barlar bilan)
    draw_card(c, 40, 62, 430, 360, fill=BG_CARD, accent_top=CYAN)
    draw_para(c, "Yutuq puli taqsimoti: 50 mln so'm", 60, 400, 390, st(14, bold=True, color=CYAN))
    allocs = [
        ("35% • 17.5 mln", 0.35, "Core mahsulot va masshtab", "PostgreSQL, Redis, Docker, API va mobil kabinetga o'tish.", CYAN),
        ("25% • 12.5 mln", 0.25, "IP-kameralar va tarmoq", "Sinf/koridor kameralari, RTSP shlyuzi, router va o'rnatish.", EMERALD),
        ("15% • 7.5 mln", 0.15, "Integratsiyalar", "Telegram/SMS, HEMIS/LMS API va ota-ona bildirishnomalari.", INDIGO),
        ("10% • 5 mln", 0.10, "Pilot va o'qitish", "2–3 ta muassasada joriy etish, ustozlar treningi va qo'llab-quvvatlash.", AMBER),
        ("8% • 4 mln", 0.08, "Xavfsizlik va test", "Yuklama testi, audit, shifrlash va zaxira nusxa.", ROSE),
        ("7% • 3.5 mln", 0.07, "Marketing va zaxira", "Demo kontent, sotuv materiali va kutilmagan xarajatlar.", CYAN),
    ]
    ay = 370
    for pct, frac, ttl, desc, col in allocs:
        draw_para(c, f"<b>{pct}</b> — {ttl}", 60, ay, 390, st(11, bold=True, color=TEXT_MAIN))
        # Bar
        c.saveState()
        c.setFillColor(colors.HexColor("#1B2B4B"))
        c.roundRect(60, ay - 24, 390, 8, 4, stroke=0, fill=1)
        c.setFillColor(col)
        c.roundRect(60, ay - 24, 390 * frac, 8, 4, stroke=0, fill=1)
        c.restoreState()
        draw_para(c, desc, 60, ay - 30, 390, st(9.5, color=TEXT_MUTED, leading=13))
        ay -= 48

    # O'ng: 6 oylik Roadmap
    draw_card(c, 490, 62, 430, 360, fill=BG_CARD, accent_top=EMERALD)
    draw_para(c, "6 oylik rivojlanish xaritasi", 510, 400, 390, st(14, bold=True, color=EMERALD))
    phases = [
        ("1–2-oy", "Masshtab va Bazani ko'chirish", "PostgreSQL + Redis kesh, Docker konteynerizatsiya, RTSP IP-kamera ulagichi.", CYAN),
        ("3–4-oy", "Ekotizim va Xabarnomalar", "Telegram-bot (ota-onalarga kelish/ketish xabari), HEMIS / kundalik tizimlar bilan API.", EMERALD),
        ("5-oy", "Kengaytirilgan Pilot", "2–3 ta ta'lim muassasasida (1,000+ talaba) real sharoitda sinov va optimizatsiya.", INDIGO),
        ("6-oy", "Tijoratlashtirish (SaaS / B2B)", "Bulutli ko'p muassasali versiya, litsenziya boshqaruvi va sotuvga chiqish.", AMBER),
    ]
    py = 360
    for term, ttl, desc, col in phases:
        draw_card(c, 510, py - 66, 390, 64, fill=BG_CARD_ALT, accent_left=col, radius=8)
        draw_para(c, f"<font color='{col.hexval()}'><b>{term}:</b></font> {ttl}", 526, py - 10, 360, st(11, bold=True, color=TEXT_MAIN))
        draw_para(c, desc, 526, py - 30, 360, st(9.5, color=TEXT_MUTED, leading=13))
        py -= 76
    finish_slide(c)


def slide_15_cta(c):
    draw_bg(
        c, 15, 15, "14 • Xulosa va Hamkorlik taklifi",
        "Startapp 1-o'rin: ta'limda shaffoflik va xavfsizlikning yangi standarti",
        "Tayyor MVP + 41 ta test + aniq 50 mln so'm grant rejasi — g'oliblik uchun kuchli paket.",
    )
    draw_card(c, 40, 156, 540, 260, fill=BG_CARD, accent_top=EMERALD)
    draw_para(c, "Nega biz bilan hamkorlik qilish foydali?", 60, 394, 500, st(15, bold=True, color=EMERALD))
    reasons = [
        "• <b>Startapp uchun tayyor MVP:</b> Kod bazasi, AI modeli, Anti-Spoofing, PDF hisobotlar va 41 ta test allaqachon ishlayapti.",
        "• <b>Katta bozor (B2B / Davlat / Xususiy):</b> O'zbekistondagi yuzlab OTM, texnikum, maktab va xususiy o'quv markazlari.",
        "• <b>Moslashuvchan biznes model:</b> Har bir xona yoki talaba soniga qarab oylik SaaS obuna yoki muassasa litsenziyasi.",
        "• <b>Mahalliy muammolarga aniq yechim:</b> Kunduzgi/sirtqi muddatlar, sinf-koridor nazorati va o'zbek tilidagi rasmiy hisobotlar.",
    ]
    ry = 358
    for r in reasons:
        h = draw_para(c, r, 60, ry, 500, st(10.5, color=TEXT_MAIN, leading=15))
        ry -= h + 14

    # O'ng: Keyingi qadamlar
    draw_card(c, 600, 156, 320, 260, fill=BG_CARD_ALT, stroke=CYAN, radius=14)
    draw_para(c, "KEYINGI QADAMLAR", 620, 394, 280, st(12, bold=True, color=CYAN))
    steps = [
        ("1. Jonli Demo", "15 daqiqalik real kamera va video fayl sinovini ko'rish."),
        ("2. 50 mln so'm grant rejasi", "Har bir so'mning qayerga ishlatilishini tasdiqlash."),
        ("3. 6 oyda pilotdan bozorga", "2–3 ta muassasa, 1,000+ talaba va SaaS sotuvga chiqish."),
    ]
    sy = 354
    for t, d in steps:
        draw_para(c, t, 620, sy, 280, st(12, bold=True, color=TEXT_MAIN))
        h = draw_para(c, d, 620, sy - 18, 280, st(10, color=TEXT_MUTED, leading=14))
        sy -= h + 32

    draw_card(c, 40, 58, W - 80, 76, fill=colors.HexColor("#0E223A"), stroke=CYAN, radius=12)
    draw_para(
        c,
        "Startapp jamoasi: loyiha bo'yicha jonli demo va 50 mln so'm grant rejasiga tayyormiz!",
        60, 114, W - 120, st(15, bold=True, color=TEXT_MAIN, align=TA_CENTER),
    )
    draw_para(
        c,
        "Aqlli Video Davomat va Kampus Monitoring Tizimi  •  2026",
        60, 88, W - 120, st(10.5, color=CYAN, align=TA_CENTER),
    )
    finish_slide(c)


def build_pdf():
    register_fonts()
    c = canvas.Canvas(str(PDF_PATH), pagesize=(W, H))
    c.setTitle("Aqlli Video Davomat — Startapp 1-o'rin uchun 15 slaydli taqdimot")
    c.setAuthor("Video Davomat Loyihasi")
    slides = [
        slide_01_cover,
        slide_02_problem,
        slide_03_solution,
        slide_04_features,
        slide_05_architecture,
        slide_06_ai_matching,
        slide_07_security,
        slide_08_multicam,
        slide_09_presence,
        slide_10_schedule,
        slide_11_reports,
        slide_12_traction,
        slide_13_comparison,
        slide_14_budget_roadmap,
        slide_15_cta,
    ]
    for fn in slides:
        fn(c)
    c.save()
    return len(slides)


# ------------------ Interaktiv HTML taqdimot ------------------

HTML_TEMPLATE = """<!doctype html>
<html lang="uz">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aqlli Video Davomat — Startapp 1-o'rin uchun 15 slayd</title>
<style>
  :root {
    --bg: #070d19;
    --surface: #111b30;
    --surface-2: #16233e;
    --border: #223457;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --dim: #64748b;
    --cyan: #38bdf8;
    --emerald: #22c55e;
    --indigo: #818cf8;
    --amber: #f59e0b;
    --rose: #f43f5e;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; height: 100%; background: #040812; color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    overflow: hidden;
  }
  .stage {
    height: 100vh; width: 100vw; display: flex; flex-direction: column;
    align-items: center; justify-content: center; padding: 14px 18px 62px;
  }
  .deck {
    position: relative;
    width: min(96vw, calc((100vh - 86px) * 16 / 9));
    aspect-ratio: 16 / 9;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 18px;
    overflow: hidden;
    box-shadow: 0 28px 80px rgba(0,0,0,0.65);
  }
  .slide {
    position: absolute; inset: 0; padding: 26px 42px 44px;
    display: flex; flex-direction: column;
    opacity: 0; pointer-events: none; transform: translateX(24px);
    transition: opacity .28s ease, transform .28s ease;
    background:
      radial-gradient(circle at 92% 8%, rgba(56,189,248,0.11), transparent 36%),
      radial-gradient(circle at 8% 92%, rgba(34,197,94,0.08), transparent 34%),
      var(--bg);
  }
  .slide.active { opacity: 1; pointer-events: auto; transform: translateX(0); }
  .s-top {
    display: flex; justify-content: space-between; align-items: center;
    padding-bottom: 10px; border-bottom: 1px solid rgba(34,52,87,.7); margin-bottom: 14px;
    font-size: 12px; font-weight: 700; letter-spacing: .06em;
  }
  .s-top .sec { color: var(--cyan); text-transform: uppercase; }
  .s-top .num { color: var(--dim); font-variant-numeric: tabular-nums; }
  h1.title { margin: 0 0 6px; font-size: clamp(20px, 2.3vw, 30px); line-height: 1.2; }
  p.sub { margin: 0 0 18px; color: var(--muted); font-size: clamp(12px, 1.15vw, 15px); }
  .body { flex: 1; display: flex; flex-direction: column; gap: 14px; min-height: 0; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; flex: 1; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; flex: 1; }
  .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; flex: 1; }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 16px 18px; display: flex; flex-direction: column; gap: 8px;
    position: relative; overflow: hidden;
  }
  .card.alt { background: var(--surface-2); }
  .card.top-cyan::before, .card.top-emerald::before, .card.top-indigo::before,
  .card.top-amber::before, .card.top-rose::before {
    content: ""; position: absolute; top: 0; left: 0; right: 0; height: 4px;
  }
  .card.top-cyan::before { background: var(--cyan); }
  .card.top-emerald::before { background: var(--emerald); }
  .card.top-indigo::before { background: var(--indigo); }
  .card.top-amber::before { background: var(--amber); }
  .card.top-rose::before { background: var(--rose); }
  .card.left-cyan { border-left: 4px solid var(--cyan); }
  .card.left-emerald { border-left: 4px solid var(--emerald); }
  .card.left-indigo { border-left: 4px solid var(--indigo); }
  .card.left-amber { border-left: 4px solid var(--amber); }
  .card.left-rose { border-left: 4px solid var(--rose); }
  .pill {
    display: inline-block; align-self: flex-start; padding: 4px 11px; border-radius: 999px;
    font-size: 11px; font-weight: 700; letter-spacing: .04em;
    border: 1px solid currentColor; background: rgba(56,189,248,.1);
  }
  .c-cyan { color: var(--cyan); }
  .c-emerald { color: var(--emerald); }
  .c-indigo { color: var(--indigo); }
  .c-amber { color: var(--amber); }
  .c-rose { color: var(--rose); }
  .card h3 { margin: 0; font-size: clamp(14px, 1.3vw, 17px); }
  .card p, .card li { margin: 0; color: var(--muted); font-size: clamp(11px, 1.02vw, 13.5px); line-height: 1.48; }
  .card ul { margin: 0; padding-left: 16px; display: flex; flex-direction: column; gap: 6px; }
  .kpi-val { font-size: clamp(22px, 2.5vw, 34px); font-weight: 800; line-height: 1.1; }
  .hero { display: grid; grid-template-columns: 1.35fr 1fr; gap: 24px; flex: 1; align-items: center; }
  .hero h1 { font-size: clamp(26px, 3.2vw, 42px); line-height: 1.15; margin: 12px 0; }
  .formula {
    background: #091224; border: 1px solid var(--emerald); border-radius: 10px;
    padding: 12px 14px; text-align: center; font-weight: 700; color: var(--emerald);
    font-size: clamp(12px, 1.15vw, 15px);
  }
  .cam-sim {
    background: #060b14; border: 1.5px solid var(--emerald); border-radius: 12px;
    padding: 12px; height: 170px; position: relative;
  }
  .face-box {
    position: absolute; border: 2px solid var(--emerald); border-radius: 4px;
  }
  .face-box span {
    position: absolute; top: -20px; left: -2px; background: var(--emerald); color: #051210;
    font-size: 10px; font-weight: 800; padding: 2px 6px; border-radius: 3px; white-space: nowrap;
  }
  .face-box.b2 { border-color: var(--cyan); }
  .face-box.b2 span { background: var(--cyan); }
  table.cmp { width: 100%; border-collapse: collapse; font-size: clamp(11px, 1vw, 13px); }
  table.cmp th, table.cmp td {
    padding: 9px 12px; border: 1px solid var(--border); text-align: left;
  }
  table.cmp th { background: #152442; color: var(--text); }
  table.cmp td { background: var(--surface); color: var(--muted); }
  table.cmp th:last-child, table.cmp td:last-child {
    background: #0f2828; color: var(--emerald); font-weight: 700;
  }
  .bar-wrap { background: #1b2b4b; height: 9px; border-radius: 99px; overflow: hidden; margin: 4px 0; }
  .bar-fill { height: 100%; border-radius: 99px; }
  .budget-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; }
  .budget-grid b { font-size: clamp(10px, .92vw, 12px); }
  .budget-grid p { font-size: clamp(9px, .82vw, 11px); line-height: 1.35; }
  .s-foot {
    position: absolute; bottom: 12px; left: 42px; right: 42px;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 11px; color: var(--dim); border-top: 1px solid rgba(34,52,87,.7); padding-top: 8px;
  }
  .prog { width: 180px; height: 4px; background: #1b2b4b; border-radius: 99px; overflow: hidden; }
  .prog > i { display: block; height: 100%; background: var(--cyan); }

  /* Boshqaruv paneli */
  .controls {
    position: fixed; bottom: 12px; left: 50%; transform: translateX(-50%);
    display: flex; gap: 8px; align-items: center; z-index: 20;
    background: rgba(17,27,48,.92); border: 1px solid var(--border);
    padding: 6px 12px; border-radius: 999px; backdrop-filter: blur(8px);
  }
  .controls button, .controls a.dl-btn {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 14px; font-size: 12.5px; cursor: pointer; font-weight: 600;
    text-decoration: none; display: inline-flex; align-items: center;
  }
  .controls button:hover, .controls a.dl-btn:hover { border-color: var(--cyan); color: var(--cyan); }
  .controls a.dl-btn { border-color: var(--emerald); color: var(--emerald); }
  .controls .counter { font-size: 12.5px; color: var(--muted); padding: 0 8px; font-variant-numeric: tabular-nums; }

  /* Grid ko'rish rejimi */
  body.overview .stage { padding: 20px; overflow: auto; display: block; height: auto; }
  body.overview { overflow: auto; }
  body.overview .deck {
    width: 100%; max-width: 1400px; margin: 0 auto 70px; aspect-ratio: auto;
    display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 16px;
    background: transparent; border: 0; box-shadow: none; overflow: visible;
  }
  body.overview .slide {
    position: relative; opacity: 1; pointer-events: auto; transform: none;
    aspect-ratio: 16 / 9; border: 1px solid var(--border); border-radius: 12px; cursor: pointer;
    padding: 14px 18px 26px;
  }
  body.overview .slide:hover { border-color: var(--cyan); }
  body.overview .s-foot { display: none; }

  @media print {
    html, body { overflow: visible; height: auto; background: var(--bg); }
    .controls { display: none !important; }
    .stage { padding: 0; display: block; height: auto; }
    .deck { width: 100%; aspect-ratio: auto; border: 0; box-shadow: none; }
    .slide {
      position: relative; opacity: 1 !important; transform: none !important;
      page-break-after: always; break-after: page; height: 100vh; width: 100vw;
    }
  }
</style>
</head>
<body>
<div class="stage">
  <div class="deck" id="deck">

    <!-- 1 -->
    <section class="slide active" data-sec="Muqova">
      <div class="hero">
        <div>
          <span class="pill c-cyan">STARTAPP • 1-O'RIN UCHUN TAQDIMOT • EDTECH &amp; AI</span>
          <h1>Aqlli Video Davomat va Kampus Monitoring Tizimi</h1>
          <p class="sub">Startapp uchun 1-o'rinlik yechim: oddiy veb-kameralar orqali 100+ talabani real vaqtda tanish, soxta rasm/ekranlarni bloklash, xona-koridor harakatini kuzatish va avtomatik hisobot shakllantirish platformasi.</p>
          <div class="grid-3">
            <div class="card top-cyan"><div class="kpi-val c-cyan">100+</div><p>Parallel yuz tanish</p></div>
            <div class="card top-emerald"><div class="kpi-val c-emerald">4 qatlam</div><p>Anti-Spoofing himoya</p></div>
            <div class="card top-indigo"><div class="kpi-val c-indigo">1-o'rin</div><p>Startapp maqsadi</p></div>
          </div>
        </div>
        <div class="card alt">
          <strong class="c-cyan" style="font-size:12px;letter-spacing:.05em">ISHLAB TURGAN TIZIM HOLATI</strong>
          <div class="cam-sim">
            <div class="face-box" style="left:22px;top:48px;width:74px;height:86px"><span>Aliyev V. ✓ Keldi</span></div>
            <div class="face-box b2" style="left:165px;top:56px;width:68px;height:78px"><span>Karimova M. ✓ Jonli</span></div>
          </div>
          <ul>
            <li><b>Pilot bazada:</b> 133 ta talaba (80 ta yuz profili)</li>
            <li><b>Avtomatik testlar:</b> 41 ta test — 100% OK</li>
            <li><b>Jadval va davomat:</b> 38 slot • 252 qayd</li>
            <li><b>PDF hisobotlar:</b> Kunlik / Haftalik / Semestr</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 2 -->
    <section class="slide" data-sec="01 • Muammo va ehtiyoj">
      <h1 class="title">An'anaviy davomatda 4 ta tizimli yo'qotish</h1>
      <p class="sub">Ta'lim muassasalari va o'quv markazlarida nazorat qo'lda yoki eskirgan usullarda qolib ketmoqda.</p>
      <div class="grid-2">
        <div class="card left-rose"><span class="pill c-rose">MUAMMO 01</span><h3>Vaqt yo'qotilishi</h3><p>Har bir dars boshida 5–10 daqiqa qo'lda yo'qlama qilishga ketadi. Yiliga bir guruhda o'nlab soat dars vaqti yo'qoladi.</p></div>
        <div class="card left-amber"><span class="pill c-amber">MUAMMO 02</span><h3>Soxta davomat xavfi</h3><p>Qog'oz jurnalda bir talaba o'rniga boshqasi belgilashi, oddiy foto/video tizimlarda esa telefon ekranidan rasm ko'rsatib aldash mumkin.</p></div>
        <div class="card left-indigo"><span class="pill c-indigo">MUAMMO 03</span><h3>Dars paytidagi nazoratsizlik</h3><p>Talaba dars boshida ko'rinib, 10 daqiqadan so'ng xonadan chiqib ketsa yoki boshqa xonada yursa, standart tizimlar buni bilmaydi.</p></div>
        <div class="card left-cyan"><span class="pill c-cyan">MUAMMO 04</span><h3>Hisobot va integratsiya kechikishi</h3><p>Qog'oz va Excel jadvallarini umumlashtirish ko'p mehnat talab qiladi, dekanat va ota-onalarga ma'lumot kech yetib boradi.</p></div>
      </div>
    </section>

    <!-- 3 -->
    <section class="slide" data-sec="02 • Yechim konsepsiyasi">
      <h1 class="title">Yagona veb-platforma: Kamera → AI Tahlil → Nazorat → Hisobot</h1>
      <p class="sub">Maxsus qimmat apparat terminallarisiz, istalgan kompyuter va oddiy kamera orqali to'liq avtomatlashtirish.</p>
      <div class="body">
        <div class="grid-4">
          <div class="card top-cyan"><h3 class="c-cyan">1. Kiritish</h3><p>Talaba/ustoz yuzi 5 ta kadr yoki rasm orqali 1 daqiqada bazaga kiritiladi.</p></div>
          <div class="card top-emerald"><h3 class="c-emerald">2. Jonli aniqlash</h3><p>Kiosk yoki o'qituvchi kamerasi bir vaqtda 40–150 yuzni ajratib, jonlilikni tekshiradi.</p></div>
          <div class="card top-indigo"><h3 class="c-indigo">3. Aqlli qayd</h3><p>Jadval, xona va koridor kameralari solishtirilib davomat hamda harakat tarixi yoziladi.</p></div>
          <div class="card top-amber"><h3 class="c-amber">4. Tayyor hisobot</h3><p>Real-vaqt tablo va bir bosishda Kunlik, Haftalik, Semestrlik PDF hujjatlar chiqadi.</p></div>
        </div>
        <div class="card alt">
          <h3 class="c-cyan">Nima uchun aynan shu yechim?</h3>
          <ul>
            <li><b>Apparatsiz iqtisod:</b> $500–$1,500 lik turniket va biometrik terminallar o'rniga oddiy USB/IP kameralar ishlaydi.</li>
            <li><b>100% brauzerda AI:</b> Yuzni aniqlash foydalanuvchi qurilmasida (Edge) bajariladi — serverga og'ir video oqimi yuklanmaydi.</li>
            <li><b>Tashqi internetga bog'liq emas:</b> Ichki tarmoqda (LAN) barqaror ishlaydi, kechikish minimal.</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 4 -->
    <section class="slide" data-sec="03 • Tizim modullari">
      <h1 class="title">Loyihaning 6 ta asosiy funksional moduli</h1>
      <p class="sub">Talaba kirishidan tortib rahbariyat hisobotigacha bo'lgan barcha jarayonlar yagona tizimda.</p>
      <div class="grid-3">
        <div class="card top-cyan"><h3 class="c-cyan">Video Kiosk (Ko'p kamerali)</h3><p>Bir ekranda bir nechta sinf va koridor kameralari, navbatsiz ommaviy qabul, zaxira PIN kirish.</p></div>
        <div class="card top-emerald"><h3 class="c-emerald">Video Fayldan Davomat</h3><p>Yozib olingan MP4/WebM/MOV dars videosini yuklab, 150 tagacha yuzni avtomatik tahlil qilish.</p></div>
        <div class="card top-rose"><h3 class="c-rose">Anti-Spoofing Himoya</h3><p>Ko'z yumib-ochish (EAR), 3D bosh burish, telefon ekrani ramkasi va harakatsiz rasmni aniqlash.</p></div>
        <div class="card top-indigo"><h3 class="c-indigo">Talabani Topish &amp; Harakat</h3><p>Sinfga kirish, chiqib ketish, qaytish va boshqa xonada yurish holatlarini vaqti bilan qayd etish.</p></div>
        <div class="card top-amber"><h3 class="c-amber">Moslashuvchan Jadval</h3><p>Semestrlar, kun/vaqt kesishuvi, umumiy ma'ruza va kunduzgi/sirtqi oqimlar uchun muddat (valid_from/until).</p></div>
        <div class="card top-cyan"><h3 class="c-cyan">Tablo va PDF Hisobotlar</h3><p>Jonli statistika paneli, sababli belgilash, kunlik, haftalik va semestrlik tayyor PDF jadvallar.</p></div>
      </div>
    </section>

    <!-- 5 -->
    <section class="slide" data-sec="04 • Texnologik arxitektura">
      <h1 class="title">Edge AI + Django Backend gibrid arxitekturasi</h1>
      <p class="sub">Og'ir neyrotarmoq hisoblashlari brauzerda, tezkor qidiruv va biznes mantiq serverda bajariladi.</p>
      <div class="body">
        <div class="grid-3">
          <div class="card top-cyan">
            <h3 class="c-cyan">1. Mijoz qatlami (Edge AI)</h3>
            <ul>
              <li>@vladmandic/face-api (1.7.12)</li>
              <li>TensorFlow.js: WebGL → WASM → CPU zaxira</li>
              <li>SSD MobileNetV1 / TinyFaceDetector</li>
              <li>68-nuqtali Landmark + 128D Deskriptor</li>
              <li>DavomatLiveness (JS anti-spoofing)</li>
              <li>Video emas, faqat 128 ta son uzatiladi</li>
            </ul>
          </div>
          <div class="card top-emerald">
            <h3 class="c-emerald">2. Server qatlami (Backend)</h3>
            <ul>
              <li>Python + Django 6.1 (CBV &amp; Mixins)</li>
              <li>scikit-learn NearestNeighbors (FaceIndex)</li>
              <li>Keshlangan ko'p namunali vektor qidiruv</li>
              <li>attendance_service: jadval, xona, harakat</li>
              <li>SecurityHeadersMiddleware (CSP, CORP)</li>
              <li>Rate limit (600 so'rov/daq) &amp; Brute-force</li>
            </ul>
          </div>
          <div class="card top-indigo">
            <h3 class="c-indigo">3. Ma'lumot va Hisobot</h3>
            <ul>
              <li>RDBMS ORM (SQLite → PostgreSQL tayyor)</li>
              <li>Guruh, Semestr, DarsJadvali, Dars</li>
              <li>Student, Attendance, Sababli, CameraSighting</li>
              <li>StudentPresence &amp; StudentMovementEvent</li>
              <li>WrongRoomSighting (boshqa xona nazorati)</li>
              <li>ReportLab PDF generator</li>
            </ul>
          </div>
        </div>
        <div class="card alt"><p><b>Tarmoq tejamkorligi:</b> Full-HD video oqimi (~4 Mbps) o'rniga serverga faqat 128 o'lchamli vektor (~1.5 KB JSON) yuboriladi — bitta oddiy server o'nlab xonalarni ko'tara oladi.</p></div>
      </div>
    </section>

    <!-- 6 -->
    <section class="slide" data-sec="05 • Sun'iy intellekt va biometrika">
      <h1 class="title">Yuqori aniqlikdagi yuz tanish va o'z-o'zini yangilash</h1>
      <p class="sub">Talabalar ko'rinishi, yorug'lik va rakurs o'zgarganda ham tizim barqaror taniydi.</p>
      <div class="grid-2">
        <div class="card top-cyan">
          <h3 class="c-cyan">Matematik model va chegaralar</h3>
          <div class="card alt left-cyan"><b>128-o'lchamli vektor</b><p>Har bir yuz Evklid fazosida 128 ta float qiymat bilan kodlanadi.</p></div>
          <div class="card alt left-emerald"><b>THRESHOLD = 0.59 (Ustoz: 0.57)</b><p>Minimal masofa chegarasi — begona shaxsni adashib tanishni kamaytiradi.</p></div>
          <div class="card alt left-indigo"><b>MARGIN = 0.05</b><p>Eng yaqin va 2-yaqin nomzod orasidagi minimal farq — o'xshashlarda xato bo'lmaydi.</p></div>
          <div class="card alt left-amber"><b>Ko'p namunali profil (5+1)</b><p>5 ta turli rakursdagi kadr + asosiy vektor (face_samples) saqlanadi.</p></div>
        </div>
        <div class="card top-emerald">
          <h3 class="c-emerald">85% / 15% Avtomatik Yuz Moslashuvi</h3>
          <p>Talaba sochini oldirsa, ko'zoynak taqsa yoki yorug'lik o'zgarsa, tizim faqat juda ishonchli tanishda (masofa ≤ 0.42 va farq ≥ 0.12) bazadagi vektorni yangilaydi:</p>
          <div class="formula">Yangi vektor = 0.85 × Eski vektor + 0.15 × Yangi kadr</div>
          <h3 style="margin-top:8px">Tezkor qidiruv: scikit-learn NearestNeighbors</h3>
          <ul>
            <li><b>FaceIndex</b> barcha vektorlarni xotirada keshlab, 40–150 yuzni millisekundlarda moslashtiradi.</li>
            <li>Django signallari (post_save/post_delete) kesh versiyasini darhol yangilaydi.</li>
            <li>Guruhsiz talabalar avtomatik chetlatiladi — noto'g'ri tanishga xalaqit bermaydi.</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 7 -->
    <section class="slide" data-sec="06 • Xavfsizlik va Anti-Spoofing">
      <h1 class="title">4 qatlamli jonlilik himoyasi — rasm va telefonni bloklash</h1>
      <p class="sub">Tizim nafaqat yuzni taniydi, balki kamera qarshisida tirik inson turganini ham isbotlaydi.</p>
      <div class="body">
        <div class="grid-4">
          <div class="card top-cyan"><span class="pill c-cyan">1-QATLAM</span><h3>Ko'z yumib-ochish (EAR)</h3><p>Ko'z ochiqligi nisbati kamida 20% pasayishi (>= 0.036) kuzatiladi. Qattiq rejimda majburiy.</p></div>
          <div class="card top-emerald"><span class="pill c-emerald">2-QATLAM</span><h3>3D Bosh burish</h3><p>Uzoq masofada bosh burilishi (yaw >= 0.095 / pitch >= 0.085) va yuz nuqtalari 3D deformatsiyasi (>= 0.035) tekshiriladi.</p></div>
          <div class="card top-rose"><span class="pill c-rose">3-QATLAM</span><h3>Telefon ekrani detektori</h3><p>Yuz atrofidagi parallel vertikal/gorizontal ramka chiziqlarini (detectPhoneScreen) aniqlab ekranni rad etadi.</p></div>
          <div class="card top-amber"><span class="pill c-amber">4-QATLAM</span><h3>Harakatsiz piksel tahlili</h3><p>Yuz sohasi piksellarining o'zgarishi (avgPixelDiff < 0.35) va geometriya o'zgarmasligini aniqlab suratni bloklaydi.</p></div>
        </div>
        <div class="card alt"><p><b>Qo'shimcha kiberxavfsizlik:</b> Zaxira PIN kiritishda brute-force himoyasi (5 xato urinish → 5 daqiqa IP blok), qat'iy CSP, Permissions-Policy (camera=(self)), CSRF himoyasi va ustoz roli izolyatsiyasi.</p></div>
      </div>
    </section>

    <!-- 8 -->
    <section class="slide" data-sec="07 • Ko'p kamerali Kiosk va Video tahlil">
      <h1 class="title">Bir vaqtda ko'p kamera va 150 tagacha yuzni ommaviy tahlil</h1>
      <p class="sub">Navbatsiz kirish (Kiosk) va yozib olingan dars videolaridan avtomatik davomat olish.</p>
      <div class="grid-2">
        <div class="card top-cyan">
          <h3 class="c-cyan">Jonli Kiosk Rejimi (/)</h3>
          <ul>
            <li><b>Yonma-yon kamera gridi:</b> Bitta kompyuterga ulangan bir nechta USB/IP kamerani parallel boshqarish.</li>
            <li><b>Rol va xona bog'lash:</b> Har bir kameraga xona (G-5, G-7) va rol (Sinf xonasi yoki Koridor) biriktiriladi.</li>
            <li><b>Virtual kamera filtri:</b> OBS, ManyCam kabi virtual kameralarni avtomatik chetlab, haqiqiy kamerani tanlaydi.</li>
            <li><b>Keshlangan takror nazorati:</b> Bir marta o'tgan talaba dars tugaguncha qayta so'rov yubormaydi.</li>
            <li><b>Zaxira PIN + Paket:</b> Bitta so'rovda 40 tagacha yuz va 600 so'rov/daqiqa tezlik.</li>
          </ul>
        </div>
        <div class="card top-emerald">
          <h3 class="c-emerald">Ustoz Video Davomati (/video-attendance/)</h3>
          <ul>
            <li><b>Ikki rejim:</b> Jonli ko'p kamera oqimi YOKI tayyor video fayl (MP4, WebM, MOV) yuklash.</li>
            <li><b>150 yuz/paket:</b> Katta auditoriya va oqim ma'ruzalari uchun videoni kadrma-kadr skanerlab barcha talabalarni ajratadi.</li>
            <li><b>Guruh kesimida tahlil:</b> Ustoz faqat o'z guruhi yoki barcha guruhlar kesimida avtomatik belgilaydi.</li>
            <li><b>Harakat va xona qaydnomasi:</b> Video fayl tahlili ham CameraSighting va StudentPresence jurnallariga yoziladi.</li>
            <li><b>Jonli natija jadvali:</b> Yangi kelganlar, allaqachon o'tganlar va rad etilgan soxta kadrlar hisoblagichi.</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 9 -->
    <section class="slide" data-sec="08 • Xona nazorati va Talabani topish">
      <h1 class="title">Sinf, Koridor va Boshqa xona harakatlarini jonli kuzatish</h1>
      <p class="sub">Talaba darsda haqiqatan qatnashdimi yoki koridor/boshqa xonada yuribdimi — tizim aniq ko'rsatadi.</p>
      <div class="grid-3">
        <div class="card top-amber">
          <h3 class="c-amber">Noto'g'ri xona nazorati</h3>
          <p>Agar guruh jadvali G-6 xonada bo'lsa-yu, talaba G-7 xona kamerasiga tushsa:</p>
          <ul>
            <li>Davomat yozilmaydi!</li>
            <li>WrongRoomSighting qayd etiladi.</li>
            <li>Tablo va O'tmaganlar ro'yxatida ogohlantirish chiqadi.</li>
            <li>O'z xonasiga kirishi bilan davomat yoziladi va ogohlantirish o'chadi.</li>
          </ul>
        </div>
        <div class="card top-cyan">
          <h3 class="c-cyan">Sinf ↔ Koridor harakati</h3>
          <p>Sinf va koridor kameralari birgalikda ishlaydi:</p>
          <ul>
            <li>Sinf kamerasi → <b>Kirdi</b> (in_room).</li>
            <li>Koridor kamerasi → <b>Chiqdi</b> (out_room).</li>
            <li>Koridor kamerasi ko'rmasa ham 60 sek ko'rinmasa timeout orqali <b>Chiqdi</b> belgilanadi.</li>
            <li>Qaytganda tashqarida bo'lgan daqiqalar hisoblanadi.</li>
          </ul>
        </div>
        <div class="card top-emerald">
          <h3 class="c-emerald">Talabani topish (/locate/)</h3>
          <p>Rahbariyat va ustozlar uchun tezkor qidiruv:</p>
          <ul>
            <li>Ism, PIN, guruh va xona bo'yicha qidirish.</li>
            <li>Talaba oxirgi marta qaysi kamera va xonada ko'ringanini ko'rish.</li>
            <li>Kunlik to'liq <b>harakat xronologiyasi</b> (kirdi / chiqdi / qaytdi, vaqt va davomiylik).</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 10 -->
    <section class="slide" data-sec="09 • Dars jadvali va Avtomatlashtirish">
      <h1 class="title">Moslashuvchan jadval: Kunduzgi, Sirtqi va Umumiy ma'ruzalar</h1>
      <p class="sub">Universitet va kollejlardagi murakkab real jadval talablari inobatga olingan.</p>
      <div class="grid-2">
        <div class="card top-amber">
          <h3 class="c-amber">Haftalik va muddatli jadval mantiqi</h3>
          <ul>
            <li><b>Kolliziya nazorati:</b> Bir vaqtda bir guruh, ustoz yoki xonaga ikki xil dars qo'yilmaydi.</li>
            <li><b>Umumiy ma'ruza (Potok):</b> Bir xil fan, xona va vaqtdagi Maruza uchun ko'p guruhni bitta ustozga qo'yish mumkin.</li>
            <li><b>Sana muddati (valid_from/valid_until):</b> Kunduzgi kurs tugab (13.12), sirtqi guruh boshlansa (14.12–26.12), bir ustoz va xonaga ketma-ket jadval biriktiriladi.</li>
            <li><b>Erta kirish oynasi (15 daq):</b> Talabalar darsdan 15 daqiqa oldin davomatdan o'ta oladi.</li>
          </ul>
        </div>
        <div class="card top-indigo">
          <h3 class="c-indigo">Darsni avtomatik yakunlash va himoya</h3>
          <ul>
            <li><b>Avtomatik qotirish (finalize_due_lessons):</b> Dars tugash vaqti o'tishi bilan kelgan, sababli va kelmaganlar hisoboti muhrlanadi.</li>
            <li><b>Tarix daxlsizligi:</b> Yakunlangan dars davomati va guruhini oddiy ustoz o'zgartira yoki o'chira olmaydi — hisobotlar shaffof qoladi.</li>
            <li><b>Mavzu va jurnal:</b> Ustoz har bir paraga mavzu yozadi, mavzular PDF hisobotlarda aks etadi.</li>
            <li><b>Cron tayyorligi:</b> manage.py finalize_lessons buyrug'i fon rejimida ham ishlaydi.</li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 11 -->
    <section class="slide" data-sec="10 • Boshqaruv va PDF hisobotlar">
      <h1 class="title">Ustoz, Dekanat va Rahbariyat uchun qulay interfeys</h1>
      <p class="sub">Yuz bilan kirishdan tortib bir bosishda chop etiladigan rasmiy PDF jadvallargacha.</p>
      <div class="body">
        <div class="grid-3">
          <div class="card top-cyan"><h3 class="c-cyan">Yuz bilan kirish (Face Login)</h3><p>Ustoz parol terib o'tirmay, kameraga qarab 15 daqiqalik xavfsiz sessiyaga kiradi.</p></div>
          <div class="card top-emerald"><h3 class="c-emerald">Davomat Tablosi (/board/)</h3><p>Kelganlar, kelmaganlar, sabablilar, hozir sinfda/tashqarida soni va noto'g'ri xona ogohlantirishlari.</p></div>
          <div class="card top-indigo"><h3 class="c-indigo">Guruhlar va Sababli belgilash</h3><p>Ustoz o'z guruhlari, PIN kodlar, yuz holatini boshqaradi va uzrli sababni bir tugma bilan belgilaydi.</p></div>
        </div>
        <div class="card alt left-emerald">
          <h3 class="c-emerald">3 xil rasmiy PDF Hisobot (ReportLab, A4 Landshaft)</h3>
          <div class="grid-3">
            <div class="card"><b>Kunlik PDF</b><p>Har bir talabaning dars vaqti, kelgan daqiqasi va holati (Keldi / Sababli / Kelmagan).</p></div>
            <div class="card"><b>Haftalik PDF</b><p>Dushanba–Yakshanba matritsasi: har kun uchun kelish vaqti va rangli holat.</p></div>
            <div class="card"><b>Semestrlik PDF</b><p>Butun semestr bo'yicha o'tilgan darslar, kelgan/sababli/kelmagan soni va davomat %.</p></div>
          </div>
        </div>
      </div>
    </section>

    <!-- 12 -->
    <section class="slide" data-sec="11 • Amaldagi natijalar">
      <h1 class="title">Loyiha g'oya bosqichida emas — ishlab turgan tayyor tizim</h1>
      <p class="sub">Haqiqiy ma'lumotlar bazasi va 41 ta avtomatlashtirilgan test bilan tasdiqlangan holat.</p>
      <div class="body">
        <div class="grid-3">
          <div class="card left-cyan"><div class="kpi-val c-cyan">133</div><p>Faol talaba (pilot bazada)</p></div>
          <div class="card left-emerald"><div class="kpi-val c-emerald">80</div><p>Biometrik yuz profili</p></div>
          <div class="card left-indigo"><div class="kpi-val c-indigo">11</div><p>Guruhlar soni</p></div>
          <div class="card left-amber"><div class="kpi-val c-amber">38</div><p>Jadval dars slotlari</p></div>
          <div class="card left-cyan"><div class="kpi-val c-cyan">252</div><p>Qayd etilgan davomatlar</p></div>
          <div class="card left-emerald"><div class="kpi-val c-emerald">41 / 41</div><p>Avtomatik testlar (100% OK)</p></div>
        </div>
        <div class="card alt" style="border-color:var(--emerald)"><p><b>Pilot tayyorlik xulosasi:</b> Tizim real dars jadvallari (kunduzgi va sirtqi), ko'p kamerali sinovlar hamda xavfsizlik testlaridan muvaffaqiyatli o'tgan — investitsiya to'g'ridan-to'g'ri masshtablashtirishga yo'naltiriladi.</p></div>
      </div>
    </section>

    <!-- 13 -->
    <section class="slide" data-sec="12 • Raqobat ustunligi va ROI">
      <h1 class="title">Nima uchun xorijiy apparat terminallaridan 90% tejamkor?</h1>
      <p class="sub">Mavjud yechimlar bilan texnik va moliyaviy taqqoslash.</p>
      <div class="body">
        <table class="cmp">
          <thead>
            <tr><th>Mezon</th><th>Qog'oz jurnal</th><th>Apparat FaceID terminal</th><th>Bizning Video Tizim</th></tr>
          </thead>
          <tbody>
            <tr><td>1 xona / kirish narxi</td><td>0 (vaqt yo'qotish)</td><td>$500 – $1,500 + montaj</td><td>~$40–$80 (oddiy kamera)</td></tr>
            <tr><td>100+ kishini birga olish</td><td>Yo'q (10 daqiqa)</td><td>Yo'q (bitta-bitta navbat)</td><td>Ha (parallel, 150 yuzgacha)</td></tr>
            <tr><td>Anti-Spoofing (rasm/ekran)</td><td>Yo'q</td><td>Qisman (qimmat modellar)</td><td>Ha (4 qatlamli jonli himoya)</td></tr>
            <tr><td>Darsdan chiqib ketish nazorati</td><td>Yo'q</td><td>Yo'q (faqat kirish)</td><td>Ha (Sinf + Koridor + Timeout)</td></tr>
            <tr><td>Noto'g'ri xonani aniqlash</td><td>Yo'q</td><td>Yo'q</td><td>Ha (WrongRoomSighting)</td></tr>
            <tr><td>PDF hisobot va mahalliy til</td><td>Qo'lda teriladi</td><td>Cheklangan / xorijiy</td><td>Ha (100% O'zbekcha, 1 klik)</td></tr>
          </tbody>
        </table>
        <div class="card alt"><p><b>ROI (Xarajatni qoplash):</b> 30 ta auditoriyali bitta kollej yoki fakultetda apparat terminallari o'rniga ushbu tizimni joriy etish kamida <b>$15,000–$35,000</b> boshlang'ich apparat xarajatini tejaydi.</p></div>
      </div>
    </section>

    <!-- 14 -->
    <section class="slide" data-sec="13 • Mablag' taqsimoti va Roadmap">
      <h1 class="title">50 mln so'm yutuq puli qayerga ishlatiladi?</h1>
      <p class="sub">Tavsiya etilgan Startapp grant byudjeti va 6 oylik amaliy bajarish bosqichlari.</p>
      <div class="grid-2">
        <div class="card top-cyan">
          <h3 class="c-cyan">Yutuq puli taqsimoti: 50 mln so'm</h3>
          <div class="budget-grid">
            <div><b>35% • 17.5 mln — Core mahsulot va masshtab</b><div class="bar-wrap"><div class="bar-fill" style="width:35%;background:var(--cyan)"></div></div><p>PostgreSQL, Redis, Docker, API va mobil kabinetga o'tish.</p></div>
            <div><b>25% • 12.5 mln — IP-kameralar va tarmoq</b><div class="bar-wrap"><div class="bar-fill" style="width:25%;background:var(--emerald)"></div></div><p>Sinf/koridor kameralari, RTSP shlyuzi, router va o'rnatish.</p></div>
            <div><b>15% • 7.5 mln — Integratsiyalar</b><div class="bar-wrap"><div class="bar-fill" style="width:15%;background:var(--indigo)"></div></div><p>Telegram/SMS, HEMIS/LMS API va ota-ona bildirishnomalari.</p></div>
            <div><b>10% • 5 mln — Pilot va o'qitish</b><div class="bar-wrap"><div class="bar-fill" style="width:10%;background:var(--amber)"></div></div><p>2–3 ta muassasada joriy etish, ustozlar treningi va qo'llab-quvvatlash.</p></div>
            <div><b>8% • 4 mln — Xavfsizlik va test</b><div class="bar-wrap"><div class="bar-fill" style="width:8%;background:var(--rose)"></div></div><p>Yuklama testi, audit, shifrlash va zaxira nusxa.</p></div>
            <div><b>7% • 3.5 mln — Marketing va zaxira</b><div class="bar-wrap"><div class="bar-fill" style="width:7%;background:var(--cyan)"></div></div><p>Demo kontent, sotuv materiali va kutilmagan xarajatlar.</p></div>
          </div>
        </div>
        <div class="card top-emerald">
          <h3 class="c-emerald">6 oylik rivojlanish xaritasi</h3>
          <div class="card alt left-cyan"><b>1–2-oy: Masshtab va Bazani ko'chirish</b><p>PostgreSQL + Redis kesh, Docker konteynerizatsiya, RTSP IP-kamera ulagichi.</p></div>
          <div class="card alt left-emerald"><b>3–4-oy: Ekotizim va Xabarnomalar</b><p>Telegram-bot (ota-onalarga kelish/ketish xabari), HEMIS / kundalik tizimlar bilan API.</p></div>
          <div class="card alt left-indigo"><b>5-oy: Kengaytirilgan Pilot</b><p>2–3 ta ta'lim muassasasida (1,000+ talaba) real sharoitda sinov va optimizatsiya.</p></div>
          <div class="card alt left-amber"><b>6-oy: Tijoratlashtirish (SaaS / B2B)</b><p>Bulutli ko'p muassasali versiya, litsenziya boshqaruvi va sotuvga chiqish.</p></div>
        </div>
      </div>
    </section>

    <!-- 15 -->
    <section class="slide" data-sec="14 • Xulosa va Hamkorlik taklifi">
      <h1 class="title">Startapp 1-o'rin: ta'limda shaffoflik va xavfsizlikning yangi standarti</h1>
      <p class="sub">Tayyor MVP + 41 ta test + aniq 50 mln so'm grant rejasi — g'oliblik uchun kuchli paket.</p>
      <div class="body">
        <div class="grid-2" style="grid-template-columns:1.45fr 1fr">
          <div class="card top-emerald">
            <h3 class="c-emerald">Nega biz bilan hamkorlik qilish foydali?</h3>
            <ul>
              <li><b>Startapp uchun tayyor MVP:</b> Kod bazasi, AI modeli, Anti-Spoofing, PDF hisobotlar va 41 ta test allaqachon ishlayapti.</li>
              <li><b>Katta bozor:</b> O'zbekistondagi yuzlab OTM, texnikum, maktab va xususiy o'quv markazlari.</li>
              <li><b>Moslashuvchan biznes model:</b> Har bir xona yoki talaba soniga qarab oylik SaaS obuna yoki muassasa litsenziyasi.</li>
              <li><b>Mahalliy muammolarga aniq yechim:</b> Kunduzgi/sirtqi muddatlar, sinf-koridor nazorati va o'zbek tilidagi rasmiy hisobotlar.</li>
            </ul>
          </div>
          <div class="card alt" style="border-color:var(--cyan)">
            <h3 class="c-cyan">KEYINGI QADAMLAR</h3>
            <p><b>1. Jonli Demo</b><br>15 daqiqalik real kamera va video fayl sinovini ko'rish.</p>
            <p><b>2. 50 mln so'm grant rejasi</b><br>Har bir so'mning qayerga ishlatilishini tasdiqlash.</p>
            <p><b>3. 6 oyda pilotdan bozorga</b><br>2–3 ta muassasa, 1,000+ talaba va SaaS sotuvga chiqish.</p>
          </div>
        </div>
        <div class="card alt" style="border-color:var(--cyan);text-align:center">
          <strong style="font-size:16px">Startapp jamoasi: loyiha bo'yicha jonli demo va 50 mln so'm grant rejasiga tayyormiz!</strong>
          <span class="c-cyan" style="font-size:12px">Aqlli Video Davomat va Kampus Monitoring Tizimi • 2026</span>
        </div>
      </div>
    </section>

  </div>
</div>

<div class="controls">
  <button id="prevBtn" type="button">← Oldingi</button>
  <span class="counter" id="counter">01 / 15</span>
  <button id="nextBtn" type="button">Keyingi →</button>
  <button id="gridBtn" type="button">Barchasi (G)</button>
  <button id="fsBtn" type="button">To'liq ekran (F)</button>
  <a class="dl-btn" href="taqdimot_15_slayd.pdf" download="taqdimot_15_slayd.pdf">PDF yuklab olish</a>
</div>

<script>
(function () {
  var slides = Array.from(document.querySelectorAll('.slide'));
  var total = slides.length;
  var cur = 0;

  slides.forEach(function (s, idx) {
    if (idx === 0) return;
    var sec = s.getAttribute('data-sec') || '';
    var top = document.createElement('div');
    top.className = 's-top';
    top.innerHTML = '<span class="sec">' + sec + '</span><span class="num">' + String(idx + 1).padStart(2, '0') + ' / ' + String(total).padStart(2, '0') + '</span>';
    s.insertBefore(top, s.firstChild);

    var foot = document.createElement('div');
    foot.className = 's-foot';
    foot.innerHTML = '<span>Aqlli Video Davomat va Kampus Monitoring Tizimi • Investitsion Taqdimot (2026)</span><div class="prog"><i style="width:' + (((idx + 1) / total) * 100).toFixed(1) + '%"></i></div>';
    s.appendChild(foot);
  });

  function show(i) {
    cur = (i + total) % total;
    slides.forEach(function (s, idx) { s.classList.toggle('active', idx === cur); });
    document.getElementById('counter').textContent = String(cur + 1).padStart(2, '0') + ' / ' + String(total).padStart(2, '0');
  }

  slides.forEach(function (s, idx) {
    s.addEventListener('click', function () {
      if (document.body.classList.contains('overview')) {
        document.body.classList.remove('overview');
        show(idx);
      }
    });
  });

  document.getElementById('prevBtn').onclick = function () { show(cur - 1); };
  document.getElementById('nextBtn').onclick = function () { show(cur + 1); };
  document.getElementById('gridBtn').onclick = function () { document.body.classList.toggle('overview'); };
  document.getElementById('fsBtn').onclick = function () {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen().catch(function () {});
    else document.exitFullscreen().catch(function () {});
  };

  document.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { e.preventDefault(); show(cur + 1); }
    else if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); show(cur - 1); }
    else if (e.key === 'g' || e.key === 'G') { document.body.classList.toggle('overview'); }
    else if (e.key === 'f' || e.key === 'F') { document.getElementById('fsBtn').click(); }
    else if (e.key === 'Escape') { document.body.classList.remove('overview'); }
  });
})();
</script>
</body>
</html>
"""


def build_html():
    HTML_PATH.write_text(HTML_TEMPLATE, encoding="utf-8")


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    count = build_pdf()
    build_html()
    print(f"Generated PDF ({count} slides): {PDF_PATH}")
    print(f"Generated HTML (15 slides): {HTML_PATH}")
