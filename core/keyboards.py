"""Кнопки и тексты VPN-бота."""
from __future__ import annotations

from . import config


def money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " ₽"


def main_menu(admin: bool = False) -> dict:
    rows = [
        [{"text": "🛡 Купить VPN", "callback_data": "plans"}],
        [
            {"text": "⚙ Мои подписки", "callback_data": "my"},
            {"text": "🎁 Пробный день", "callback_data": "trial"},
        ],
        [
            {"text": "💰 Баланс", "callback_data": "topup"},
            {"text": "🎬 Промокод", "callback_data": "promo"},
        ],
        [
            {"text": "🎁 Подарить VPN", "callback_data": "gift"},
            {"text": "💲 Заработок", "callback_data": "invite"},
        ],
        [
            {"text": "📖 Инструкция", "callback_data": "help"},
            {"text": "ⓘ О сервисе", "callback_data": "about"},
        ],
        [
            {"text": "💬 Поддержка", "callback_data": "support"},
            {"text": "⭐ Отзывы", "callback_data": "review"},
        ],
    ]
    if admin:
        rows.append([{"text": "⚙️ Админ-панель", "callback_data": "adm"}])
    return {"inline_keyboard": rows}


def gift_plans() -> dict:
    icons = {"m1": "🛡", "m3": "🚀", "m6": "💎", "y1": "👑", "p1": "⚡"}
    rows = []
    for plan in config.PLANS:
        icon = icons.get(plan["code"], "🛡")
        rows.append([{"text": f"{icon} {plan['title']} — {money(plan['price'])}",
                      "callback_data": f"gift:{plan['code']}"}])
    rows.append([{"text": "← Меню", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def topup_menu() -> dict:
    rows = [
        [
            {"text": "100 ₽", "callback_data": "topup:100"},
            {"text": "300 ₽", "callback_data": "topup:300"},
        ],
        [
            {"text": "500 ₽", "callback_data": "topup:500"},
            {"text": "1000 ₽", "callback_data": "topup:1000"},
        ],
        [{"text": "← Меню", "callback_data": "menu"}],
    ]
    return {"inline_keyboard": rows}


def about_menu() -> dict:
    return {"inline_keyboard": [
        [{"text": "📄 Политика конфиденциальности", "callback_data": "about:policy"}],
        [{"text": "📄 Пользовательское соглашение", "callback_data": "about:terms"}],
        [{"text": "💬 Контакты поддержки", "callback_data": "about:support"}],
        [{"text": "← Меню", "callback_data": "menu"}],
    ]}


def plans() -> dict:
    icons = {"m1": "🛡", "m3": "🚀", "m6": "💎", "y1": "👑", "p1": "⚡"}
    rows = []
    for plan in config.PLANS:
        icon = icons.get(plan["code"], "🛡")
        rows.append([{"text": f"{icon} {plan['title']} — {money(plan['price'])}"
                              f" · {plan.get('gb', 0)} ГБ",
                      "callback_data": f"plan:{plan['code']}"}])
    rows.append([{"text": "◀️ Меню", "callback_data": "menu"}])
    return {"inline_keyboard": rows}


def plan_card(plan_code: str) -> dict:
    rows = [[{"text": "💳 Оплатить", "callback_data": f"buy:{plan_code}"},
             {"text": "← Тарифы", "callback_data": "plans"}]]
    return {"inline_keyboard": rows}


def pay_manual(order_id: int) -> dict:
    return {"inline_keyboard": [
        [{"text": "✅ Я оплатил", "callback_data": f"paid:{order_id}"}],
        [{"text": "← Отменить", "callback_data": f"cancel:{order_id}"}],
    ]}


def admin_confirm(order_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": "✅ Выдать", "callback_data": f"ok:{order_id}"},
        {"text": "❌ Отклонить", "callback_data": f"no:{order_id}"},
    ]]}


def admin_panel() -> dict:
    return {"inline_keyboard": [
        [{"text": "🧾 Заказы", "callback_data": "adm:orders"}],
        [{"text": "📊 Статистика", "callback_data": "adm:stats"}],
        [
            {"text": "📈 Источники", "callback_data": "adm:sources"},
            {"text": "👥 Рефералы", "callback_data": "adm:refs"},
        ],
        [{"text": "🔑 Ключей в наличии", "callback_data": "adm:keys"}],
        [{"text": "🔄 Синхронизировать ключи с сервера", "callback_data": "adm:keysync"}],
        [{"text": "📣 Рассылка", "callback_data": "adm:broadcast"}],
        [{"text": "🎫 Промокоды", "callback_data": "adm:promos"}],
        [{"text": "⭐ Отзывы", "callback_data": "adm:reviews"}],
        [{"text": "🔒 Анти-шаринг (клиенты)", "callback_data": "adm:sharing"}],
        [{"text": "← Меню", "callback_data": "menu"}],
    ]}


def back(to: str = "menu", label: str = "← Назад") -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": to}]]}


HELP = (
    "📲 <b>Как подключить {brand}</b>\n\n"
    "<b>1.</b> Установи приложение:\n"
    "· iOS — <b>Happ</b> (App Store)\n"
    "· Android — <b>Happ</b> или <b>v2rayNG</b> (Google Play)\n"
    "· Windows — <b>Happ</b> или <b>v2rayN</b>\n\n"
    "<b>2.</b> Нажми «+» → «Добавить подписку» → вставь ссылку из «⚙ Мои подписки».\n\n"
    "<b>3.</b> Выбери сервер (🇩🇪 Германия или 🇫🇮 Финляндия) и подключись.\n\n"
    "Подписка обновляется сама — трафик и срок всегда актуальны.\n\n"
    "<b>❓ Частые вопросы</b>\n"
    "· <b>Не подключается</b> — переключи другой сервер, включи/выключи авиарежим, "
    "проверь, что профиль добавлен через «Добавить подписку», а не вручную.\n"
    "· <b>Пропала ссылка</b> — «⚙ Мои подписки» → «🔄 Обновить подписку».\n"
    "· <b>Медленно грузит</b> — попробуй другой сервер; вечером нагрузка выше — "
    "зайди позже или смени локацию.\n"
    "· <b>Новое устройство</b> — установи приложение и добавь ту же ссылку "
    "(в твоём тарифе есть лимит устройств).\n"
    "· <b>Оплатил, а ключа нет</b> — открой «⚙ Мои подписки»; если пусто, "
    "напиши в поддержку с номером заказа."
)
