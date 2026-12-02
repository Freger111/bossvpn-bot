"""Пользователи, заказы, ключи и подписки (SQLite)."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    username   TEXT NOT NULL DEFAULT '',
    ref_id     INTEGER,
    balance    INTEGER NOT NULL DEFAULT 0,
    source     TEXT NOT NULL DEFAULT '',
    trial_used INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS keys_pool (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_code  TEXT NOT NULL,
    payload    TEXT NOT NULL,
    comment    TEXT NOT NULL DEFAULT '',
    used       INTEGER NOT NULL DEFAULT 0,
    order_id   INTEGER,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    plan_code    TEXT NOT NULL,
    title        TEXT NOT NULL,
    price        INTEGER NOT NULL,
    days         INTEGER NOT NULL,
    balance_used INTEGER NOT NULL DEFAULT 0,
    charge_id    TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'new',
    created_at   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS subs (
    user_id      INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL,
    payload      TEXT NOT NULL,
    reminded_day TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS promo (
    code       TEXT PRIMARY KEY,
    kind       TEXT NOT NULL DEFAULT 'balance',
    value      TEXT NOT NULL DEFAULT '',
    uses_left  INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL DEFAULT 0,
    name       TEXT NOT NULL DEFAULT '',
    text       TEXT NOT NULL,
    photo      TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL
);
"""


class Storage:
    def __init__(self, path: Path | str):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript(SCHEMA)
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(orders)")}
            if "note" not in {r["name"] for r in self.db.execute("PRAGMA table_info(promo)")}:
                self.db.execute("ALTER TABLE promo ADD COLUMN note TEXT NOT NULL DEFAULT ''")
            if "balance_used" not in cols:
                self.db.execute(
                    "ALTER TABLE orders ADD COLUMN balance_used INTEGER NOT NULL DEFAULT 0")
            if "charge_id" not in cols:
                self.db.execute(
                    "ALTER TABLE orders ADD COLUMN charge_id TEXT NOT NULL DEFAULT ''")
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(subs)")}
            if "reminded_day" not in cols:
                self.db.execute(
                    "ALTER TABLE subs ADD COLUMN reminded_day TEXT NOT NULL DEFAULT ''")
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(users)")}
            if "source" not in cols:
                self.db.execute(
                    "ALTER TABLE users ADD COLUMN source TEXT NOT NULL DEFAULT ''")
            if "trial_used" not in cols:
                self.db.execute(
                    "ALTER TABLE users ADD COLUMN trial_used INTEGER NOT NULL DEFAULT 0")
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(keys_pool)")}
            if "comment" not in cols:
                self.db.execute(
                    "ALTER TABLE keys_pool ADD COLUMN comment TEXT NOT NULL DEFAULT ''")
            self.db.commit()

    # ---------- пользователи ----------
    def ensure_user(self, user_id: int, username: str = "", ref_id: int | None = None,
                    source: str = "") -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                self.db.execute(
                    "INSERT INTO users(id, username, ref_id, source, created_at)"
                    " VALUES(?,?,?,?,?)",
                    (user_id, username, ref_id, source, int(time.time())))
                self.db.commit()
                row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            else:
                changed = False
                if username and row["username"] != username:
                    self.db.execute("UPDATE users SET username = ? WHERE id = ?",
                                    (username, user_id))
                    changed = True
                if source and not row["source"]:
                    self.db.execute("UPDATE users SET source = ? WHERE id = ?",
                                    (source, user_id))
                    changed = True
                if changed:
                    self.db.commit()
            return dict(row)

    def stats_by_source(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT source, COUNT(*) AS count FROM users GROUP BY source"
                " ORDER BY count DESC").fetchall()
        return [dict(r) for r in rows]

    def referral_stats(self, user_id: int) -> dict:
        """Сколько приглашено и сколько они всего оплатили (для расчёта бонуса)."""
        with self.lock:
            inv = self.db.execute(
                "SELECT COUNT(*) c FROM users WHERE ref_id = ?", (user_id,)).fetchone()
            spent = self.db.execute(
                "SELECT COALESCE(SUM(o.price),0) s FROM orders o"
                " JOIN users u ON u.id = o.user_id"
                " WHERE u.ref_id = ? AND o.status = 'paid' AND o.plan_code != 'topup'",
                (user_id,)).fetchone()
        return {"invited": int(inv["c"]), "spent_total": int(spent["s"])}

    def active_sub_payloads(self) -> list[str]:
        with self.lock:
            rows = self.db.execute(
                "SELECT payload FROM subs WHERE expires_at > ?",
                (int(time.time()),)).fetchall()
        return [r["payload"] for r in rows]

    def top_referrers(self, limit: int = 10) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT u2.id, u2.username, COUNT(*) AS invites, u2.balance"
                " FROM users u1 JOIN users u2 ON u1.ref_id = u2.id"
                " GROUP BY u2.id ORDER BY invites DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def add_balance(self, user_id: int, amount: int) -> None:
        with self.lock:
            self.db.execute("UPDATE users SET balance = balance + ? WHERE id = ?",
                            (amount, user_id))
            self.db.commit()

    def mark_trial_used(self, user_id: int) -> None:
        with self.lock:
            self.db.execute("UPDATE users SET trial_used = 1 WHERE id = ?", (user_id,))
            self.db.commit()

    # ---------- ключи ----------
    def add_keys(self, plan_code: str, payloads: list[str]) -> int:
        now = int(time.time())
        with self.lock:
            self.db.executemany(
                "INSERT INTO keys_pool(plan_code, payload, created_at) VALUES(?,?,?)",
                [(plan_code, p, now) for p in payloads])
            self.db.commit()
        return len(payloads)

    def keys_left(self, plan_code: str) -> int:
        with self.lock:
            row = self.db.execute(
                "SELECT COUNT(*) c FROM keys_pool WHERE plan_code = ? AND used = 0",
                (plan_code,)).fetchone()
        return int(row["c"]) if row else 0

    def pool(self, plan_code: str | None = None) -> list[dict]:
        sql = "SELECT * FROM keys_pool"
        args: list = []
        if plan_code:
            sql += " WHERE plan_code = ?"
            args.append(plan_code)
        sql += " ORDER BY used, id"
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def clear_unused_keys(self) -> int:
        with self.lock:
            cur = self.db.execute("DELETE FROM keys_pool WHERE used = 0")
            self.db.commit()
            return cur.rowcount

    def set_comment(self, uuid: str, comment: str) -> None:
        with self.lock:
            self.db.execute(
                "UPDATE keys_pool SET comment = ? WHERE payload LIKE ?",
                (comment, f"vless://{uuid}@%"))
            self.db.commit()

    def take_key(self, plan_code: str, order_id: int, prefer_host: str = "") -> str | None:
        with self.lock:
            row = None
            if prefer_host:
                row = self.db.execute(
                    "SELECT id, payload FROM keys_pool WHERE plan_code = ? AND used = 0"
                    " AND payload LIKE ? ORDER BY id LIMIT 1",
                    (plan_code, "%" + prefer_host + "%")).fetchone()
            if row is None:
                row = self.db.execute(
                    "SELECT id, payload FROM keys_pool WHERE plan_code = ? AND used = 0"
                    " ORDER BY id LIMIT 1", (plan_code,)).fetchone()
            if row is None:
                return None
            self.db.execute("UPDATE keys_pool SET used = 1, order_id = ? WHERE id = ?",
                            (order_id, row["id"]))
            self.db.commit()
            return row["payload"]

    # ---------- заказы ----------
    def create_order(self, user_id: int, plan: dict, price: int | None = None,
                     balance_used: int = 0) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO orders(user_id, plan_code, title, price, days, balance_used,"
                " created_at) VALUES(?,?,?,?,?,?,?)",
                (user_id, plan["code"], plan["title"],
                 plan["price"] if price is None else price, plan["days"],
                 balance_used, int(time.time())))
            self.db.commit()
            return int(cur.lastrowid)

    def order(self, order_id: int) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return dict(row) if row else {}

    def set_status(self, order_id: int, status: str) -> None:
        with self.lock:
            self.db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
            self.db.commit()

    def set_charge(self, order_id: int, charge_id: str) -> None:
        with self.lock:
            self.db.execute("UPDATE orders SET charge_id = ? WHERE id = ?",
                            (charge_id, order_id))
            self.db.commit()

    def card_pending_orders(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM orders WHERE status = 'card_pending'").fetchall()
        return [dict(r) for r in rows]

    def pending_orders(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM orders WHERE status IN ('new','awaiting') ORDER BY id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def recent_orders(self, limit: int = 20) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self.lock:
            paid = self.db.execute(
                "SELECT COUNT(*) c, COALESCE(SUM(price),0) s FROM orders"
                " WHERE status = 'paid' AND plan_code != 'topup'").fetchone()
            users = self.db.execute("SELECT COUNT(*) c FROM users").fetchone()
            active = self.db.execute(
                "SELECT COUNT(*) c FROM subs WHERE expires_at > ?",
                (int(time.time()),)).fetchone()
        return {"paid_orders": int(paid["c"]), "revenue": int(paid["s"]),
                "users": int(users["c"]), "active_subs": int(active["c"])}

    # ---------- подписка ----------
    def grant(self, user_id: int, days: int, payload: str) -> int:
        now = int(time.time())
        with self.lock:
            row = self.db.execute("SELECT * FROM subs WHERE user_id = ?", (user_id,)).fetchone()
            base = max(now, int(row["expires_at"])) if row else now
            expires = base + days * 86400
            if row:
                self.db.execute(
                    "UPDATE subs SET expires_at = ?, payload = ? WHERE user_id = ?",
                    (expires, payload, user_id))
            else:
                self.db.execute(
                    "INSERT INTO subs(user_id, expires_at, payload) VALUES(?,?,?)",
                    (user_id, expires, payload))
            self.db.commit()
            return expires

    def sub(self, user_id: int) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM subs WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else {}

    def set_reminded(self, user_id: int, day: str) -> None:
        with self.lock:
            self.db.execute("UPDATE subs SET reminded_day = ? WHERE user_id = ?",
                            (day, user_id))
            self.db.commit()

    def expiring_subs(self, days: int) -> list[dict]:
        now = int(time.time())
        deadline = now + days * 86400
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM subs WHERE expires_at > ? AND expires_at <= ?",
                (now, deadline)).fetchall()
        return [dict(r) for r in rows]

    def expired_subs(self, days: int) -> list[dict]:
        """Подписки, истёкшие не позже days дней назад."""
        now = int(time.time())
        since = now - days * 86400
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM subs WHERE expires_at <= ? AND expires_at >= ?",
                (now, since)).fetchall()
        return [dict(r) for r in rows]

    def user(self, user_id: int) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else {}

    def stats_since(self, ts: int) -> dict:
        """Продажи и новые пользователи с момента ts (для ежедневного отчёта)."""
        with self.lock:
            paid = self.db.execute(
                "SELECT COUNT(*) c, COALESCE(SUM(price),0) s FROM orders"
                " WHERE status = 'paid' AND plan_code != 'topup' AND created_at >= ?",
                (ts,)).fetchone()
            users = self.db.execute(
                "SELECT COUNT(*) c FROM users WHERE created_at >= ?", (ts,)).fetchone()
        return {"paid_orders": int(paid["c"]), "revenue": int(paid["s"]),
                "new_users": int(users["c"])}

    def last_paid_order(self, user_id: int) -> dict:
        """Последний оплаченный заказ пользователя (не пополнение)."""
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM orders WHERE user_id = ? AND status = 'paid'"
                " AND plan_code != 'topup' ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        return dict(row) if row else {}

    def setting(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def all_user_ids(self) -> list[int]:
        with self.lock:
            rows = self.db.execute("SELECT id FROM users").fetchall()
        return [r["id"] for r in rows]

    def setting_keys(self, prefix: str) -> list[str]:
        with self.lock:
            rows = self.db.execute("SELECT key FROM settings WHERE key LIKE ?",
                                   (prefix + "%",)).fetchall()
        return [r["key"] for r in rows]

    def del_setting(self, key: str) -> None:
        with self.lock:
            self.db.execute("DELETE FROM settings WHERE key = ?", (key,))
            self.db.commit()

    def set_setting(self, key: str, value: str) -> None:
        with self.lock:
            self.db.execute("INSERT INTO settings(key, value) VALUES(?,?)"
                            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (key, value))
            self.db.commit()

    # ---------- промокоды / подарки ----------
    def create_promo(self, code: str, kind: str, value: str, uses: int = 1,
                     note: str = "") -> bool:
        with self.lock:
            try:
                self.db.execute(
                    "INSERT INTO promo(code, kind, value, uses_left, created_at, note)"
                    " VALUES(?,?,?,?,?,?)",
                    (code.upper(), kind, value, uses, int(time.time()), note))
                self.db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def get_promo(self, code: str) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM promo WHERE code = ?",
                                  (code.upper(),)).fetchone()
        return dict(row) if row else {}

    def use_promo(self, code: str) -> int:
        """Атомарно расходует активацию. Возвращает число фактически списанных активаций."""
        with self.lock:
            cur = self.db.execute(
                "UPDATE promo SET uses_left = uses_left - 1"
                " WHERE code = ? AND uses_left > 0", (code.upper(),))
            self.db.execute("DELETE FROM promo WHERE code = ? AND uses_left <= 0",
                            (code.upper(),))
            self.db.commit()
            return int(cur.rowcount)

    def promo_list(self, limit: int = 20) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM promo ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- отзывы ----------
    def add_review(self, user_id: int, name: str, text: str, photo: str = "",
                   status: str = "pending") -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO reviews(user_id, name, text, photo, status, created_at)"
                " VALUES(?,?,?,?,?,?)",
                (user_id, name, text, photo, status, int(time.time())))
            self.db.commit()
            return int(cur.lastrowid)

    def reviews(self, limit: int = 20, status: str = "approved") -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM reviews WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit)).fetchall()
        return [dict(r) for r in rows]

    def get_review(self, review_id: int) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM reviews WHERE id = ?",
                                  (review_id,)).fetchone()
        return dict(row) if row else {}

    def set_review_status(self, review_id: int, status: str) -> None:
        with self.lock:
            self.db.execute("UPDATE reviews SET status = ? WHERE id = ?", (status, review_id))
            self.db.commit()
