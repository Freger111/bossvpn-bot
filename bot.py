"""VPN-бот: покупка тарифа, оплата, выдача ключа, подписка, админка."""
from __future__ import annotations

import io
import json
import os
import random
import shutil
import sqlite3
import ssl
import string
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config, keyboards as kb  # noqa: E402
from core import payments as pay_mod  # noqa: E402
from core import server as server_mod  # noqa: E402
from core import subproxy  # noqa: E402
from core.storage import Storage  # noqa: E402

def backup_db_copy(src_path, backup_dir, keep: int = 7) -> str | None:
    """Копия базы SQLite через книжный API sqlite3 (безопасно при активной записи).

    Копия за текущий день не дублируется, файлы старше keep дней удаляются.
    Возвращает путь копии или None, если копия уже есть.
    """
    dest = Path(backup_dir) / f"bot-{time.strftime('%Y-%m-%d')}.db"
    if dest.exists():
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(dest))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    cutoff = time.strftime("%Y-%m-%d", time.gmtime(time.time() - keep * 86400))
    for name in os.listdir(dest.parent):
        if name.startswith("bot-") and name.endswith(".db"):
            day = name[4:14]
            if len(day) == 10 and day < cutoff:
                try:
                    os.remove(dest.parent / name)
                except OSError:
                    pass
    return str(dest)


LOG_FILE = config.DATA / "bot.log"


def log(*args) -> None:
    """Пишет и в консоль, и в файл data/bot.log (файл обрезается на 2 МБ)."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(a) for a in args)
    print(line)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 2_000_000:
            LOG_FILE.write_text("", encoding="utf-8")
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


POLICY = """📄 <b>Политика конфиденциальности</b>

Дата вступления в силу: <b>29 ноября 2026 г.</b>

1. <b>Общие положения</b>
Настоящая Политика определяет порядок обработки персональных данных пользователей сервиса «{brand}» (далее — Сервис), доступного через бота {support}.

2. <b>Какие данные обрабатываются</b>
• идентификатор Telegram (Telegram ID) и имя пользователя;
• сведения о подписке: дата начала и окончания, объём использованного трафика;
• платёжные данные обрабатываются платёжной системой и не хранятся в Сервисе.

3. <b>Цели обработки</b>
Данные используются исключительно для предоставления доступа к Сервису, учёта подписок и технической поддержки.

4. <b>Хранение и защита</b>
Сервис не ведёт журналы посещаемых пользователем ресурсов. Доступ к данным ограничен и используется только для работы Сервиса. Данные хранятся, пока активна подписка, и до 12 месяцев после её окончания — для решения спорных ситуаций.

5. <b>Ваши права</b>
Запросить копию или удаление своих данных можно сообщением в поддержку {support}. Удалим всё, кроме сведений, хранение которых предусмотрено законом.

6. <b>Передача данных третьим лицам</b>
Данные не передаются третьим лицам, за исключением случаев, предусмотренных законом, а также платёжным агрегаторам и серверам подключения — строго для работы Сервиса.

7. <b>Контакты</b>
По вопросам обработки данных: {support}"""

TERMS = """📄 <b>Пользовательское соглашение</b>

Дата вступления в силу: <b>29 ноября 2026 г.</b>

1. <b>Предмет соглашения</b>
Сервис «{brand}» (бот {support}) предоставляет доступ к VPN-подпискам для приватного доступа в интернет.

2. <b>Порядок предоставления</b>
Доступ предоставляется после оплаты выбранного тарифа. Ключ выдаётся автоматически после подтверждения оплаты.

3. <b>Права и обязанности</b>
Пользователь обязуется не использовать Сервис для противоправных действий, рассылки спама и сетевых атак. Запрещается передавать ключи доступа третьим лицам сверх лимита устройств, предусмотренного тарифом; при нарушении доступ может быть отключён без возврата средств.

4. <b>Оплата и возврат</b>
Стоимость указана в описании тарифов. Оплата производится через платёжные системы, доступные в боте. Если доступ не был предоставлен по вине Сервиса — возврат полный. Если услуга технически оказана, возврат по обращению в поддержку {support} производится пропорционально неиспользованному сроку.

5. <b>Ограничение ответственности</b>
Сервис предоставляется «как есть». Администрация не гарантирует бесперебойную работу и не несёт ответственности за действия третьих лиц.

6. <b>Изменение условий</b>
Соглашение может быть изменено. Актуальная версия публикуется в боте.

7. <b>Контакты</b>
Поддержка: {support}"""

PDF_HELP = Path(__file__).resolve().parent / "docs" / "instruction.pdf"

CONTACTS = """💬 <b>Контакты поддержки</b>

Поддержка: {support}

Время ответа: обычно в течение рабочего дня.

По вопросам оплаты, доступа и работы сервиса пишите в чат с ботом — оператор ответит лично."""


# ---------------------------------------------------------------- клиент Telegram
def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = "----vpn" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"'
                     f"\r\n\r\n{value}\r\n".encode("utf-8"))
    for key, (filename, data, mime) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; '
                     f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode("utf-8"))
        parts.append(data)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Telegram:
    def __init__(self, token: str, transport=None):
        self.token = token
        self.transport = transport
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, files: dict | None = None, **params) -> dict:
        if self.transport is not None:
            return self.transport(method, params, files)
        params = {k: v for k, v in params.items() if v is not None}
        url = f"{self.base}/{method}"
        last = None
        for attempt in range(5):
            try:
                if files:
                    body, ctype = _multipart(params, files)
                    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
                else:
                    req = urllib.request.Request(
                        url, data=json.dumps(params, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code in (429, 420):
                    # Telegram просит подождать — читаем retry_after и пробуем снова
                    try:
                        info = json.loads(exc.read().decode("utf-8"))
                        retry_after = int((info.get("parameters") or {}).get("retry_after") or 3)
                    except Exception:
                        retry_after = 3
                    time.sleep(min(retry_after, 60))
                else:
                    time.sleep(1 + attempt)
            except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError) as exc:
                last = exc
                time.sleep(1 + attempt)
        raise last if last else RuntimeError("telegram call failed")


def _link_port(link: str) -> int:
    """Порт из vless-ссылки (0 — порт не указан явно)."""
    try:
        return int(urllib.parse.urlparse(link).port or 0)
    except ValueError:
        return 0


# ---------------------------------------------------------------- бот
class VpnBot:
    def __init__(self, tg: Telegram, db: Storage, admins: set[int]):
        self.tg = tg
        self.db = db
        self.admins = admins
        self.offset = 0
        self.username = ""
        self.awaiting_key: dict[int, dict] = {}
        self.awaiting_broadcast: set[int] = set()
        self.awaiting_promo: set[int] = set()
        self.awaiting_review: set[int] = set()
        self.awaiting_support: set[int] = set()
        self.panel = None
        self._last_card_check = 0.0
        self._last_remind = 0.0
        self._last_review_ask = 0.0
        self._consec_errors = 0
        self._last_poll_alert = 0.0
        self._last_report_day = ""
        self._last_backup_day = ""
        self._last_backup = 0.0
        if config.PANEL_URL:
            try:
                self.panel = server_mod.Panel(config.PANEL_URL, config.PANEL_USER,
                                              config.PANEL_PASS)
            except Exception as exc:
                log("панель недоступна:", exc, "| URL:", config.PANEL_URL)

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admins

    def _ensure_panel(self):
        """Лениво подключается к панели и повторяет попытку, если стартовая не удалась."""
        if self.panel is not None:
            return self.panel
        if not config.PANEL_URL:
            return None
        try:
            self.panel = server_mod.Panel(config.PANEL_URL, config.PANEL_USER,
                                          config.PANEL_PASS)
        except Exception as exc:
            self.panel = None
            log("повторное подключение к панели не удалось:", exc)
        return self.panel

    def _fresh_key(self, old_key: str) -> str:
        """Заменяет ссылку из пула на актуальную с сервера (верный IP/домен)."""
        panel = self._ensure_panel()
        uid = server_mod.uuid_from_payload(old_key)
        if panel and uid:
            try:
                fresh = panel.fresh_link(uid)
                if fresh:
                    return fresh
            except Exception as exc:
                log("fresh_key:", exc)
        return old_key

    def hy2_links(self, payload: str) -> list[tuple[str, str]]:
        """Hysteria2-ссылки на оба сервера (UDP, быстрее VLESS)."""
        uid = server_mod.uuid_from_payload(payload)
        if not uid:
            return []
        return [
            ("🇩🇪 Германия HY2",
             f"hysteria2://{uid}:{uid}@{config.HY2_SERVER}/"
             f"?sni={config.HY2_SNI}&insecure=0#🇩🇪 Германия HY2"),
            ("🇫🇮 Финляндия HY2",
             f"hysteria2://{uid}:{uid}@{config.HY2_SERVER_FI}/"
             f"?sni={config.HY2_SNI_FI}&insecure=0#🇫🇮 Финляндия HY2"),
        ]

    def sub_url_for(self, payload: str) -> str:
        """Прямая https-ссылка подписки (Happ её принимает, в отличие от http)."""
        panel = self._ensure_panel()
        uid = server_mod.uuid_from_payload(payload)
        if panel and uid:
            try:
                client = panel.find_by_uuid(uid)
                if client and client.get("subId"):
                    return f"{config.SUB_HTTPS.rstrip('/')}/{client['subId']}"
            except Exception as exc:
                log("sub_url:", exc)
        return ""

    # ---------- отправка ----------
    def say(self, chat_id: int, text: str, markup: dict | None = None) -> dict:
        return self.tg.call("sendMessage", chat_id=chat_id, text=text[:4000],
                            parse_mode="HTML", reply_markup=markup)

    def say_photo(self, chat_id: int, path: Path, caption: str, markup: dict) -> None:
        if path.exists():
            try:
                result = self.tg.call(
                    "sendPhoto",
                    files={"photo": (path.name, path.read_bytes(), "image/png")},
                    chat_id=chat_id, caption=caption[:1000], parse_mode="HTML",
                    reply_markup=markup)
                if result.get("ok"):
                    return
            except Exception:
                pass
        self.say(chat_id, caption, markup)

    def say_document(self, chat_id: int, path: Path, caption: str, markup: dict) -> None:
        if path.exists():
            try:
                result = self.tg.call(
                    "sendDocument",
                    files={"document": (path.name, path.read_bytes(), "application/pdf")},
                    chat_id=chat_id, caption=caption[:1000], parse_mode="HTML",
                    reply_markup=markup)
                if result.get("ok"):
                    return
            except Exception:
                pass
        self.say(chat_id, caption, markup)

    def send_help_pdf(self, chat_id: int) -> None:
        self.say_document(chat_id, PDF_HELP,
                          f"📄 <b>PDF-инструкция {config.BRAND}</b>\n\n"
                          f"Подключение за 2 минуты: установка Happ, добавление подписки, "
                          f"решение частых проблем.",
                          kb.back("help", "← Инструкции"))

    def send_banner(self, chat_id: int, caption: str, markup: dict) -> None:
        if config.BANNER.exists():
            try:
                result = self.tg.call("sendPhoto",
                                      files={"photo": ("banner.png",
                                                       config.BANNER.read_bytes(),
                                                       "image/png")},
                                      chat_id=chat_id, caption=caption[:1000],
                                      parse_mode="HTML", reply_markup=markup)
                if result.get("ok"):
                    return
            except Exception as exc:
                log("send_banner:", exc)
        self.say(chat_id, caption, markup)

    # ---------- витрина ----------
    def welcome(self, chat_id: int, user_id: int, username: str = "",
                ref_id: int | None = None, source: str = "") -> None:
        self.db.ensure_user(user_id, username, ref_id, source)
        caption = (f"🛡 <b>{config.BRAND}</b> — быстрый VPN для работы и поездок\n\n"
                   f"⚡ Подключение за 2 минуты\n"
                   f"📱 iOS · Android · Windows\n"
                   f"🌍 Германия + Финляндия\n"
                   f"💰 Тарифы от 99 ₽/мес\n\n"
                   f"👇 Выбери действие")
        self.send_banner(chat_id, caption, kb.main_menu(self.is_admin(user_id)))

    def show_plans(self, chat_id: int) -> None:
        self.say(chat_id, "🛡 <b>Тарифы</b>\n\n"
                          "Выбери тариф — откроется карточка с описанием 👇",
                 kb.plans())

    def say_qr(self, chat_id: int, data: str, caption: str, markup: dict) -> None:
        """Присылает QR-код для быстрого импорта подписки."""
        try:
            import qrcode
            img = qrcode.make(data)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            result = self.tg.call(
                "sendPhoto",
                files={"photo": ("qr.png", buf.getvalue(), "image/png")},
                chat_id=chat_id, caption=caption[:1000], parse_mode="HTML",
                reply_markup=markup)
            if result.get("ok"):
                return
        except Exception as exc:
            log("say_qr:", exc)
        self.say(chat_id, caption + f"\n\n<code>{data}</code>", markup)

    def cmd_qr(self, chat_id: int, user_id: int) -> None:
        sub = self.db.sub(user_id)
        if not sub:
            self.show_sub(chat_id, user_id)
            return
        url = self.sub_url_for(sub["payload"])
        if not url:
            self.say(chat_id, "Не удалось получить ссылку подписки.",
                     kb.back("my", "← Назад"))
            return
        self.say_qr(chat_id, url,
                    "📷 <b>QR-код подписки</b>\n\n"
                    "Отсканируйте в Happ / Sing-box / любом клиенте — "
                    "подписка добавится сама.",
                    kb.back("my", "← Назад"))

    def say_card(self, chat_id: int, plan: dict, caption: str, markup: dict) -> None:
        """Рисует карточку тарифа на лету встроенными шрифтами (корректная кириллица)."""
        try:
            import brand
            acc = {"m1": (125, 211, 252), "m3": (59, 130, 246), "m6": (37, 99, 235),
                   "y1": (29, 78, 216), "p1": (129, 140, 248)}.get(
                       plan["code"], (59, 130, 246))
            img = brand.plan_card(plan["title"], f"{plan['days']} дней",
                                  f"{plan.get('gb', 0)} ГБ", kb.money(plan["price"]),
                                  accent=acc)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            result = self.tg.call(
                "sendPhoto",
                files={"photo": (f"{plan['code']}.png", buf.getvalue(), "image/png")},
                chat_id=chat_id, caption=caption[:1000], parse_mode="HTML",
                reply_markup=markup)
            if result.get("ok"):
                return
        except Exception as exc:
            log("say_card:", exc)
        self.say_photo(chat_id, config.plan_image(plan["code"]), caption, markup)

    def show_plan(self, chat_id: int, plan_code: str) -> None:
        plan = next((p for p in config.PLANS if p["code"] == plan_code), None)
        if plan is None:
            return
        left = self.db.keys_left(plan_code)
        text = (f"🛡 <b>{plan['title']}</b>\n\n"
                f"📅 {plan['days']} дней · {plan['note']}\n"
                f"⚡ REALITY · WS · TLS · Hysteria2\n"
                f"🌍 Германия + Финляндия\n\n"
                f"💳 <b>{kb.money(plan['price'])}</b>   ·   🔑 в наличии: {left}")
        self.say_card(chat_id, plan, text, kb.plan_card(plan_code))

    # ---------- покупка ----------
    def start_purchase(self, chat_id: int, user_id: int, plan_code: str) -> None:
        plan = next((p for p in config.PLANS if p["code"] == plan_code), None)
        if plan is None:
            return
        user = self.db.ensure_user(user_id)
        balance = user.get("balance") or 0
        balance_used = min(balance, plan["price"])
        price = plan["price"] - balance_used
        order_id = self.db.create_order(user_id, plan, price=price, balance_used=balance_used)
        if balance_used:
            self.db.add_balance(user_id, -balance_used)
        if price <= 0:
            # баланс покрыл тариф целиком — выдаём сразу, без СБП и ожидания админа
            self.db.set_status(order_id, "awaiting")
            self.deliver(order_id)
            return
        text = (f"🧾 <b>Заказ #{order_id}</b>\n\n"
                f"Тариф: {plan['title']}\n"
                f"Сумма: <b>{kb.money(price)}</b>")
        if balance_used:
            text += f"\n🎁 Бонусами списано: {kb.money(balance_used)}"
        text += (f"\n\nПереведите по СБП:\n"
                 f"<code>{config.PAY_SBP}</code> ({config.PAY_NAME})\n\n"
                 f"После перевода нажмите «Я оплатил» — ключ придёт автоматически.")

        markup = kb.pay_manual(order_id)
        if config.YOOKASSA_SECRET:
            markup["inline_keyboard"].insert(0, [
                {"text": "💳 Оплатить картой (ЮKassa)",
                 "callback_data": f"card:{order_id}"}])
        if config.LAVA_SECRET:
            markup["inline_keyboard"].insert(0, [
                {"text": "💳 Оплатить картой (Lava)",
                 "callback_data": f"lava:{order_id}"}])
        if config.ENOT_API_KEY:
            markup["inline_keyboard"].insert(0, [
                {"text": "💳 Оплатить картой",
                 "callback_data": f"enot:{order_id}"}])
        if config.FK_MERCHANT_ID and config.FK_SECRET1:
            markup["inline_keyboard"].insert(0, [
                {"text": "💳 Оплатить картой (FreeKassa)",
                 "callback_data": f"fk:{order_id}"}])
        self.say(chat_id, text, markup)

    def cmd_enot_payment(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            return
        if order["status"] != "new":
            self.say(chat_id, "Заказ уже обработан.")
            return
        url = pay_mod.enot_create_invoice(config.ENOT_API_KEY, config.ENOT_SHOP_ID,
                                          order["price"], order_id)
        if not url:
            self.say(chat_id, "Не удалось создать платёж. Попробуйте по СБП.",
                     kb.pay_manual(order_id))
            return
        self.db.set_charge(order_id, "enot:" + str(order_id))
        self.db.set_status(order_id, "card_pending")
        self.say(chat_id,
                 f"💳 <b>Оплата картой</b>\n\nСумма: {kb.money(order['price'])}\n\n"
                 f"Нажмите кнопку и оплатите, затем «Проверить оплату».",
                 {"inline_keyboard": [
                     [{"text": "💳 Перейти к оплате", "url": url}],
                     [{"text": "🔄 Проверить оплату",
                       "callback_data": f"checkpay:{order_id}"}],
                 ]})

    def cmd_fk_payment(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            return
        if order["status"] != "new":
            self.say(chat_id, "Заказ уже обработан.")
            return
        url = pay_mod.fk_create_link(config.FK_MERCHANT_ID, config.FK_SECRET1,
                                     order["price"], order_id, user_id)
        if not url:
            self.say(chat_id, "Не удалось создать платёж. Попробуйте по СБП.",
                     kb.pay_manual(order_id))
            return
        self.db.set_charge(order_id, f"fk:{order_id}")
        self.db.set_status(order_id, "card_pending")
        self.say(chat_id,
                 f"💳 <b>Оплата картой</b>\n\nСумма: {kb.money(order['price'])}\n\n"
                 f"Нажмите кнопку и оплатите — статус подтянется автоматически.",
                 {"inline_keyboard": [
                     [{"text": "💳 Перейти к оплате", "url": url}],
                     [{"text": "🔄 Проверить оплату",
                       "callback_data": f"checkpay:{order_id}"}],
                 ]})

    def cmd_lava_payment(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            return
        if order["status"] != "new":
            self.say(chat_id, "Заказ уже обработан.")
            return
        url = pay_mod.lava_create_invoice(config.LAVA_SHOP_ID, config.LAVA_SECRET,
                                          order["price"], order_id)
        if not url:
            self.say(chat_id, "Не удалось создать счёт. Попробуйте по СБП.",
                     kb.pay_manual(order_id))
            return
        self.db.set_charge(order_id, "lava")
        self.db.set_status(order_id, "card_pending")
        self.say(chat_id,
                 f"💳 <b>Оплата картой</b>\n\nСумма: {kb.money(order['price'])}\n\n"
                 f"Нажмите кнопку и оплатите, затем «Проверить оплату».",
                 {"inline_keyboard": [
                     [{"text": "💳 Перейти к оплате", "url": url}],
                     [{"text": "🔄 Проверить оплату",
                       "callback_data": f"checkpay:{order_id}"}],
                 ]})

    def cmd_card_payment(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            return
        if order["status"] != "new":
            self.say(chat_id, "Заказ уже обработан.")
            return
        result = pay_mod.create_payment(config.YOOKASSA_SHOP_ID, config.YOOKASSA_SECRET,
                                        order["price"], f"{config.BRAND} · {order['title']}",
                                        order_id)
        url = (result.get("confirmation") or {}).get("confirmation_url")
        pay_id = result.get("id")
        if not url or not pay_id:
            self.say(chat_id, "Не удалось создать платёж. Попробуйте по СБП.",
                     kb.pay_manual(order_id))
            return
        self.db.set_charge(order_id, pay_id)
        self.db.set_status(order_id, "card_pending")
        self.say(chat_id,
                 f"💳 <b>Оплата картой</b>\n\nСумма: {kb.money(order['price'])}\n\n"
                 f"Нажмите кнопку и оплатите, затем «Проверить оплату».",
                 {"inline_keyboard": [
                     [{"text": "💳 Перейти к оплате", "url": url}],
                     [{"text": "🔄 Проверить оплату",
                       "callback_data": f"checkpay:{order_id}"}],
                 ]})

    def check_card_payment(self, chat_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or not order.get("charge_id"):
            self.say(chat_id, "Платёж не найден.")
            return
        charge = order["charge_id"]
        if charge.startswith("enot:"):
            status = pay_mod.enot_status(config.ENOT_API_KEY, config.ENOT_SHOP_ID,
                                         str(order_id))
            if status == "paid":
                self.db.set_status(order_id, "awaiting")
                self.deliver(order_id)
                self.say(chat_id, "✅ Оплата получена, ключ выдан покупателю.")
            elif status in ("expired", "fail", "rejected"):
                self.db.set_status(order_id, "new")
                self.say(chat_id, "❌ Платёж отменён.")
            else:
                self.say(chat_id, "⏳ Оплата ещё не поступила. Попробуйте позже.")
            return
        if charge == "lava":
            status = pay_mod.lava_status(config.LAVA_SHOP_ID, config.LAVA_SECRET, order_id)
            if status == "success":
                self.db.set_status(order_id, "awaiting")
                self.deliver(order_id)
                self.say(chat_id, "✅ Оплата получена, ключ выдан покупателю.")
            elif status == "fail":
                self.db.set_status(order_id, "new")
                self.say(chat_id, "❌ Платёж отменён.")
            else:
                self.say(chat_id, "⏳ Оплата ещё не поступила. Попробуйте позже.")
            return
        if charge.startswith("fk:"):
            status = pay_mod.fk_status(config.FK_API_KEY, config.FK_MERCHANT_ID,
                                       order_id)
            if status == "paid":
                self.db.set_status(order_id, "awaiting")
                self.deliver(order_id)
                self.say(chat_id, "✅ Оплата получена, ключ выдан покупателю.")
            elif status == "fail":
                self.db.set_status(order_id, "new")
                self.say(chat_id, "❌ Платёж отменён.")
            else:
                self.say(chat_id, "⏳ Оплата ещё не поступила. Попробуйте позже.")
            return
        payment = pay_mod.get_payment(config.YOOKASSA_SHOP_ID, config.YOOKASSA_SECRET,
                                      charge[3:] if charge.startswith("yk:") else charge)
        status = pay_mod.status(payment)
        if status == "succeeded":
            self.db.set_status(order_id, "awaiting")
            self.deliver(order_id)
            self.say(chat_id, "✅ Оплата получена, ключ выдан покупателю.")
        elif status == "canceled":
            self.db.set_status(order_id, "new")
            self.say(chat_id, "❌ Платёж отменён.")
        else:
            self.say(chat_id, "⏳ Оплата ещё не поступила. Попробуйте позже.")

    def mark_paid(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            return
        if order["status"] != "new":
            self.say(chat_id, "Заказ уже обработан.")
            return
        self.db.set_status(order_id, "awaiting")
        self.say(chat_id, "✅ Заявка принята. Как только администратор подтвердит оплату — "
                          "ключ придёт в этот чат.")
        for admin in self.admins:
            try:
                self.say(admin,
                         f"🔔 <b>Новая оплата</b>\n\nЗаказ #{order_id}\n"
                         f"Тариф: {order['title']}\n"
                         f"Сумма: {kb.money(order['price'])}",
                         kb.admin_confirm(order_id))
            except Exception:
                pass

    def cancel_order(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if order and order["user_id"] == user_id and order["status"] == "new":
            self.db.set_status(order_id, "canceled")
            if order.get("balance_used"):
                self.db.add_balance(user_id, order["balance_used"])
                self.say(chat_id, f"🎁 Бонусами возвращено: {kb.money(order['balance_used'])}")
            self.say(chat_id, "Заказ отменён.")
        else:
            self.say(chat_id, "Заказ уже нельзя отменить.")

    def sync_server_sub(self, payload: str, expires_at: int,
                        rename_to: str = "", comment: str = "",
                        total_gb: int = 0, limit_ip: int = 0) -> tuple[str, str]:
        """Ставит срок, трафик, лимит устройств, имя на сервере и возвращает Happ-ссылку."""
        happ, email = "", ""
        panel = self._ensure_panel()
        if not panel:
            return happ, email
        uid = server_mod.uuid_from_payload(payload)
        if not uid:
            return happ, email
        try:
            client = panel.find_by_uuid(uid)
            if client:
                email = client.get("email") or ""
                fields = {"email": email, "enable": True}   # enable обязательно, иначе отключится
                if (client.get("expiryTime") or 0) != expires_at * 1000:
                    fields["expiryTime"] = expires_at * 1000
                if total_gb and (client.get("totalGB") or 0) != total_gb:
                    fields["totalGB"] = total_gb
                if limit_ip and (client.get("limitIp") or 0) != limit_ip:
                    fields["limitIp"] = limit_ip
                if rename_to:
                    new_email = "".join(
                        ch for ch in rename_to if ch.isalnum() or ch in "_@-")[:24] \
                        or f"client{uid[:6]}"
                    taken = any(c["email"] == new_email and c["uuid"] != uid
                                for c in panel.list_clients())
                    if taken:
                        new_email += f"-{uuid[:6]}"
                    fields["email"] = new_email
                    email = new_email
                if comment and (client.get("comment") or "") != comment:
                    fields["comment"] = comment
                if len(fields) > 1 or fields.get("email") != client.get("email"):
                    panel.update(client.get("email") or "", fields)
                happ = panel.happ_link(client["id"])
        except Exception as exc:
            log("sync_server_sub:", exc)
        return happ, email

    def deliver(self, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["status"] != "awaiting":
            return
        # пополнение баланса — без выдачи ключа
        if order["plan_code"] == "topup":
            self.db.set_status(order_id, "paid")
            self.db.add_balance(order["user_id"], order["price"])
            balance = self.db.user(order["user_id"]).get("balance") or 0
            self.say(order["user_id"],
                     f"💰 <b>Баланс пополнен</b>\n\n"
                     f"Зачислено: <b>{kb.money(order['price'])}</b>\n"
                     f"Текущий баланс: <b>{kb.money(balance)}</b>\n\n"
                     f"Баланс списывается автоматически при покупке тарифов.",
                     kb.back("menu", "← Меню"))
            return
        _load = self.server_load()
        _prefer = ""
        if _load and len(set(_load.values())) > 1:
            _best = min(_load, key=lambda k: _load[k])
            _prefer = next(((getattr(config, n, "") or "").split(":")[0]
                            for n, lbl in (("HY2_SERVER", "Германия"),
                                           ("HY2_SERVER_FI", "Финляндия"))
                            if lbl == _best and (getattr(config, n, "") or "")), "")
        key = self.db.take_key(order["plan_code"], order_id, _prefer)
        if key is None:
            self.say(order["user_id"],
                     "⚠️ Ключи для этого тарифа закончились. Администратор свяжется с вами.")
            for admin in self.admins:
                try:
                    self.say(admin,
                             f"⚠️ <b>Ключи закончились</b>\n\n"
                             f"Заказ #{order_id} · {order['title']} · "
                             f"{kb.money(order['price'])}\n"
                             f"Клиент ждёт выдачи — пополните пул.",
                             kb.admin_confirm(order_id))
                except Exception:
                    pass
            return
        key = self._fresh_key(key)
        self.db.set_status(order_id, "paid")
        expires = self.db.grant(order["user_id"], order["days"], key)
        self.db.set_setting(f"reviewask:{order['user_id']}",
                            str(int(time.time()) + config.REVIEW_ASK_DAYS * 86400))
        # реферальное вознаграждение 15% от фактически оплаченной суммы
        buyer = self.db.user(order["user_id"])
        ref_id = buyer.get("ref_id")
        if ref_id and ref_id != order["user_id"]:
            bonus = int(order["price"] * config.REF_PERCENT / 100)
            if bonus > 0:
                self.db.add_balance(ref_id, bonus)
        plan = next((p for p in config.PLANS if p["code"] == order["plan_code"]), {})
        buyer_name = buyer.get("username") or f"client{order['user_id']}"
        happ, server_name = self.sync_server_sub(
            key, expires,
            rename_to=buyer_name,
            comment=f"Заказ #{order_id} · {order['title']}",
            total_gb=plan.get("gb", 0),
            limit_ip=plan.get("devices", 0))
        lines = [f"🎉 <b>Подписка активирована!</b>\n\n"
                 f"Тариф: {order['title']}\n"
                 f"Действует до: <b>{time.strftime('%d.%m.%Y', time.localtime(expires))}</b>\n"
                 f"Трафик: <b>{plan.get('gb', 0)} ГБ</b>\n"
                 f"Устройств: <b>{plan.get('devices', 1)}</b>"]
        _key_label = self._server_aliases().get(self._payload_host(key), "")
        if _key_label:
            lines.append(f"🖥 Сервер: <b>{_key_label}</b>")
        lines.extend([
                 "\nВаш ключ (скопируйте полностью):\n"
                 f"<code>{key}</code>"])
        sub_url = self.sub_url_for(key)
        if sub_url:
            lines.append(f"\n📲 <b>Подписка</b> — вставьте эту ссылку в Happ "
                         f"(«Добавить подписку»), там виден трафик и срок:\n"
                         f"<code>{sub_url}</code>")
        elif happ:
            lines.append(f"\n📲 <b>Happ</b>:\n<code>{happ}</code>")
        hy2_list = self.hy2_links(key)
        if hy2_list:
            lines.append("\n⚡ <b>Hysteria2</b> (быстрее, UDP) — добавьте отдельными ключами в Happ:")
            for hy2_name, hy2_val in hy2_list:
                lines.append(f"{hy2_name}:\n<code>{hy2_val}</code>")
        lines.append("\nКак подключить — в разделе «📱 Инструкции».")
        copy_rows = [[{"text": "📋 Скопировать ключ", "type": "copy_text",
                       "copy_text": {"text": key}}]]
        if sub_url:
            copy_rows.append([{"text": "📋 Скопировать ссылку подписки", "type": "copy_text",
                               "copy_text": {"text": sub_url}}])
        copy_rows.append([{"text": "📱 Инструкции", "callback_data": "help"}])
        self.say(order["user_id"], "\n".join(lines), {"inline_keyboard": copy_rows})

    # ---------- пробный день ----------
    def cmd_trial(self, chat_id: int, user_id: int) -> None:
        user = self.db.ensure_user(user_id)
        if user.get("trial_used"):
            self.say(chat_id, "Пробный день уже использован. Оформите тариф 👇",
                     kb.back("plans", "🛡 Выбрать тариф"))
            return
        sub = self.db.sub(user_id)
        if sub and sub["expires_at"] > int(time.time()):
            self.say(chat_id, "У вас уже есть активная подписка.")
            return
        if config.TRIAL_DAYS <= 0:
            self.say(chat_id, "Пробный период отключён.")
            return
        key = self.db.take_key("trial", 0)
        if key is None:
            self.say(chat_id, "Пробники закончились. Загляните позже.")
            return
        key = self._fresh_key(key)
        expires = self.db.grant(user_id, config.TRIAL_DAYS, key)
        self.db.mark_trial_used(user_id)
        username = user.get("username") or f"client{user_id}"
        happ, _ = self.sync_server_sub(key, expires,
                                       rename_to=username,
                                       comment=f"Пробный день · user {user_id}",
                                       total_gb=config.TRIAL_GB, limit_ip=1)
        lines = [f"🎁 <b>Пробный день активирован!</b>\n\n"
                 f"Действует до: <b>{time.strftime('%d.%m.%Y', time.localtime(expires))}</b>\n"
                 f"Трафик: <b>{config.TRIAL_GB} ГБ</b>\n\n"
                 f"Ваш ключ:\n<code>{key}</code>"]
        sub_url = self.sub_url_for(key)
        if sub_url:
            lines.append(f"\n📲 Подписка (для Happ):\n<code>{sub_url}</code>")
        elif happ:
            lines.append(f"\n📲 Happ (одним нажатием):\n<code>{happ}</code>")
        lines.append("\nКак подключить — в разделе «📱 Инструкции».")
        self.say(chat_id, "\n".join(lines), kb.back("help", "📱 Инструкции"))

    # ---------- промокоды / подарки / баланс ----------
    def cmd_promo(self, chat_id: int, user_id: int) -> None:
        self.awaiting_promo.add(user_id)
        self.say(chat_id, "🎬 <b>Активировать промокод</b>\n\n"
                          "Пришлите код одним сообщением (или /cancel для отмены):")

    def activate_promo(self, chat_id: int, user_id: int, code: str) -> None:
        promo = self.db.get_promo(code.strip())
        if not promo:
            self.say(chat_id, "❌ Такого промокода нет или он уже использован.",
                     kb.back("menu", "← Меню"))
            return
        kind, value = promo["kind"], promo["value"]
        if kind == "plan":
            plan = next((p for p in config.PLANS if p["code"] == value), None)
            if plan is None:
                self.say(chat_id, "❌ Промокод повреждён.")
                return
            if not self.db.use_promo(promo["code"]):
                self.say(chat_id, "❌ Промокод уже использован.", kb.back("menu", "← Меню"))
                return
            key = self.db.take_key(plan["code"], 0)
            if key is None:
                self.say(chat_id, "⚠️ Ключи этого тарифа закончились — напишите в поддержку.")
                for admin in self.admins:
                    try:
                        self.say(admin, f"⚠️ Промокод <code>{promo['code']}</code> "
                                        f"активирован, но ключи «{plan['title']}» "
                                        f"закончились — выдайте подписку вручную.")
                    except Exception:
                        pass
                return
            key = self._fresh_key(key)
            expires = self.db.grant(user_id, plan["days"], key)
            user = self.db.ensure_user(user_id)
            happ, _ = self.sync_server_sub(
                key, expires, rename_to=user.get("username") or f"client{user_id}",
                comment=f"Промокод {promo['code']}", total_gb=plan.get("gb", 0),
                limit_ip=plan.get("devices", 0))
            gift_from = ""
            note = promo.get("note") or ""
            if note.startswith("from:"):
                try:
                    sender = self.db.user(int(note[5:]))
                    gift_from = f"@{sender['username']}" if sender.get("username") else "друга"
                except Exception:
                    gift_from = ""
            head = (f"🎁 <b>Подарок от {gift_from}!</b>" if gift_from
                    else "✅ <b>Промокод активирован!</b>")
            lines = [f"{head}\n\n"
                     f"Тариф: {plan['title']}\n"
                     f"Действует до: {time.strftime('%d.%m.%Y', time.localtime(expires))}\n\n"
                     f"Ключ:\n<code>{key}</code>"]
            sub_url = self.sub_url_for(key)
            if sub_url:
                lines.append(f"\n📲 Подписка (для Happ):\n<code>{sub_url}</code>")
            elif happ:
                lines.append(f"\n📲 Happ:\n<code>{happ}</code>")
            self.say(chat_id, "\n".join(lines), kb.back("menu", "← Меню"))
        else:
            amount = int(value or 0)
            if not self.db.use_promo(promo["code"]):
                self.say(chat_id, "❌ Промокод уже использован.", kb.back("menu", "← Меню"))
                return
            self.db.add_balance(user_id, amount)
            balance = self.db.user(user_id).get("balance") or 0
            self.say(chat_id, f"✅ <b>Промокод активирован!</b>\n\n"
                              f"На баланс зачислено: <b>{kb.money(amount)}</b>\n"
                              f"Ваш баланс: <b>{kb.money(balance)}</b>",
                     kb.back("menu", "← Меню"))

    def gift_create(self, chat_id: int, user_id: int, plan_code: str) -> None:
        plan = next((p for p in config.PLANS if p["code"] == plan_code), None)
        if plan is None:
            return
        code = "GIFT" + "".join(__import__("random").choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
                                for _ in range(6))
        self.db.create_promo(code, "plan", plan_code, uses=1, note=f"from:{user_id}")
        self.say(chat_id,
                 f"🎁 <b>Подарок создан</b>\n\n"
                 f"Тариф: {plan['title']} ({kb.money(plan['price'])})\n"
                 f"Код: <code>{code}</code>\n\n"
                 f"Отправьте код другу — он активирует его в разделе "
                 f"«🎬 Активировать промокод».\n\n"
                 f"⚠️ Код одноразовый.",
                 kb.back("menu", "← Меню"))

    def topup_create(self, chat_id: int, user_id: int, amount: int) -> None:
        order_id = self.db.create_order(
            user_id, {"code": "topup", "title": f"Пополнение баланса {kb.money(amount)}",
                      "price": amount, "days": 0}, price=amount)
        self.say(chat_id,
                 f"💰 <b>Заказ #{order_id}</b>\n\n"
                 f"Пополнение баланса: <b>{kb.money(amount)}</b>\n\n"
                 f"Переведите по СБП:\n<code>{config.PAY_SBP}</code> ({config.PAY_NAME})\n\n"
                 f"После перевода нажмите «Я оплатил».",
                 kb.pay_manual(order_id))

    # ---------- подписка ----------
    def _server_aliases(self) -> dict[str, str]:
        """Хосты из окружения -> «Германия» / «Финляндия»."""
        aliases: dict[str, str] = {}
        for env_name, label in (("HY2_SERVER", "Германия"), ("HY2_SERVER_FI", "Финляндия")):
            host = (getattr(config, env_name, "") or "").split(":")[0].strip()
            if host:
                aliases[host] = label
        for env_name in ("SUB_UPSTREAM", "SUB_HTTPS", "HY2_SNI", "HY2_SNI_FI"):
            val = getattr(config, env_name, "") or ""
            try:
                host = urllib.parse.urlparse(val if "://" in val else "https://" + val).hostname
            except ValueError:
                host = None
            if host:
                aliases.setdefault(host, "Финляндия" if "FI" in env_name else "Германия")
        return aliases

    def _payload_host(self, payload: str) -> str:
        try:
            p = payload if "://" in payload else "vless://" + payload
            return urllib.parse.urlparse(p).hostname or ""
        except ValueError:
            return ""

    def server_load(self) -> dict[str, int]:
        """Активные подписки по серверам: {'Германия': N, 'Финляндия': M}."""
        aliases = self._server_aliases()
        counts = {"Германия": 0, "Финляндия": 0}
        for payload in self.db.active_sub_payloads():
            label = aliases.get(self._payload_host(payload))
            if label:
                counts[label] += 1
        return counts

    def show_sub(self, chat_id: int, user_id: int) -> None:
        sub = self.db.sub(user_id)
        if not sub:
            self.say(chat_id, "У вас пока нет активной подписки.\n\nОформите тариф 👇",
                     kb.back("plans", "🛡 Выбрать тариф"))
            return
        now = int(time.time())
        if sub["expires_at"] <= now:
            self.say(chat_id, "Ваша подписка истекла.\n\nПродлите её 👇",
                     kb.back("plans", "🛡 Продлить"))
            return
        days_left = (sub["expires_at"] - now) // 86400 + 1
        lines = [f"🔑 <b>Ваша подписка</b>\n\n"
                 f"Дней осталось: <b>{days_left}</b>\n"
                 f"До: {time.strftime('%d.%m.%Y', time.localtime(sub['expires_at']))}"]
        balance = self.db.user(user_id).get("balance") or 0
        if balance:
            lines.append(f"🎁 Бонусный баланс: <b>{kb.money(balance)}</b> "
                         f"(спишется при следующей покупке)")
        load = self.server_load()
        if load and any(load.values()):
            _labels = sorted(load, key=lambda k: load[k])
            if len(_labels) > 1 and load[_labels[1]] > load[_labels[0]]:
                lines.append(f"⚡ Менее загружен сервер «{_labels[0]}» "
                             f"({load[_labels[0]]} подписей против {load[_labels[1]]}) — "
                             f"при продлении ключ может попасть именно на него")
        key_uuid = server_mod.uuid_from_payload(sub["payload"])
        if key_uuid and self.panel:
            try:
                client = self.panel.find_by_uuid(key_uuid)
                if client:
                    traffic = self.panel.traffic(client.get("email") or "")
                    used_bytes = (traffic.get("up") or 0) + (traffic.get("down") or 0)
                    used_gb = used_bytes / 1024 ** 3
                    total_gb = client.get("totalGB") or 0
                    lines.append(f"Израсходовано: <b>{used_gb:.2f} ГБ</b>")
                    if total_gb:
                        left_gb = max(0.0, total_gb - used_gb)
                        lines.append(f"Осталось трафика: <b>{left_gb:.1f} ГБ из {total_gb} ГБ</b>")
                        if used_gb >= total_gb:
                            lines.append("⚠️ <b>Лимит трафика исчерпан</b> — доступ приостановлен.")
                    if client.get("comment"):
                        lines.append(f"Описание: {client['comment']}")
            except Exception:
                pass
        happ, _ = self.sync_server_sub(sub["payload"], sub["expires_at"])
        sub_url = self.sub_url_for(sub["payload"])
        if sub_url:
            lines.append(f"\n📲 <b>Подписка</b> (вставьте в Happ как подписку — "
                         f"виден трафик и срок):\n<code>{sub_url}</code>")
        elif happ:
            lines.append(f"\n📲 Happ:\n<code>{happ}</code>")
        lines.append(f"\nКлюч:\n<code>{sub['payload']}</code>")
        hy2_list = self.hy2_links(sub["payload"])
        if hy2_list:
            lines.append("\n⚡ <b>Hysteria2</b> (быстрее, UDP) — добавьте отдельными ключами в Happ:")
            for hy2_name, hy2_val in hy2_list:
                lines.append(f"{hy2_name}:\n<code>{hy2_val}</code>")
        rows = [[{"text": "🔄 Обновить подписку", "callback_data": "refresh_sub"}],
                [{"text": "📷 QR-код подписки", "callback_data": "qr_sub"}],
                [{"text": "📋 Скопировать ключ", "type": "copy_text",
                  "copy_text": {"text": sub["payload"]}}]]
        if sub_url:
            rows.append([{"text": "📋 Скопировать ссылку подписки", "type": "copy_text",
                          "copy_text": {"text": sub_url}}])
        rows.append([{"text": "← Меню", "callback_data": "menu"}])
        self.say(chat_id, "\n".join(lines), {"inline_keyboard": rows})

    def refresh_sub(self, chat_id: int, user_id: int) -> None:
        """Пересинхронизирует подписку с сервером и даёт свежую Happ-ссылку (3 сервера)."""
        sub = self.db.sub(user_id)
        if not sub:
            self.show_sub(chat_id, user_id)
            return
        panel = self._ensure_panel()
        if not panel:
            self.say(chat_id, "❌ Панель недоступна (нет подключения).", kb.back("menu", "← Меню"))
            return
        uid = server_mod.uuid_from_payload(sub["payload"])
        if not uid:
            self.say(chat_id, f"❌ Ключ не распознан (uuid не найден в строке).\n"
                              f"Ключ: <code>{sub['payload'][:60]}…</code>",
                     kb.back("menu", "← Меню"))
            return
        client = panel.find_by_uuid(uid)
        if not client:
            self.say(chat_id, f"❌ Клиент {uid[:8]}… не найден на сервере.",
                     kb.back("menu", "← Меню"))
            return
        # пересинхронизация (срок/трафик/имя) + https-ссылка подписки
        happ, email = self.sync_server_sub(sub["payload"], sub["expires_at"])
        raw_sub = self.sub_url_for(sub["payload"])
        lines = ["🔄 <b>Подписка обновлена</b>\n\n",
                 "<b>8 конфигов</b>: Германия + Финляндия "
                 "(REALITY · WS · TLS · Hysteria2).\n\n"
                 f"В Happ: «+» → «Добавить подписку» → вставь ссылку:\n"
                 f"<code>{raw_sub or happ}</code>"]
        if raw_sub and happ:
            lines.append(f"\nHapp deep-link:\n<code>{happ}</code>")
        hy2_list = self.hy2_links(sub["payload"])
        if hy2_list:
            lines.append("\n⚡ <b>Hysteria2</b> (быстрее, UDP) — добавь отдельными ключами:")
            for hy2_name, hy2_val in hy2_list:
                lines.append(f"{hy2_name}:\n<code>{hy2_val}</code>")
        self.say(chat_id, "\n".join(lines), kb.back("my", "← Назад"))

    # ---------- админ ----------
    def admin_action(self, chat_id: int, user_id: int, action: str) -> None:
        if not self.is_admin(user_id):
            return
        if action == "orders":
            orders = self.db.pending_orders()
            if not orders:
                self.say(chat_id, "Нет заказов, ожидающих выдачи.")
                return
            for order in orders:
                self.say(chat_id,
                         f"#{order['id']} · {order['title']} · {kb.money(order['price'])}\n"
                         f"user {order['user_id']} · {order['status']}",
                         kb.admin_confirm(order["id"]))
        elif action == "stats":
            stats = self.db.stats()
            self.say(chat_id,
                     f"📊 <b>Статистика</b>\n\n"
                     f"Пользователей: {stats['users']}\n"
                     f"Активных подписок: {stats['active_subs']}\n"
                     f"Оплаченных заказов: {stats['paid_orders']}\n"
                     f"Выручка: {kb.money(stats['revenue'])}",
                     kb.back("adm", "← Админ"))
        elif action == "keys":
            pool = self.db.pool()
            lines = [f"🔑 <b>Ключи</b> (всего {len(pool)})\n"]
            rows = []
            for k in pool[:10]:
                uid = server_mod.uuid_from_payload(k["payload"])
                name = k["comment"] or (uid[:8] if uid else "ключ")
                mark = " · выдан" if k["used"] else ""
                lines.append(f"#{k['id']} {k['plan_code']} {name}{mark}")
                rows.append([{"text": f"#{k['id']} {name}", "callback_data": f"key:{k['id']}"}])
            rows.append([{"text": "← Админ", "callback_data": "adm"}])
            self.say(chat_id, "\n".join(lines), {"inline_keyboard": rows})
        elif action == "keysync":
            self.sync_keys(chat_id)
        elif action == "broadcast":
            self.awaiting_broadcast.add(user_id)
            self.say(chat_id,
                     "📣 <b>Рассылка</b>\n\n"
                     "Пришлите текст сообщения одним сообщением — разошлю его всем "
                     "пользователям бота. Для отмены отправьте <code>/cancel</code>.")
        elif action == "sharing":
            self.show_sharing(chat_id)
        elif action == "promos":
            rows = self.db.promo_list()
            lines = ["🎫 <b>Промокоды</b>\n"]
            if not rows:
                lines.append("Пока нет промокодов.")
            for p in rows:
                val = f"{p['value']} ₽" if p["kind"] == "balance" else p["value"]
                lines.append(f"· <code>{p['code']}</code> — {val} (осталось: {p['uses_left']})")
            lines.append("\n<b>Создать:</b> <code>/newpromo КОД СУММА</code>\n"
                         "Например: <code>/newpromo BOSS100 100</code>")
            self.say(chat_id, "\n".join(lines), kb.back("adm", "← Админ"))
        elif action == "reviews":
            pend = self.db.reviews(10, "pending")
            if not pend:
                self.say(chat_id, "⭐ Новых отзывов на проверку нет.",
                         kb.back("adm", "← Админ"))
                return
            self.say(chat_id, f"⭐ <b>Отзывы на проверку</b> ({len(pend)})")
            for r in pend:
                cap = f"<b>{r['name'] or 'Клиент'}</b>\n\n{r['text']}"
                markup = {"inline_keyboard": [[
                    {"text": "✅ Опубликовать", "callback_data": f"revok:{r['id']}"},
                    {"text": "❌ Отклонить", "callback_data": f"revno:{r['id']}"}]]}
                if r["photo"]:
                    try:
                        self.tg.call("sendPhoto", photo=r["photo"], chat_id=chat_id,
                                     caption=cap[:1000], parse_mode="HTML",
                                     reply_markup=markup)
                        continue
                    except Exception:
                        pass
                self.say(chat_id, cap, markup)
        elif action == "sources":
            rows = self.db.stats_by_source()
            lines = ["📈 <b>Источники трафика</b>\n"]
            if not rows:
                lines.append("Пока нет данных — нужны переходы по рекламным ссылкам.")
            for r in rows:
                src = r["source"] or "прямой вход"
                lines.append(f"· {src}: {r['count']}")
            self.say(chat_id, "\n".join(lines), kb.back("adm", "← Админ"))
        elif action == "refs":
            refs = self.db.top_referrers(10)
            lines = ["👥 <b>Топ приглашающих</b>\n"]
            if not refs:
                lines.append("Пока никто не привёл друзей.")
            for r in refs:
                name = r["username"] or f"id{r['id']}"
                lines.append(f"· @{name}: {r['invites']} пригл. · бонус {kb.money(r['balance'])}")
            self.say(chat_id, "\n".join(lines), kb.back("adm", "← Админ"))
        elif action.startswith("key:"):
            key_id = int(action.split(":")[1])
            key = next((k for k in self.db.pool() if k["id"] == key_id), None)
            if key is None:
                return
            uid = server_mod.uuid_from_payload(key["payload"])
            usage = ""
            if uid and self.panel:
                try:
                    client = self.panel.find_by_uuid(uid)
                    if client:
                        traffic = self.panel.traffic(client.get("email") or "")
                        used = (traffic.get("up") or 0) + (traffic.get("down") or 0)
                        usage = f"\nИзрасходовано: {server_mod.bytes_to_gb(used)}"
                except Exception:
                    pass
            self.say(chat_id,
                     f"Ключ #{key_id} ({key['plan_code']})\n"
                     f"Имя: {key['comment'] or '—'}{usage}",
                     {"inline_keyboard": [
                         [{"text": "✏️ Имя", "callback_data": f"keyact:{key_id}:rename"},
                          {"text": "📝 Описание", "callback_data": f"keyact:{key_id}:comment"}],
                         [{"text": "← Ключи", "callback_data": "adm:keys"}],
                     ]})
        elif action.startswith("keyact:"):
            _, key_id, act = action.split(":")
            self.awaiting_key[user_id] = {"key_id": int(key_id), "act": act}
            self.say(chat_id, "Пришлите текст одним сообщением.")

    # ---------- обработка ----------
    def sync_keys(self, chat_id: int) -> None:
        """Полная пересинхронизация: чистит старые ключи и заливает свежие с панели."""
        panel = self._ensure_panel()
        if not panel:
            self.say(chat_id, "Панель не подключена — проверьте PANEL_URL в переменных бота.")
            return
        try:
            links = panel.links()
        except Exception as exc:
            self.say(chat_id, f"Не удалось получить ключи с сервера: {exc}\n"
                              f"PANEL_URL: <code>{config.PANEL_URL}</code>")
            return
        # берём только REALITY-ссылки (порт 443) — по одной на клиента
        all_vless = [l for l in links if l.startswith("vless://")]
        trial = [l for l in all_vless if "trial" in l and _link_port(l) in (443, 0)]
        regular = [l for l in all_vless if "trial" not in l and _link_port(l) in (443, 0)]
        cleared = self.db.clear_unused_keys()
        pools: dict[str, list[str]] = {p["code"]: [] for p in config.PLANS}
        codes = list(pools)
        for i, link in enumerate(regular):
            pools[codes[i % len(codes)]].append(link)
        total = 0
        for code in pools:
            if pools[code]:
                total += self.db.add_keys(code, pools[code])
        if trial:
            total += self.db.add_keys("trial", trial)
        left = {p["code"]: self.db.keys_left(p["code"]) for p in config.PLANS}
        self.say(chat_id,
                 f"✅ Ключи обновлены: очищено {cleared}, добавлено <b>{total}</b> "
                 f"(пробников {len(trial)}).\n\n" +
                 "\n".join(f"· {config.PLANS[i]['title']}: {left[p['code']]} шт."
                           for i, p in enumerate(config.PLANS)),
                 kb.back("adm", "← Админ"))

    def apply_key_action(self, chat_id: int, task: dict, text: str) -> None:
        key = next((k for k in self.db.pool() if k["id"] == task["key_id"]), None)
        if key is None:
            self.say(chat_id, "Ключ не найден.")
            return
        uid = server_mod.uuid_from_payload(key["payload"])
        if not uid or not self.panel:
            self.say(chat_id, "Панель сервера недоступна — действие невозможно.")
            return
        try:
            client = self.panel.find_by_uuid(uid)
            if client is None:
                self.say(chat_id, "Клиент не найден на сервере.")
                return
            email = client.get("email") or ""
            if task["act"] == "rename":
                ok = self.panel.update(email, {"email": text})
                self.db.set_comment(uuid, text)
            else:
                ok = self.panel.update(email, {"comment": text})
                self.db.set_comment(uuid, text)
            self.say(chat_id, "✅ Готово" if ok else "❌ Не удалось обновить.")
        except Exception as exc:
            self.say(chat_id, f"❌ Ошибка: {exc}")

    def show_sharing(self, chat_id: int) -> None:
        """Список клиентов с лимитом устройств и трафиком — для контроля шаринга."""
        panel = self._ensure_panel()
        if not panel:
            self.say(chat_id, "Панель недоступна.", kb.back("adm", "← Админ"))
            return
        clients = [c for c in panel.list_clients() if c.get("email")]
        rows = []
        for c in clients:
            used = (c.get("up") or 0) + (c.get("down") or 0)
            rows.append((c.get("email") or "", c.get("limitIp") or 0,
                         used, bool(c.get("enable", True))))
        rows.sort(key=lambda x: -x[2])
        lines = ["🔒 <b>Анти-шаринг</b>\n\n"
                 "Лимит устройств (IP) уже ограничивает раздачу ключа.\n"
                 "Ниже — клиенты по трафику (много трафика = возможно, шаринг):\n"]
        kb_rows: list[list[dict]] = []
        for email, limit, used, enabled in rows[:12]:
            gb = used / 1024 ** 3
            mark = "❌" if not enabled else ("⚠️" if gb > 80 else "")
            lines.append(f"{mark} {email}: <b>{gb:.1f} ГБ</b> · лимит {limit} устр.")
            act = "🔓 Разблокировать" if not enabled else "🔒 Заблокировать"
            kb_rows.append([{"text": f"{act} {email}",
                             "callback_data": f"block:{email}"}])
        kb_rows.append([{"text": "← Админ", "callback_data": "adm"}])
        self.say(chat_id, "\n".join(lines), {"inline_keyboard": kb_rows})

    def block_client(self, chat_id: int, email: str) -> None:
        panel = self._ensure_panel()
        if not panel:
            self.say(chat_id, "Панель недоступна.", kb.back("adm", "← Админ"))
            return
        client = panel.get(email)
        enable = not bool(client.get("enable", True))
        ok = panel.update(email, {"email": email, "enable": enable})
        self.say(chat_id, f"{'✅ Готово' if ok else '❌ Не удалось'} ({email})",
                 kb.back("adm", "← Админ"))

    def route_action(self, chat_id: int, user_id: int, act: str) -> None:
        """Действия из Mini App (web_app_data)."""
        if act == "my":
            self.show_sub(chat_id, user_id)
        elif act == "plans":
            self.show_plans(chat_id)
        elif act == "promo":
            self.cmd_promo(chat_id, user_id)
        elif act == "gift":
            self.say(chat_id, "🎁 <b>Отправить VPN в подарок</b>\n\n"
                              "Выберите тариф — бот создаст подарочный код:", kb.gift_plans())
        elif act == "invite":
            self.show_invite(chat_id, user_id)
        elif act == "review":
            self.say(chat_id, "⭐ <b>Спасибо, что вы с нами!</b>\n\n"
                              "Оставьте отзыв в поддержке — им мы поделимся с новыми клиентами.",
                     kb.back("support", "💬 Написать отзыв"))
        elif act == "support":
            self.show_support(chat_id)
        elif act == "help":
            self.say(chat_id, kb.HELP.format(brand=config.BRAND))
        elif act == "about":
            self.say(chat_id, "ℹ️ <b>О сервисе</b>", kb.about_menu())
        elif act == "topup":
            self.say(chat_id, "💰 <b>Пополнить баланс</b>\n\nВыберите сумму:", kb.topup_menu())

    def show_invite(self, chat_id: int, user_id: int) -> None:
        link = f"https://t.me/{config.BOT_USER}?start=ref_{user_id}"
        share = ("https://t.me/share/url?url=" + urllib.parse.quote(link, safe="")
                 + "&text=" + urllib.parse.quote(
                     f"Быстрый VPN от {config.BRAND} — подключение за 2 минуты", safe=""))
        stats = self.db.referral_stats(user_id)
        earned = int(stats["spent_total"] * config.REF_PERCENT / 100)
        self.say(chat_id,
                 f"💲 <b>Зарабатывайте вместе с нами!</b>\n\n"
                 f"Приглашайте друзей — получайте <b>{config.REF_PERCENT}%</b> "
                 f"от их покупок бонусом на баланс.\n\n"
                 f"📊 Приглашено: <b>{stats['invited']}</b>\n"
                 f"💰 Заработано: <b>{kb.money(earned)}</b>\n\n"
                 f"Ваша ссылка:\n<code>{link}</code>",
                 {"inline_keyboard": [
                     [{"text": "📋 Скопировать ссылку", "type": "copy_text",
                       "copy_text": {"text": link}}],
                     [{"text": "📤 Поделиться", "url": share}],
                     [{"text": "← Меню", "callback_data": "menu"}],
                 ]})

    def show_support(self, chat_id: int) -> None:
        markup = {"inline_keyboard": [
            [{"text": "💬 Открыть чат с поддержкой", "url": config.SUPPORT_URL}],
            [{"text": "✍️ Оставить заявку", "callback_data": "support_form"}],
            [{"text": "← Меню", "callback_data": "menu"}],
        ]}
        self.say(chat_id, f"💬 <b>Техподдержка</b>\n\n"
                          f"Напишите нам: <b>{config.SUPPORT}</b>\n"
                          f"Отвечаем ежедневно, обычно в течение часа.\n\n"
                          f"Или оставьте заявку — бот передаст её в поддержку.",
                 markup)

    def show_reviews(self, chat_id: int, limit: int = 5) -> None:
        rows = self.db.reviews(limit)
        markup = {"inline_keyboard": [
            [{"text": "✍️ Оставить отзыв", "callback_data": "review_write"}],
            [{"text": "← Меню", "callback_data": "menu"}],
        ]}
        if not rows:
            self.say(chat_id, "⭐ <b>Отзывы</b>\n\nПока отзывов нет — стань первым!",
                     markup)
            return
        self.say(chat_id, "⭐ <b>Отзывы наших клиентов</b>\n\n"
                          "Реальные люди, реальные скорости 👇", markup)
        for r in rows:
            name = r["name"] or "Клиент"
            caption = f"⭐ <b>{name}</b>\n\n{r['text']}"
            sent = False
            if r["photo"]:
                try:
                    result = self.tg.call("sendPhoto", photo=r["photo"],
                                          chat_id=chat_id, caption=caption[:1000],
                                          parse_mode="HTML")
                    sent = bool(result.get("ok"))
                except Exception:
                    sent = False
            if not sent:
                self.say(chat_id, caption)

    def on_message(self, msg: dict) -> None:
        chat_id = msg["chat"]["id"]
        frm = msg.get("from") or {}
        user_id = frm.get("id", chat_id)
        text = (msg.get("text") or "").strip()

        web = msg.get("web_app_data")
        if web:
            try:
                payload = json.loads(web.get("data") or "{}")
            except Exception:
                payload = {}
            self.route_action(chat_id, user_id, payload.get("action") or "")
            return

        if user_id in self.awaiting_key and text and not text.startswith("/"):
            task = self.awaiting_key.pop(user_id)
            self.apply_key_action(chat_id, task, text)
            return

        if user_id in self.awaiting_promo:
            self.awaiting_promo.discard(user_id)
            if text == "/cancel":
                self.say(chat_id, "Активация промокода отменена.", kb.back("menu", "← Меню"))
                return
            if text:
                self.activate_promo(chat_id, user_id, text)
            return

        if user_id in self.awaiting_review:
            self.awaiting_review.discard(user_id)
            if text == "/cancel":
                self.say(chat_id, "Отменено.", kb.back("menu", "← Меню"))
                return
            photo = msg["photo"][-1]["file_id"] if msg.get("photo") else ""
            if not text and not photo:
                self.say(chat_id, "Пришлите текст отзыва или фото с подписью.")
                return
            name = frm.get("username") or frm.get("first_name") or "Клиент"
            rid = self.db.add_review(user_id, name, text or "Отзыв с фото", photo, "pending")
            self.say(chat_id, "🙏 <b>Спасибо!</b> Отзыв появится после проверки.",
                     kb.back("menu", "← Меню"))
            approve_kb = {"inline_keyboard": [[
                {"text": "✅ Опубликовать", "callback_data": f"revok:{rid}"},
                {"text": "❌ Отклонить", "callback_data": f"revno:{rid}"}]]}
            for admin in self.admins:
                try:
                    cap = f"⭐ <b>Новый отзыв</b> от {name}\n\n{text}"
                    if photo:
                        self.tg.call("sendPhoto", photo=photo, chat_id=admin,
                                     caption=cap[:1000], parse_mode="HTML",
                                     reply_markup=approve_kb)
                    else:
                        self.say(admin, cap, approve_kb)
                except Exception:
                    pass
            return

        if user_id in self.awaiting_support:
            self.awaiting_support.discard(user_id)
            if text == "/cancel":
                self.say(chat_id, "Отменено.", kb.back("menu", "← Меню"))
                return
            if not text:
                self.say(chat_id, "Опишите проблему текстом.")
                return
            self.say(chat_id, "✅ <b>Заявка отправлена в поддержку.</b>\n"
                              f"Ответим здесь или напишите напрямую: {config.SUPPORT}",
                     kb.back("menu", "← Меню"))
            who = frm.get("username") or frm.get("first_name") or "—"
            for admin in self.admins:
                try:
                    self.say(admin, f"🆘 <b>Заявка в поддержку</b>\n\n"
                                    f"От: {who} (id {user_id})\n\n{text}",
                             {"inline_keyboard": [[
                                 {"text": "💬 Ответить", "url": f"tg://user?id={user_id}"}]]})
                except Exception:
                    pass
            return

        if user_id in self.awaiting_broadcast:
            self.awaiting_broadcast.discard(user_id)
            if text == "/cancel":
                self.say(chat_id, "Рассылка отменена.")
                return
            if not text:
                return
            ids = self.db.all_user_ids()
            sent = 0
            for uid in ids:
                try:
                    self.say(uid, text)
                    sent += 1
                except Exception:
                    pass
                time.sleep(0.05)  # не давим Telegram лимитами (30 сообщений/сек)
            self.say(chat_id, f"📣 Разослано: <b>{sent}</b> из {len(ids)}.",
                     kb.back("adm", "← Админ"))
            return

        if text.startswith("/start"):
            payload = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
            ref_id = None
            source = "direct"
            if payload.startswith("ref_") and payload[4:].isdigit():
                ref_id = int(payload[4:])
                source = "ref"
            elif payload.startswith("src_"):
                source = "src_" + payload[4:]
            self.welcome(chat_id, user_id, frm.get("username", ""), ref_id, source)
        elif text.startswith("/id"):
            self.say(chat_id, f"Ваш Telegram ID: <code>{user_id}</code>")
        elif text.startswith("/version"):
            self.say(chat_id, f"⚙️ Версия бота: <b>{config.VERSION}</b>")
        elif text.startswith("/panel"):
            if not self.is_admin(user_id):
                return
            if not config.PANEL_URL:
                self.say(chat_id, "⚠️ PANEL_URL не задан в переменных бота.")
            else:
                self.say(chat_id, f"PANEL_URL: <code>{config.PANEL_URL}</code>\n"
                                  f"Проверяю доступ…")
                try:
                    p = server_mod.Panel(config.PANEL_URL, config.PANEL_USER,
                                         config.PANEL_PASS)
                    self.say(chat_id, f"✅ Панель доступна, клиентов: {len(p.list_clients())}")
                except Exception as exc:
                    self.say(chat_id, f"❌ Не удалось подключиться: {exc}")
        elif text.startswith("/newpromo"):
            if not self.is_admin(user_id):
                return
            parts = text.split()
            if len(parts) >= 3 and parts[2].isdigit():
                uses = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 100
                ok = self.db.create_promo(parts[1], "balance", parts[2], uses=uses)
                self.say(chat_id, f"{'✅ Промокод создан' if ok else '❌ Такой код уже есть'}: "
                                  f"<code>{parts[1].upper()}</code> на {parts[2]} ₽ "
                                  f"({uses} активаций)")
            else:
                self.say(chat_id, "Формат: <code>/newpromo КОД СУММА [АКТИВАЦИЙ]</code>\n"
                                  "Например: <code>/newpromo BOSS100 100 50</code>")
        elif text.startswith("/help"):
            self.say(chat_id, kb.HELP.format(brand=config.BRAND))
        elif text.startswith("/my"):
            self.show_sub(chat_id, user_id)

    def on_callback(self, query: dict) -> None:
        data = query.get("data") or ""
        chat_id = query["message"]["chat"]["id"]
        user_id = query["from"]["id"]
        self.tg.call("answerCallbackQuery", callback_query_id=query["id"])

        if data == "menu":
            self.say(chat_id, "Главное меню 👇", kb.main_menu(self.is_admin(user_id)))
        elif data == "plans":
            self.show_plans(chat_id)
        elif data.startswith("plan:"):
            self.show_plan(chat_id, data[5:])
        elif data.startswith("buy:"):
            self.start_purchase(chat_id, user_id, data[4:])
        elif data.startswith("paid:"):
            self.mark_paid(chat_id, user_id, int(data[5:]))
        elif data.startswith("cancel:"):
            self.cancel_order(chat_id, user_id, int(data[7:]))
        elif data == "my":
            self.show_sub(chat_id, user_id)
        elif data == "help":
            self.say(chat_id, kb.HELP.format(brand=config.BRAND),
                     {"inline_keyboard": [
                         [{"text": "📄 Скачать PDF-инструкцию", "callback_data": "help_pdf"}],
                         [{"text": "← Меню", "callback_data": "menu"}],
                     ]})
        elif data == "help_pdf":
            self.send_help_pdf(chat_id)
        elif data == "support":
            self.show_support(chat_id)
        elif data == "support_form":
            self.awaiting_support.add(user_id)
            self.say(chat_id, "✍️ <b>Оставить заявку в поддержку</b>\n\n"
                              "Опишите проблему одним сообщением — ответим здесь, в боте.")
        elif data == "about":
            self.say(chat_id, "ℹ️ <b>О сервисе</b>", kb.about_menu())
        elif data == "about:policy":
            self.say(chat_id, POLICY.format(brand=config.BRAND, support=config.SUPPORT),
                     kb.back("about", "← О сервисе"))
        elif data == "about:terms":
            self.say(chat_id, TERMS.format(brand=config.BRAND, support=config.SUPPORT),
                     kb.back("about", "← О сервисе"))
        elif data == "about:support":
            self.say(chat_id, CONTACTS.format(support=config.SUPPORT),
                     kb.back("about", "← О сервисе"))
        elif data == "invite":
            self.show_invite(chat_id, user_id)
        elif data == "trial":
            self.cmd_trial(chat_id, user_id)
        elif data == "promo":
            self.cmd_promo(chat_id, user_id)
        elif data == "gift":
            self.say(chat_id, "🎁 <b>Отправить VPN в подарок</b>\n\n"
                              "Выберите тариф — бот создаст подарочный код, "
                              "который друг активирует в «Активировать промокод»:",
                     kb.gift_plans())
        elif data.startswith("gift:"):
            self.gift_create(chat_id, user_id, data[5:])
        elif data == "review":
            self.show_reviews(chat_id)
        elif data == "review_write":
            self.awaiting_review.add(user_id)
            self.say(chat_id, "✍️ <b>Оставить отзыв</b>\n\n"
                              "Пришлите текст отзыва одним сообщением. Можно с фото "
                              "(скрин скорости) — прикрепите фото с подписью.")
        elif data.startswith("revok:"):
            if self.is_admin(user_id):
                rid = int(data[6:])
                self.db.set_review_status(rid, "approved")
                review = self.db.get_review(rid)
                if review and review.get("user_id") and config.REVIEW_BONUS > 0:
                    self.db.add_balance(review["user_id"], config.REVIEW_BONUS)
                    self.say(review["user_id"],
                             f"⭐ Спасибо за отзыв! На баланс зачислено "
                             f"<b>{kb.money(config.REVIEW_BONUS)}</b>.")
                self.say(chat_id, "✅ Отзыв опубликован.", kb.back("adm", "← Админ"))
        elif data.startswith("revno:"):
            if self.is_admin(user_id):
                rid = int(data[6:])
                self.db.set_review_status(rid, "rejected")
                self.say(chat_id, "❌ Отзыв отклонён.", kb.back("adm", "← Админ"))
        elif data == "topup":
            self.say(chat_id, "💰 <b>Пополнить баланс</b>\n\n"
                              "Выберите сумму:", kb.topup_menu())
        elif data.startswith("topup:"):
            self.topup_create(chat_id, user_id, int(data[6:]))
        elif data == "refresh_sub":
            self.refresh_sub(chat_id, user_id)
        elif data == "qr_sub":
            self.cmd_qr(chat_id, user_id)
        elif data.startswith("card:"):
            self.cmd_card_payment(chat_id, user_id, int(data[5:]))
        elif data.startswith("lava:"):
            self.cmd_lava_payment(chat_id, user_id, int(data[5:]))
        elif data.startswith("enot:"):
            self.cmd_enot_payment(chat_id, user_id, int(data[5:]))
        elif data.startswith("fk:"):
            self.cmd_fk_payment(chat_id, user_id, int(data[3:]))
        elif data.startswith("checkpay:"):
            self.check_card_payment(chat_id, int(data[9:]))
        elif data == "adm":
            if self.is_admin(user_id):
                self.say(chat_id, "⚙️ Админ-панель", kb.admin_panel())
        elif data.startswith("adm:"):
            self.admin_action(chat_id, user_id, data[4:])
        elif data.startswith("block:"):
            if self.is_admin(user_id):
                self.block_client(chat_id, data[6:])
        elif data.startswith("key:"):
            self.admin_action(chat_id, user_id, data[4:])
        elif data.startswith("ok:"):
            if self.is_admin(user_id):
                self.deliver(int(data[3:]))
                self.say(chat_id, "✅ Ключ выдан покупателю.")
        elif data.startswith("no:"):
            order_id = int(data[3:])
            order = self.db.order(order_id)
            if order:
                self.db.set_status(order_id, "rejected")
                self.say(order["user_id"], "❌ Оплата не подтверждена. Свяжитесь с поддержкой.")
            self.say(chat_id, "Отклонено.")

        # старое сообщение с кнопкой удаляем — остаётся только новое.
        # Карточки подтверждения заказов (ok:/no:) не трогаем: там история решений.
        if not (data.startswith("ok:") or data.startswith("no:")):
            try:
                self.tg.call("deleteMessage", chat_id=chat_id,
                             message_id=query["message"]["message_id"])
            except Exception:
                pass

    def background_tasks(self) -> None:
        now = time.time()
        # проверка карточных платежей
        if (config.YOOKASSA_SECRET or config.LAVA_SECRET or config.ENOT_API_KEY
                or config.FK_API_KEY) \
                and now - self._last_card_check >= 30:
            self._last_card_check = now
            for order in self.db.card_pending_orders():
                try:
                    charge = order["charge_id"]
                    if charge.startswith("enot:"):
                        st = pay_mod.enot_status(config.ENOT_API_KEY, config.ENOT_SHOP_ID,
                                                 str(order["id"]))
                        if st == "paid":
                            self.db.set_status(order["id"], "awaiting")
                            self.deliver(order["id"])
                        elif st in ("expired", "fail", "rejected"):
                            self.db.set_status(order["id"], "new")
                    elif charge == "lava":
                        st = pay_mod.lava_status(config.LAVA_SHOP_ID, config.LAVA_SECRET,
                                                 order["id"])
                        if st == "success":
                            self.db.set_status(order["id"], "awaiting")
                            self.deliver(order["id"])
                        elif st == "fail":
                            self.db.set_status(order["id"], "new")
                    elif charge.startswith("fk:"):
                        st = pay_mod.fk_status(config.FK_API_KEY, config.FK_MERCHANT_ID,
                                               order["id"])
                        if st == "paid":
                            self.db.set_status(order["id"], "awaiting")
                            self.deliver(order["id"])
                        elif st == "fail":
                            self.db.set_status(order["id"], "new")
                    else:
                        payment = pay_mod.get_payment(
                            config.YOOKASSA_SHOP_ID, config.YOOKASSA_SECRET,
                            charge[3:] if charge.startswith("yk:") else charge)
                        status = pay_mod.status(payment)
                        if status == "succeeded":
                            self.db.set_status(order["id"], "awaiting")
                            self.deliver(order["id"])
                        elif status == "canceled":
                            self.db.set_status(order["id"], "new")
                except Exception as exc:
                    log("card check:", exc)
        # напоминания об окончании подписки
        if now - self._last_remind >= 3600:
            self._last_remind = now
            self.send_reminders()
        # автопросьба отзыва через REVIEW_ASK_DAYS дней после покупки
        if config.REVIEW_BONUS > 0 and now - self._last_review_ask >= 3600:
            self._last_review_ask = now
            self.send_review_requests()
        # ежедневный отчёт админам
        today = time.strftime("%Y-%m-%d")
        if self._last_report_day != today:
            self._last_report_day = today
            self.send_daily_report()
        # ежедневный бэкап базы
        if now - self._last_backup >= 3600:
            self._last_backup = now
            self.backup_db()

    def backup_db(self) -> None:
        """Ежедневная копия базы SQLite в data/backups/ (BACKUP_KEEP дней)."""
        today = time.strftime("%Y-%m-%d")
        if self._last_backup_day == today:
            return
        try:
            dest = backup_db_copy(config.DB_PATH, config.DATA / "backups",
                                  config.BACKUP_KEEP)
        except Exception as exc:
            log("backup:", exc)
            return
        self._last_backup_day = today
        if dest:
            log("создана копия базы:", dest)

    def send_review_requests(self) -> None:
        """Через REVIEW_ASK_DAYS дней после покупки просим отзыв (бонус за одобренный)."""
        for key in self.db.setting_keys("reviewask:"):
            try:
                due = int(self.db.setting(key) or 0)
            except ValueError:
                self.db.del_setting(key)
                continue
            if time.time() < due:
                continue
            try:
                uid = int(key.split(":", 1)[1])
                self.say(uid,
                         f"⭐ Как вам {config.BRAND}?\n\nОставьте отзыв — после одобрения "
                         f"зачислим <b>{kb.money(config.REVIEW_BONUS)}</b> на баланс.",
                         kb.back("review_write", "✍️ Оставить отзыв"))
            except Exception as exc:
                log("review ask:", exc)
            self.db.del_setting(key)

    def send_daily_report(self) -> None:
        """Ежедневный отчёт админам: продажи за вчерашний день и источники."""
        if not self.admins:
            return
        midnight = int(time.mktime(time.strptime(
            time.strftime("%Y-%m-%d"), "%Y-%m-%d")))
        s_rep = self.db.stats_since(midnight - 86400)
        src = self.db.stats_by_source()
        src_lines = "\n".join(
            f"· {r['source'] or 'прямой'}: {r['count']}" for r in src[:5]) or "· нет данных"
        text = (f"📊 <b>Отчёт за "
                f"{time.strftime('%d.%m', time.localtime(midnight - 86400))}</b>\n\n"
                f"Новых пользователей: <b>{s_rep['new_users']}</b>\n"
                f"Продаж: <b>{s_rep['paid_orders']}</b>\n"
                f"Выручка: <b>{kb.money(s_rep['revenue'])}</b>\n\n"
                f"Источники (всего):\n{src_lines}")
        for admin in self.admins:
            try:
                self.say(admin, text)
            except Exception as exc:
                log("daily report:", exc)

    def renewal_offer(self, user_id: int, expires_at: int) -> tuple[str, int]:
        """Персональный промокод на продление (одна активация на период подписки)."""
        key = f"renewal:{user_id}:{expires_at}"
        existing = self.db.setting(key)
        if existing:
            promo = self.db.get_promo(existing)
            if promo and int(promo.get("uses_left", 0)) > 0:
                return promo["code"], int(promo["value"])
            return "", 0  # уже использован — второй раз скидку не даём
        order = self.db.last_paid_order(user_id)
        plan = next((p for p in config.PLANS if p["code"] == order.get("plan_code")),
                    None) or config.PLANS[0]
        amount = max(10, round(plan["price"] * config.RENEWAL_DISCOUNT_PCT / 100))
        for _ in range(10):
            code = "REN" + "".join(random.choice(string.ascii_uppercase + string.digits)
                                    for _ in range(6))
            if self.db.create_promo(code, "balance", str(amount), uses=1):
                break
        else:
            return "", 0
        self.db.set_setting(key, code)
        return code, amount

    def send_reminders(self) -> None:
        today = time.strftime("%Y-%m-%d")
        for sub in self.db.expiring_subs(config.REMIND_DAYS):
            if sub.get("reminded_day") == today:
                continue
            days_left = (sub["expires_at"] - int(time.time())) // 86400 + 1
            offer = ""
            if config.RENEWAL_DISCOUNT_PCT > 0:
                code, amount = self.renewal_offer(sub["user_id"], sub["expires_at"])
                if code:
                    offer = (f"\n🎁 Персональная скидка <b>{config.RENEWAL_DISCOUNT_PCT}%</b>: "
                             f"промокод <code>{code}</code> даст <b>{kb.money(amount)}</b> "
                             f"на баланс.\nАктивируйте его в «💰 Баланс → 🎬 Промокод» "
                             f"и продлите тариф со скидкой.")
            try:
                self.say(sub["user_id"],
                         f"⏳ Ваша подписка заканчивается через <b>{days_left} дн.</b>\n"
                         f"Продлите, чтобы VPN не отключился.{offer}",
                         kb.back("plans", "🛡 Продлить"))
                self.db.set_reminded(sub["user_id"], today)
            except Exception as exc:
                log("reminder:", exc)
        # возврат тех, у кого подписка уже истекла
        for sub in self.db.expired_subs(config.REMIND_EXPIRED_DAYS):
            if sub.get("reminded_day") == today:
                continue
            days_ago = max(1, (int(time.time()) - sub["expires_at"]) // 86400)
            try:
                self.say(sub["user_id"],
                         f"😔 Подписка закончилась <b>{days_ago} дн. назад</b>.\n"
                         f"Продлите тариф — ключ и настройки сохранятся.",
                         kb.back("plans", "🛡 Продлить"))
                self.db.set_reminded(sub["user_id"], today)
            except Exception as exc:
                log("expired reminder:", exc)

    def poll(self) -> None:
        # вернуть кнопку «Меню» к стандартному виду (Mini App отключён)
        try:
            self.tg.call("setChatMenuButton", menu_button={"type": "default"})
        except Exception as exc:
            log("menu button:", exc)
        while True:
            try:
                result = self.tg.call("getUpdates", offset=self.offset, timeout=25,
                                      allowed_updates=["message", "callback_query"])
                for update in result.get("result", []):
                    try:
                        if "message" in update:
                            self.on_message(update["message"])
                        elif "callback_query" in update:
                            self.on_callback(update["callback_query"])
                    except Exception as exc:
                        # ошибка одного обновления не должна терять остальные
                        log("ошибка обработки обновления:", exc)
                    self.offset = update["update_id"] + 1
                self.background_tasks()
            except Exception as exc:
                log("ошибка опроса:", exc)
                self._consec_errors += 1
                now_ts = time.time()
                if self._consec_errors >= 3 and now_ts - self._last_poll_alert > 3600:
                    self._last_poll_alert = now_ts
                    for admin in self.admins:
                        try:
                            self.say(admin, f"🚨 Бот сообщает о проблеме: "
                                            f"{self._consec_errors} ошибок подряд "
                                            f"({exc}). Проверьте хостинг.")
                        except Exception:
                            pass
                time.sleep(5)
            else:
                self._consec_errors = 0


# ---------------------------------------------------------------- selftest
class FakeTransport:
    def __init__(self):
        self.calls: list[tuple] = []

    def __call__(self, method, params, files):
        self.calls.append((method, params, files))
        return {"ok": True, "result": {"message_id": len(self.calls)}}

    def count(self, method: str) -> int:
        return sum(1 for c in self.calls if c[0] == method)


def selftest() -> int:
    import tempfile

    ok = True

    def check(name: str, cond: bool) -> None:
        nonlocal ok
        log(("  ✓ " if cond else "  ✗ ") + name)
        ok = ok and cond

    tmp = Path(tempfile.mkdtemp()) / "test.db"
    db = Storage(tmp)
    t = FakeTransport()
    bot = VpnBot(Telegram("test", transport=t), db, {1})

    log("1. Приветствие")
    bot.welcome(42, 42, "user42")
    check("баннер/приветствие отправлено", t.count("sendPhoto") >= 1 or t.count("sendMessage") >= 1)

    log("2. Тарифы")
    bot.show_plans(42)
    check("тарифы меню", t.count("sendMessage") >= 1)
    bot.show_plan(42, "m1")
    check("карточка с фото", t.count("sendPhoto") >= 1)

    log("3. Покупка")
    bot.start_purchase(42, 42, "m1")
    check("создан заказ #1", db.recent_orders(1)[0]["id"] == 1)
    check("показаны реквизиты", "СБП" in t.calls[-1][1]["text"])

    log("4. Оплата и выдача")
    db.add_keys("m1", ["vless://test-key-1"])
    bot.mark_paid(42, 42, 1)
    check("заявка ушла админу", db.order(1)["status"] == "awaiting")
    bot.deliver(1)
    check("ключ выдан", db.order(1)["status"] == "paid")
    check("подписка создана", db.sub(42).get("payload") == "vless://test-key-1")
    check("ключ потрачен", db.keys_left("m1") == 0)

    log("5. Подписка")
    bot.show_sub(42, 42)
    check("ключ в подписке", "vless://test-key-1" in t.calls[-1][1]["text"])

    log("6. Статистика")
    stats = db.stats()
    check("выручка посчитана", stats["revenue"] == config.PLANS[0]["price"]
          and stats["paid_orders"] == 1)

    print("7. Промокоды")
    db.create_promo("TEST10", "balance", "50", uses=1)
    check("первая активация списывает 1", db.use_promo("TEST10") == 1)
    check("повторная блокируется", db.use_promo("TEST10") == 0)
    check("исчерпанный промокод удалён", db.get_promo("TEST10") == {})
    db.create_promo("TEST5X", "balance", "10", uses=3)
    for _ in range(3):
        db.use_promo("TEST5X")
    check("многоразовый исчерпан", db.get_promo("TEST5X") == {})
    check("исчерпанный не уходит в минус", db.use_promo("TEST5X") == 0)

    print("7b. Скидка продления")
    code, amount = bot.renewal_offer(42, int(time.time()) + 86400 * 3)
    check("скидка создаётся", bool(code) and amount == round(config.PLANS[0]["price"]
                                                             * config.RENEWAL_DISCOUNT_PCT / 100))
    code2, amount2 = bot.renewal_offer(42, int(time.time()) + 86400 * 3)
    check("скидка не дублируется", code2 == code and amount2 == amount)
    check("промокод одноразовый", db.get_promo(code).get("uses_left") == 1)

    print("7c. Отзывы с бонусом")
    check("таймер отзыва поставлен при выдаче", db.setting("reviewask:42") != "")
    db.del_setting("reviewask:42")
    db.set_setting("reviewask:42", str(int(time.time()) - 60))
    bot.send_review_requests()
    check("просьба отзыва отправлена", "отзыв" in t.calls[-1][1].get("text", ""))
    check("просьба не повторится", db.setting("reviewask:42") == "")
    rid = db.add_review(42, "user42", "Отличный VPN", status="pending")
    bal0 = db.user(42).get("balance") or 0
    bot.on_callback({"id": "q1", "data": f"revok:{rid}", "from": {"id": 1},
                     "message": {"chat": {"id": 1}, "message_id": 9}})
    check("отзыв одобрен", any(r["id"] == rid for r in db.reviews(status="approved")))
    check("бонус за отзыв зачислен",
          db.user(42).get("balance") == bal0 + config.REVIEW_BONUS)
    _src = open(Path(__file__).resolve().parent / "core" / "config.py",
                encoding="utf-8").read()
    check("в config.py нет IP серверов", "31.76." not in _src)

    print("7c. Реферал 2.0, копирование, балансировка")
    db.ensure_user(99, "friend", ref_id=42, source="ref")
    check("реферал учтён в счётчике", db.referral_stats(42)["invited"] == 1)
    bot.show_invite(42, 42)
    check("экран рефералки со статистикой", "Заработано" in t.calls[-1][1]["text"])
    check("кнопка копирования ссылки",
          '"copy_text"' in json.dumps(t.calls[-1][1]))
    db.add_keys("m1", ["vless://k1@10.0.0.1:443?x", "vless://k2@10.0.0.2:443?x"])
    check("выбор ключа нужного сервера",
          "10.0.0.2" in (db.take_key("m1", 0, prefer_host="10.0.0.2") or ""))
    check("фолбэк на свободный ключ",
          "10.0.0.1" in (db.take_key("m1", 0, prefer_host="10.0.0.2") or ""))
    _hy2de, _hy2fi = config.HY2_SERVER, config.HY2_SERVER_FI
    config.HY2_SERVER, config.HY2_SERVER_FI = "10.0.0.1:8447", "10.0.0.2:8447"
    db.grant(7, 30, "vless://k3@10.0.0.1:443?x")
    db.grant(8, 30, "vless://k4@10.0.0.1:443?x")
    db.grant(9, 30, "vless://k5@10.0.0.2:443?x")
    _load = bot.server_load()
    check("нагрузка серверов считается",
          _load.get("Германия") == 2 and _load.get("Финляндия") == 1)
    config.HY2_SERVER, config.HY2_SERVER_FI = _hy2de, _hy2fi
    bot.show_sub(42, 42)
    check("копирование ключа в подписке",
          '"copy_text"' in json.dumps(t.calls[-1][1]))

    print("7d. Подарок от друга")
    check("пробник включён по умолчанию", config.TRIAL_DAYS >= 1)
    db.add_keys("m1", ["vless://gift-key-1"])
    db.create_promo("GIFTTEST", "plan", "m1", uses=1, note="from:99")
    bot.activate_promo(43, 43, "GIFTTEST")
    check("подарок атрибутирован", "Подарок" in t.calls[-1][1]["text"])
    check("подписка по подарку выдана", db.sub(43).get("payload") == "vless://gift-key-1")

    print("7e. PDF-инструкция")
    check("PDF собран в репозитории",
          PDF_HELP.exists() and PDF_HELP.stat().st_size > 5000)
    bot.send_help_pdf(42)
    check("PDF отправляется документом", t.calls[-1][0] == "sendDocument")
    bot.on_callback({"id": "q2", "data": "help", "from": {"id": 42},
                     "message": {"chat": {"id": 42}, "message_id": 9}})
    check("кнопка PDF в инструкциях",
          any(c[0] == "sendMessage" and "help_pdf" in json.dumps(c[1])
              for c in t.calls))
    _src = open(Path(__file__).resolve().parent / "core" / "config.py",
                encoding="utf-8").read()
    check("в config.py нет IP серверов", "31.76." not in _src)

    print("8. Оплата бонусами целиком")
    db.add_keys("m1", ["vless://bonus-key-1"])
    db.add_balance(42, config.PLANS[0]["price"])
    bot.start_purchase(42, 42, "m1")
    check("заказ оплачен бонусами", any(o["plan_code"] == "m1" and o["balance_used"] > 0
                                        for o in db.recent_orders(5)))
    check("подписка выдана мгновенно", db.sub(42).get("payload") == "vless://bonus-key-1")

    print("9. Выручка и подписки")
    topup_id = db.create_order(42, {"code": "topup", "title": "Пополнение",
                                    "price": 500, "days": 0}, price=500)
    db.set_status(topup_id, "paid")
    st = db.stats()
    check("топап не попадает в выручку", st["revenue"] == config.PLANS[0]["price"])
    check("истёкшие подписки выбираются", isinstance(db.expired_subs(7), list))
    check("fk_status без ключей не падает", pay_mod.fk_status("", "", 1) == "unknown")
    check("FK-ссылка подписывается",
          pay_mod.fk_create_link("7012", "secret", 100, 1)
          .startswith("https://pay.freekassa.ru/?m=7012&oa=100.00"))
    tmpdir = tempfile.mkdtemp()
    try:
        src_db = os.path.join(tmpdir, "t.db")
        con = sqlite3.connect(src_db)
        con.execute("create table t(x int)")
        con.commit()
        con.close()
        bdir = os.path.join(tmpdir, "backups")
        dest = backup_db_copy(src_db, bdir, keep=1)
        check("бэкап базы создаётся", bool(dest) and os.path.exists(dest))
        check("копия базы читается",
              sqlite3.connect(dest).execute("select count(*) from t").fetchone()[0] == 0)
        check("копия за день не дублируется", backup_db_copy(src_db, bdir, keep=1) is None)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    log("\nИтог:", "всё работает" if ok else "есть ошибки")
    return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        code = selftest()
        os._exit(code)
    if not config.BOT_TOKEN:
        log("Нет BOT_TOKEN. Заполните .env или запустите: python bot.py --selftest")
        return 1
    for _name in ("SUB_UPSTREAM", "SUB_HTTPS", "HY2_SERVER", "HY2_SNI",
                  "HY2_SERVER_FI", "HY2_SNI_FI"):
        if not getattr(config, _name, ""):
            log(f"⚠️ {_name} не задан в окружении — ссылки подписки не будут работать. "
                f"Добавьте переменную в настройки бота.")
    for _name in ("SUB_UPSTREAM", "SUB_HTTPS", "HY2_SERVER", "HY2_SNI",
                  "HY2_SERVER_FI", "HY2_SNI_FI"):
        if not getattr(config, _name, ""):
            log(f"⚠️ {_name} не задан в окружении — ссылки подписки не будут работать. "
                f"Добавьте переменную в настройки бота.")
    bot = VpnBot(Telegram(config.BOT_TOKEN), Storage(config.DB_PATH), config.ADMINS)
    subproxy.start()
    log(f"{config.BRAND} запущен. Ctrl+C — остановить.")
    bot.poll()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
