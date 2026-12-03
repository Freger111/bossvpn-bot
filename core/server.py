"""Клиент панели 3x-ui: трафик, переименование, комментарии, создание клиентов."""
from __future__ import annotations

import http.cookiejar
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

CSRF_RE = re.compile(r'csrf-token"\s+content="([^"]+)"')


class Panel:
    def __init__(self, base_url: str, username: str, password: str):
        self.base = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._csrf = ""
        self._login()

    def _raw(self, method: str, path: str, data: dict | None = None) -> dict:
        url = self.base + path
        headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json",
                   "X-CSRF-Token": self._csrf}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=body, headers=headers,
                                     method=method)
        with self.opener.open(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _request(self, method: str, path: str, data: dict | None = None) -> dict:
        try:
            return self._raw(method, path, data)
        except urllib.error.HTTPError as exc:
            # сессия панели протухла -> панель отдаёт 404/401/403. Перелогиниваемся.
            if exc.code in (401, 403, 404):
                self._login()
                return self._raw(method, path, data)
            raise

    def _login(self) -> None:
        with self.opener.open(self.base + "/", timeout=30) as resp:
            page = resp.read().decode("utf-8", "replace")
        match = CSRF_RE.search(page)
        self._csrf = match.group(1) if match else ""
        result = self._raw("POST", "/login",
                           {"username": self.username, "password": self.password})
        if not result.get("success"):
            raise RuntimeError(f"не удалось войти в панель: {result.get('msg')}")
        # новые версии панели ротируют CSRF-токен после входа
        try:
            with self.opener.open(self.base + "/", timeout=30) as resp:
                page2 = resp.read().decode("utf-8", "replace")
            m2 = CSRF_RE.search(page2)
            if m2:
                self._csrf = m2.group(1)
        except Exception:
            pass

    def _refresh_if_needed(self, result: dict) -> dict:
        return result

    def list_clients(self) -> list[dict]:
        result = self._request("GET", "/panel/api/clients/list")
        return result.get("obj") or []

    def traffic(self, email: str) -> dict:
        result = self._request("GET", f"/panel/api/clients/traffic/{email}")
        return result.get("obj") or {}

    def get(self, email: str) -> dict:
        result = self._request("GET", f"/panel/api/clients/get/{email}")
        obj = result.get("obj") or {}
        return obj.get("client") or obj

    def update(self, email: str, fields: dict) -> bool:
        result = self._request("POST", f"/panel/api/clients/update/{email}", fields)
        return bool(result.get("success"))

    def create(self, email: str, inbound_ids: list[int]) -> bool:
        result = self._request("POST", "/panel/api/clients/add",
                               {"client": {"email": email, "flow": "xtls-rprx-vision",
                                           "enable": True},
                                "inboundIds": inbound_ids})
        return bool(result.get("success"))

    def links(self) -> list[str]:
        result = self._request("GET", "/panel/api/inbounds/allLinks")
        return result.get("obj") or []

    def happ_link(self, client_id: int) -> str:
        """Ссылка для приложения Happ (там видна подписка и трафик)."""
        result = self._request("POST", f"/panel/api/clients/happLink/{client_id}")
        obj = result.get("obj") or {}
        return obj.get("encryptedLink") or ""

    def find_by_uuid(self, uuid: str) -> dict | None:
        for client in self.list_clients():
            if client.get("uuid") == uuid:
                return client
        return None

    def fresh_link(self, uuid: str) -> str:
        """Актуальная ссылка клиента (порт 443, основной сервер) — с текущим IP."""
        if not uuid:
            return ""
        candidates = []
        for link in self.links():
            if f"://{uuid}@" in link and ":443" in link:
                candidates.append(link)
        if not candidates:
            return ""
        # приоритет — основной сервер (shareAddr панели), иначе первая
        host = (urlsplit(self.base).hostname or "")
        for link in candidates:
            if host and f"@{host}:" in link:
                return link
        return candidates[0]


def uuid_from_payload(payload: str) -> str:
    match = re.search(r"vless://([0-9a-fA-F-]{36})@", payload)
    return match.group(1) if match else ""


def bytes_to_gb(value: int) -> str:
    return f"{value / 1024 ** 3:.2f} ГБ" if value else "0 ГБ"
