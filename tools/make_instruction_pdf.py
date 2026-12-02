"""Сборка PDF-инструкции BossVPN: python3 tools/make_instruction_pdf.py"""
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle)

NAVY = HexColor("#0B1220"); BLUE = HexColor("#3B82F6"); LBLUE = HexColor("#93C5FD")
GREY = HexColor("#64748B"); WHITE = white; ZEBRA = HexColor("#F3F6FC")

pdfmetrics.registerFont(TTFont("Manrope", "vpn_brand/fonts/Manrope.ttf"))
pdfmetrics.registerFont(TTFont("Unbounded", "vpn_brand/fonts/Unbounded.ttf"))
pdfmetrics.registerFontFamily("Manrope", normal="Manrope", bold="Unbounded",
                              italic="Manrope", boldItalic="Unbounded")

def S(**kw):
    return ParagraphStyle(kw.pop("name"), **kw)

st_brand = S(name="brand", fontName="Unbounded", fontSize=20, textColor=WHITE, leading=26)
st_sub   = S(name="sub", fontName="Manrope", fontSize=12.5, textColor=LBLUE, leading=18)
st_h     = S(name="h", fontName="Unbounded", fontSize=12, textColor=BLUE, leading=16,
             spaceBefore=10, spaceAfter=6)
st_body  = S(name="body", fontName="Manrope", fontSize=10.5, textColor=HexColor("#1F2937"),
             leading=16)
st_step  = S(name="step", fontName="Manrope", fontSize=10.5, textColor=HexColor("#1F2937"),
             leading=17)
st_th    = S(name="th", fontName="Unbounded", fontSize=9, textColor=WHITE, leading=13)
st_td    = S(name="td", fontName="Manrope", fontSize=9.5, textColor=HexColor("#1F2937"),
             leading=13.5)
st_foot  = S(name="foot", fontName="Manrope", fontSize=8.5, textColor=GREY, leading=12)

BRAND = "BossVPN"; SUPPORT = "@fr0Li"

doc = SimpleDocTemplate("docs/instruction.pdf", pagesize=A4,
                        topMargin=14*mm, bottomMargin=14*mm,
                        leftMargin=16*mm, rightMargin=16*mm,
                        title=f"Как подключить {BRAND}", author=BRAND)

head = Table([[Paragraph(f"<b>{BRAND}</b>", st_brand),
               Paragraph("Подключение за 2 минуты:<br/>установка Happ, добавление подписки, "
                         "решение частых проблем.", st_sub)]],
             colWidths=[52*mm, 120*mm])
head.setStyle(TableStyle([
    ("BACKGROUND", (0, 0), (-1, -1), NAVY),
    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ("LEFTPADDING", (0, 0), (-1, -1), 16), ("RIGHTPADDING", (0, 0), (-1, -1), 16),
    ("TOPPADDING", (0, 0), (-1, -1), 14), ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
]))

steps = [
    ("1", "Установи приложение <b>Happ</b>: iPhone — App Store, Android — Google Play, "
          "Windows — с сайта разработчика."),
    ("2", "Открой бота, раздел <b>«⚙ Мои подписки»</b> и нажми "
          "<b>«📋 Скопировать ссылку подписки»</b> — ссылка сохранится в буфере обмена."),
    ("3", "В Happ нажми <b>«+»</b> → <b>«Вставить из буфера обмена»</b> — подписка "
          "добавится сама, с трафиком и сроком."),
    ("4", "Выбери сервер (<b>Германия</b> или <b>Финляндия</b>) и нажми кнопку "
          "подключения. Готово — трафик идёт через защищённый канал."),
]
rows = [[Paragraph(f"<b>{n}</b>", S(name=f"n{n}", fontName="Unbounded", fontSize=11,
                                    textColor=BLUE, alignment=1)),
         Paragraph(t, st_step)] for n, t in steps]
step_tbl = Table(rows, colWidths=[10*mm, 158*mm])
step_tbl.setStyle(TableStyle([
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
]))

trouble = [
    [Paragraph("<b>Проблема</b>", st_th), Paragraph("<b>Решение</b>", st_th)],
    [Paragraph("Не подключается", st_td),
     Paragraph("Переключи другой сервер, включи/выключи авиарежим. Проверь, что профиль "
               "добавлен через «Добавить подписку», а не вручную.", st_td)],
    [Paragraph("Пропала ссылка", st_td),
     Paragraph("«⚙ Мои подписки» → «🔄 Обновить подписку» — бот пришлёт свежую ссылку.", st_td)],
    [Paragraph("Медленно грузит", st_td),
     Paragraph("Попробуй другой сервер: вечером нагрузка выше, смена локации помогает.", st_td)],
    [Paragraph("Новое устройство", st_td),
     Paragraph("Установи приложение и добавь ту же ссылку — лимит устройств указан в тарифе.", st_td)],
    [Paragraph("Оплатил, а ключа нет", st_td),
     Paragraph("Открой «⚙ Мои подписки». Если пусто — напиши в поддержку с номером заказа.", st_td)],
]
tr_tbl = Table(trouble, colWidths=[46*mm, 122*mm])
tr_tbl.setStyle(TableStyle([
    ("BACKGROUND", (0, 0), (-1, 0), BLUE),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, ZEBRA]),
    ("GRID", (0, 0), (-1, -1), 0.4, HexColor("#D6DEEA")),
    ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
]))

foot = Paragraph(
    f"Поддержка: <b>{SUPPORT}</b> — ответим в течение часа.<br/>"
    f"{BRAND} — быстрый и приватный доступ в интернет. Журналы посещаемых сайтов "
    f"не ведутся. Подписка обновляется автоматически; за 3 дня до окончания бот "
    f"пришлёт напоминание со скидкой на продление.", st_foot)

story = [head, Spacer(1, 8*mm),
         Paragraph("<b>Подключение за 4 шага</b>", st_h), step_tbl, Spacer(1, 4*mm),
         Paragraph("<b>Полезно знать</b>", st_h),
         Paragraph("Подписка обновляется автоматически — трафик и срок всегда актуальны. "
                   "Если срок закончился, продли в боте: за 3 дня до окончания придёт "
                   "напоминание с персональной скидкой на продление.", st_body),
         Spacer(1, 4*mm),
         Paragraph("<b>Если что-то не так</b>", st_h), tr_tbl, Spacer(1, 8*mm),
         foot]
doc.build(story)
print("PDF собран: docs/instruction.pdf")
