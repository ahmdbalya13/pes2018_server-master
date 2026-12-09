import contextlib
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from config.config import DATABASE_CONFIG


class SubscriptionStore:
    """
    SQLite store for PSN Online ID 12-hour free trials, paid subscriptions, and blacklist/kick enforcement.
    Shares the local SQLite database (WAL mode) with PlayerProfileStore and never stores PSN passwords.
    """

    DEFAULT_SETTINGS = {
        'billing_enabled': '1',
        'auto_trial_enabled': '1',
        'trial_hours': '12',
        'admin_contact': 'Hubungi Admin Server dengan menyertakan ID PSN Anda untuk aktivasi/perpanjangan langganan.',
    }

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or DATABASE_CONFIG.get('sqlite_path', 'data/pes2018_rental.db')
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_db()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS subscription_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS psn_subscriptions (
                    psn_key TEXT PRIMARY KEY,
                    psn_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'trial',
                    plan_label TEXT NOT NULL DEFAULT 'Trial 12 Jam',
                    last_ip TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    expires_at TEXT,
                    notes TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )
            for k, v in self.DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO subscription_settings (key, value) VALUES (?, ?)",
                    (k, v),
                )
            conn.commit()

    @staticmethod
    def normalize_key(psn_id: str) -> str:
        return (psn_id or '').strip().lower()

    @staticmethod
    def is_real_psn_id(psn_id: Optional[str]) -> bool:
        val = (psn_id or '').strip()
        if not val:
            return False
        upper = val.upper()
        if upper.startswith('G442_PS3_') or upper.startswith('PS3-'):
            return False
        return True

    def get_settings(self) -> Dict[str, Any]:
        raw = dict(self.DEFAULT_SETTINGS)
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM subscription_settings").fetchall()
            for r in rows:
                raw[r['key']] = r['value']

        try:
            trial_hours = max(1, int(raw.get('trial_hours', '12')))
        except ValueError:
            trial_hours = 12

        return {
            'billing_enabled': str(raw.get('billing_enabled', '1')) in ('1', 'true', 'True', 'yes'),
            'auto_trial_enabled': str(raw.get('auto_trial_enabled', '1')) in ('1', 'true', 'True', 'yes'),
            'trial_hours': trial_hours,
            'admin_contact': str(raw.get('admin_contact', self.DEFAULT_SETTINGS['admin_contact'])),
        }

    def update_settings(
        self,
        billing_enabled: Optional[bool] = None,
        auto_trial_enabled: Optional[bool] = None,
        trial_hours: Optional[int] = None,
        admin_contact: Optional[str] = None,
    ) -> Dict[str, Any]:
        updates: Dict[str, str] = {}
        if billing_enabled is not None:
            updates['billing_enabled'] = '1' if billing_enabled else '0'
        if auto_trial_enabled is not None:
            updates['auto_trial_enabled'] = '1' if auto_trial_enabled else '0'
        if trial_hours is not None:
            updates['trial_hours'] = str(max(1, min(int(trial_hours), 720)))
        if admin_contact is not None:
            updates['admin_contact'] = str(admin_contact).strip() or self.DEFAULT_SETTINGS['admin_contact']

        if updates:
            with self._connect() as conn:
                for k, v in updates.items():
                    conn.execute(
                        "INSERT INTO subscription_settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (k, v),
                    )
                conn.commit()
        return self.get_settings()

    def _decorate_row(self, row: Dict[str, Any], settings: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
        now = now or datetime.now()
        raw_status = str(row.get('status') or 'trial')
        expires_raw = row.get('expires_at')
        expires_dt: Optional[datetime] = None
        if expires_raw:
            try:
                expires_dt = datetime.fromisoformat(str(expires_raw))
            except ValueError:
                expires_dt = None

        remaining_seconds: Optional[int] = None
        if expires_dt is not None:
            remaining_seconds = int((expires_dt - now).total_seconds())

        if raw_status == 'blocked':
            effective_status = 'blocked'
            is_expired_or_blocked = True
        elif expires_dt is not None and remaining_seconds is not None and remaining_seconds <= 0:
            effective_status = 'expired'
            is_expired_or_blocked = True
        else:
            effective_status = raw_status
            is_expired_or_blocked = False

        allowed = True if not settings['billing_enabled'] else (not is_expired_or_blocked)

        return {
            'psn_key': row['psn_key'],
            'psn_id': row['psn_id'],
            'status': raw_status,
            'effective_status': effective_status,
            'plan_label': row['plan_label'],
            'last_ip': row.get('last_ip') or '',
            'first_seen_at': row['first_seen_at'],
            'expires_at': expires_raw,
            'remaining_seconds': remaining_seconds,
            'remaining_label': self._format_remaining(effective_status, remaining_seconds, expires_dt),
            'notes': row.get('notes') or '',
            'updated_at': row['updated_at'],
            'allowed': allowed,
            'admin_contact': settings['admin_contact'],
        }

    @staticmethod
    def _format_remaining(effective_status: str, remaining_seconds: Optional[int], expires_dt: Optional[datetime]) -> str:
        if effective_status == 'blocked':
            return 'Diblokir Admin'
        if expires_dt is None:
            return 'Tanpa Batas (VIP)'
        if remaining_seconds is None or remaining_seconds <= 0:
            overdue = abs(int(remaining_seconds or 0))
            if overdue < 3600:
                return f"Habis {max(1, overdue // 60)} mnt lalu"
            if overdue < 86400:
                return f"Habis {overdue // 3600} jam lalu"
            return f"Habis {overdue // 86400} hari lalu"

        if remaining_seconds < 3600:
            return f"Sisa {max(1, remaining_seconds // 60)} menit"
        if remaining_seconds < 86400:
            hrs = remaining_seconds // 3600
            mins = (remaining_seconds % 3600) // 60
            return f"Sisa {hrs} jam {mins} mnt"
        days = remaining_seconds // 86400
        hrs = (remaining_seconds % 86400) // 3600
        return f"Sisa {days} hari {hrs} jam"

    def check_or_start_access(self, psn_id: Optional[str], client_ip: str = '') -> Dict[str, Any]:
        settings = self.get_settings()
        if not self.is_real_psn_id(psn_id):
            return {
                'allowed': True,
                'psn_id': psn_id or '',
                'effective_status': 'anonymous',
                'plan_label': 'Bootstrap',
                'remaining_seconds': None,
                'remaining_label': '-',
                'admin_contact': settings['admin_contact'],
            }

        clean_id = str(psn_id).strip()
        key = self.normalize_key(clean_id)
        now = datetime.now()
        now_iso = now.isoformat(timespec='seconds')

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM psn_subscriptions WHERE psn_key = ?",
                (key,),
            ).fetchone()

            if row is None:
                if settings['auto_trial_enabled'] or not settings['billing_enabled']:
                    trial_hrs = settings['trial_hours']
                    exp_iso = (now + timedelta(hours=trial_hrs)).isoformat(timespec='seconds')
                    status_val = 'trial'
                    plan_val = f"Trial {trial_hrs} Jam"
                else:
                    exp_iso = now_iso
                    status_val = 'blocked'
                    plan_val = 'Menunggu Aktivasi Admin'

                conn.execute(
                    """
                    INSERT INTO psn_subscriptions
                        (psn_key, psn_id, status, plan_label, last_ip, first_seen_at, expires_at, notes, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
                    """,
                    (key, clean_id, status_val, plan_val, client_ip or '', now_iso, exp_iso, now_iso),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM psn_subscriptions WHERE psn_key = ?", (key,)).fetchone()
            elif client_ip and row['last_ip'] != client_ip:
                conn.execute(
                    "UPDATE psn_subscriptions SET last_ip = ?, psn_id = ?, updated_at = ? WHERE psn_key = ?",
                    (client_ip, clean_id, now_iso, key),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM psn_subscriptions WHERE psn_key = ?", (key,)).fetchone()

        return self._decorate_row(dict(row), settings, now=now)

    def get_subscription(self, psn_id: str) -> Optional[Dict[str, Any]]:
        key = self.normalize_key(psn_id)
        if not key:
            return None
        settings = self.get_settings()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM psn_subscriptions WHERE psn_key = ?", (key,)).fetchone()
            if not row:
                return None
            return self._decorate_row(dict(row), settings)

    def grant_access(
        self,
        psn_id: str,
        duration_days: int = 0,
        duration_hours: int = 0,
        unlimited: bool = False,
        plan_label: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_id = str(psn_id).strip()
        key = self.normalize_key(clean_id)
        if not key:
            raise ValueError("psn_id is required")

        now = datetime.now()
        now_iso = now.isoformat(timespec='seconds')

        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM psn_subscriptions WHERE psn_key = ?", (key,)).fetchone()

            if unlimited:
                new_status = 'active'
                new_expires = None
                default_label = 'VIP Tanpa Batas'
            elif duration_hours > 0 and duration_days == 0:
                new_status = 'trial' if duration_hours <= 24 else 'active'
                new_expires = (now + timedelta(hours=int(duration_hours))).isoformat(timespec='seconds')
                default_label = f"Trial {int(duration_hours)} Jam" if new_status == 'trial' else f"Paket {int(duration_hours)} Jam"
            else:
                days = max(1, int(duration_days or 30))
                new_status = 'active'
                base_dt = now
                if existing and existing['expires_at'] and existing['status'] == 'active':
                    try:
                        prev_exp = datetime.fromisoformat(existing['expires_at'])
                        if prev_exp > now:
                            base_dt = prev_exp
                    except ValueError:
                        pass
                new_expires = (base_dt + timedelta(days=days)).isoformat(timespec='seconds')
                default_label = f"Langganan {days} Hari"

            final_label = (plan_label or '').strip() or default_label

            if existing:
                final_notes = notes if notes is not None else (existing['notes'] or '')
                conn.execute(
                    """
                    UPDATE psn_subscriptions
                    SET psn_id = ?, status = ?, plan_label = ?, expires_at = ?, notes = ?, updated_at = ?
                    WHERE psn_key = ?
                    """,
                    (clean_id, new_status, final_label, new_expires, final_notes, now_iso, key),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO psn_subscriptions
                        (psn_key, psn_id, status, plan_label, last_ip, first_seen_at, expires_at, notes, updated_at)
                    VALUES (?, ?, ?, ?, '', ?, ?, ?, ?)
                    """,
                    (key, clean_id, new_status, final_label, now_iso, new_expires, notes or '', now_iso),
                )
            conn.commit()

        return self.get_subscription(clean_id)

    def block_access(self, psn_id: str, notes: Optional[str] = None) -> Dict[str, Any]:
        clean_id = str(psn_id).strip()
        key = self.normalize_key(clean_id)
        if not key:
            raise ValueError("psn_id is required")

        now_iso = datetime.now().isoformat(timespec='seconds')
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM psn_subscriptions WHERE psn_key = ?", (key,)).fetchone()
            if existing:
                final_notes = notes if notes is not None else (existing['notes'] or '')
                conn.execute(
                    """
                    UPDATE psn_subscriptions
                    SET psn_id = ?, status = 'blocked', plan_label = 'Diblokir / Blacklist', notes = ?, updated_at = ?
                    WHERE psn_key = ?
                    """,
                    (clean_id, final_notes, now_iso, key),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO psn_subscriptions
                        (psn_key, psn_id, status, plan_label, last_ip, first_seen_at, expires_at, notes, updated_at)
                    VALUES (?, ?, 'blocked', 'Diblokir / Blacklist', '', ?, ?, ?, ?)
                    """,
                    (key, clean_id, now_iso, now_iso, notes or '', now_iso),
                )
            conn.commit()

        return self.get_subscription(clean_id)

    def delete_subscription(self, psn_id: str) -> bool:
        key = self.normalize_key(psn_id)
        if not key:
            return False
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM psn_subscriptions WHERE psn_key = ?", (key,))
            conn.commit()
            return cur.rowcount > 0

    def list_subscriptions(self) -> List[Dict[str, Any]]:
        settings = self.get_settings()
        now = datetime.now()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM psn_subscriptions ORDER BY updated_at DESC"
            ).fetchall()
        return [self._decorate_row(dict(r), settings, now=now) for r in rows]

    def get_summary(self) -> Dict[str, int]:
        items = self.list_subscriptions()
        return {
            'total': len(items),
            'active': sum(1 for x in items if x['effective_status'] == 'active'),
            'trial': sum(1 for x in items if x['effective_status'] == 'trial'),
            'expired': sum(1 for x in items if x['effective_status'] == 'expired'),
            'blocked': sum(1 for x in items if x['effective_status'] == 'blocked'),
        }
