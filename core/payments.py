"""ЮKassa: создание и проверка платежей (Basic Auth, без внешних библиотек)."""
from __future__ import annotations

import base64
import time
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = "https://api.yookassa.ru/v3"


def _auth_header(shop_id: str, secret: str) -> str:
    raw = f"{shop_id}:{secret}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def _call(shop_id: str, secret: str, method: str, path: str,
          data: dict | None = None) -> dict:
    url = API + path
    headers = {"Authorization": _auth_header(shop_id, secret),
               "Content-Type": "application/json",
               "Idempotence-Key": uuid.uuid4().hex}
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            return json.loads(detail)
        except Exception:
            return {"error": detail[:300]}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": f"сеть недоступна: {exc}"}


def create_payment(shop_id: str, secret: str, amount_rub: int, description: str,
                   order_id: int) -> dict:
    """Создаёт платёж, возвращает {id, confirmation_url}."""
    result = _call(shop_id, secret, "POST", "/payments", {
        "amount": {"value": f"{amount_rub}.00", "currency": "RUB"},
        "capture": True,
        "confirmation": {"type": "redirect", "return_url": "https://t.me/bossvphbot"},
        "description": description[:128],
        "metadata": {"order_id": order_id},
    })
    return result


def get_payment(shop_id: str, secret: str, payment_id: str) -> dict:
    return _call(shop_id, secret, "GET", f"/payments/{payment_id}")


def status(payment: dict) -> str:
    return payment.get("status", "unknown")


# ---------------------------------------------------------------- Lava
LAVA = "https://api.lava.ru"
import hashlib
import hmac as _hmac

FK_API = "https://api.fk.life/v1"


def _lava_signature(secret: str, data: dict) -> str:
    """HMAC-SHA256 от JSON с отсортированными ключами (как в официальном SDK)."""
    payload = json.dumps(dict(sorted(data.items())), ensure_ascii=False,
                         separators=(",", ":"), sort_keys=True)
    return _hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _lava_post(secret: str, path: str, data: dict) -> dict:
    data["signature"] = _lava_signature(secret, data)
    req = urllib.request.Request(
        LAVA + path,
        data=json.dumps(data, ensure_ascii=False).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"error": exc.read().decode("utf-8", "replace")[:300]}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": f"сеть недоступна: {exc}"}


def lava_create_invoice(shop_id: str, secret: str, amount_rub: int, order_id: int) -> str:
    """Создаёт счёт в Lava, возвращает ссылку на оплату."""
    data = {"sum": float(amount_rub), "orderId": str(order_id), "shopId": shop_id,
            "expire": 60, "comment": f"БоссVPN заказ #{order_id}"}
    result = _lava_post(secret, "/business/invoice/create", data)
    return ((result.get("data") or {}).get("url")) or ""


def lava_status(shop_id: str, secret: str, order_id: int) -> str:
    """status: success / fail / pending / unknown."""
    result = _lava_post(secret, "/business/invoice/status",
                        {"shopId": shop_id, "orderId": str(order_id)})
    return ((result.get("data") or {}).get("status")) or "unknown"


# ---------------------------------------------------------------- Enot
ENOT = "https://api.enot.io"


def enot_create_invoice(api_key: str, shop_id: str, amount_rub: int, order_id: int) -> str:
    """Создаёт платёж в Enot, возвращает ссылку на оплату."""
    req = urllib.request.Request(
        ENOT + "/invoice/create",
        data=json.dumps({"amount": float(amount_rub), "order_id": str(order_id),
                         "currency": "RUB", "shop_id": shop_id,
                         "comment": f"БоссVPN заказ #{order_id}", "expire": 60}).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json",
                 "x-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError:
        return ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return ""
    return ((data.get("data") or {}).get("url")) or ""


def enot_status(api_key: str, shop_id: str, invoice_id: str) -> str:
    """status: paid / expired / fail / pending / unknown."""
    url = (ENOT + "/invoice/info?" + urllib.parse.urlencode(
        {"invoice_id": invoice_id, "shop_id": shop_id}))
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "x-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return "unknown"
    return ((data.get("data") or {}).get("status")) or "unknown"

# ---------------------------------------------------------------- FreeKassa
def fk_create_link(merchant_id: str, secret_word: str, amount_rub: int,
                   order_id: int, user_id: int = 0) -> str:
    """Ссылка на оплату FreeKassa.

    Подпись формы: MD5(магазин:сумма:слово1:валюта:заказ) — по документации FK.
    us_login=Telegram ID вернётся в оповещении, чтобы понять, кто оплатил.
    """
    amount = f"{amount_rub:.2f}"
    sign = hashlib.md5(
        f"{merchant_id}:{amount}:{secret_word}:RUB:{order_id}".encode()).hexdigest()
    params = {"m": merchant_id, "oa": amount, "o": order_id, "s": sign,
              "currency": "RUB", "lang": "ru"}
    if user_id:
        params["us_login"] = user_id
    return "https://pay.freekassa.ru/?" + urllib.parse.urlencode(params)


def fk_verify_notification(merchant_id: str, secret_word2: str, amount: str,
                           order_id: str, sign: str) -> bool:
    """Проверка подписи оповещения FK: MD5(магазин:сумма:слово2:заказ)."""
    expected = hashlib.md5(
        f"{merchant_id}:{amount}:{secret_word2}:{order_id}".encode()).hexdigest()
    return sign == expected


FK_API = "https://api.fk.life/v1"


def fk_status(api_key: str, shop_id, order_id: int) -> str:
    """Статус заказа FreeKassa через API v1: paid / fail / pending / unknown.

    Подпись запроса: HMAC-SHA256 от значений параметров (сортировка по ключам,
    разделитель «|») с API-ключом из кабинета FreeKassa. Статусы заказа:
    1 — оплачен, 5 — отменён, остальное — ожидание. При любых сомнениях
    возвращаем unknown — заказ останется на ручном подтверждении админом.
    """
    if not api_key or not shop_id:
        return "unknown"
    data = {"shopId": int(shop_id), "nonce": int(time.time())}
    values = "|".join(str(v) for _, v in sorted(data.items()))
    data["signature"] = _hmac.new(api_key.encode(), values.encode(),
                                  hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        FK_API + "/orders",
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return "unknown"
    if result.get("type") != "success":
        return "unknown"
    for order in result.get("orders") or []:
        try:
            if int(order.get("orderId", -1)) != int(order_id):
                continue
            st = int(order.get("status", -1))
        except (TypeError, ValueError):
            return "pending"
        if st == 1:
            return "paid"
        if st == 5:
            return "fail"
        return "pending"
    return "unknown"

def fk_status(api_key: str, shop_id: str, order_id: int) -> str:
    """Статус заказа в API FreeKassa (v1): paid / fail / pending / unknown.

    Запрос POST на https://api.fk.life/v1/orders, подпись — HMAC-SHA256
    от значений параметров, отсортированных по ключам и объединённых «|»,
    ключ — API-ключ магазина. Статусы FK: 0 новый, 1 оплачен, 6 возврат,
    8 ошибка, 9 отмена.
    """
    data = {"shopId": int(shop_id), "nonce": int(time.time() * 1000),
            "orderId": int(order_id)}
    message = "|".join(str(data[k]) for k in sorted(data))
    data["signature"] = _hmac.new(api_key.encode(), message.encode(),
                                  hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        FK_API + "/orders", data=json.dumps(data).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return "unknown"
    if isinstance(result, dict) and result.get("type") == "error":
        return "unknown"
    items = []
    if isinstance(result, list):
        items = result
    elif isinstance(result, dict):
        for key in ("results", "result", "orders", "data"):
            value = result.get(key)
            if isinstance(value, list):
                items = value
                break
    if not items or not items[0]:
        return "unknown"
    st = items[0].get("orderStatus", items[0].get("status"))
    if st in (1, "1"):
        return "paid"
    if st in (6, 8, 9, "6", "8", "9"):
        return "fail"
    if st in (0, "0"):
        return "pending"
    return "unknown"
