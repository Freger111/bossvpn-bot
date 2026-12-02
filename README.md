# БоссVPN — Telegram-бот продажи VPN

Бот продаёт подписки: тарифы, оплата (СБП, ЮKassa, Lava, Enot, FreeKassa),
автоматическая выдача VLESS-ключей из пула, «Моя подписка», реферальная
программа, промокоды, подарки, отзывы и админ-панель со статистикой.

## Структура

```
bossvpn-bot/
├─ bot.py            логика бота, selftest
├─ admin.py          CLI: заказы, ключи, статистика
├─ keys.py           CLI: трафик, имя/описание ключей
├─ sources.py        CLI: учёт источников трафика
├─ brand.py          генератор аватара и баннера
├─ core/
│  ├─ config.py      настройки и тарифы
│  ├─ storage.py     SQLite: пользователи, заказы, пул ключей, промокоды
│  ├─ payments.py    ЮKassa, Lava, Enot, FreeKassa
│  ├─ server.py      клиент панели 3x-ui
│  ├─ subproxy.py    проксирование ссылки-подписки
│  └─ keyboards.py   кнопки и тексты
└─ vpn_brand/        аватар, баннер, промо-материалы
```

## Быстрый старт

```bash
pip install pillow
cp .env.example .env      # заполнить значения
python bot.py --selftest  # проверка логики без сети
python bot.py             # запуск
```

## Переменные окружения (файл .env)

| Переменная | Назначение |
|---|---|
| BOT_TOKEN | токен бота от @BotFather |
| ADMIN_IDS | ваш Telegram ID (можно несколько через запятую) |
| BRAND, SUPPORT, BOT_USERNAME | имя бренда, поддержка, юзернейм бота |
| PAY_SBP, PAY_NAME | реквизиты СБП для ручной оплаты |
| PANEL_URL, PANEL_USER, PANEL_PASS | панель 3x-ui: трафик, имена, выдача |
| SUB_PORT / SUB_UPSTREAM / SUB_HTTPS | ссылка-подписка |
| HY2_SERVER, HY2_SNI, HY2_SERVER_FI, HY2_SNI_FI | Hysteria2-серверы |
| YOOKASSA_SHOP_ID / YOOKASSA_SECRET | приём карт ЮKassa |
| LAVA_SHOP_ID / LAVA_SECRET | приём карт Lava |
| ENOT_API_KEY / ENOT_SHOP_ID | приём карт Enot |
| FK_MERCHANT_ID / FK_SECRET1 / FK_SECRET2 | приём карт FreeKassa |
| TRIAL_DAYS | длительность пробного периода (дней) |
| REF_PERCENT | процент реферального бонуса |
| REMIND_DAYS | за сколько дней напоминать о продлении |
| REMIND_EXPIRED_DAYS | сколько дней напоминать об истёкшей подписке |

Файл `.env` не коммитится — секреты храните вне репозитория.

## Возможности

- Тарифы m1/m3/m6/y1/p1 из `core/config.py`
- Оплата: СБП (подтверждение админом), ЮKassa, Lava, Enot, FreeKassa
- Полная оплата бонусами — выдача мгновенно, без подтверждения
- Выдача ключей из пула (один ключ — один клиент), синхронизация с панелью
- «Моя подписка»: срок, ключи, трафик, QR-код, Happ-ссылка
- Промокоды: тариф, баланс, подарки (списания атомарные)
- Реферальная программа с процентом от покупок и кнопкой «Поделиться»
- Напоминания: до окончания и после истечения подписки
- Ежедневный отчёт админу: продажи, новые пользователи, источники
- Логи в `data/bot.log` + алерт админу при сбоях сети
- Админка: заказы, статистика, ключи, рассылка (с лимитами Telegram), отзывы

## CLI-утилиты

```bash
python admin.py keys --plan m1 --items "vless://...","vless://..."
python admin.py list | orders | stats
python admin.py confirm <order_id>

python keys.py traffic
python keys.py rename <uuid> "Новое имя"
python keys.py comment <uuid> "Описание"
```

## Безопасность

- `.env` с токенами и паролем панели не коммитится.
- База `data/vpn.db` тоже в `.gitignore`.
- Токены ботов и секреты касс не храните в чатах: переслали — сменили.
