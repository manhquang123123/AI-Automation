"""Dong bo da may cho web app dang story qua S3 (WireGuard + Garage/MinIO).

Robert chay tool tren 2-3 may, S3 thong qua WireGuard. Module nay:
  - Client S3 toi gian (SigV4, chi dung requests + thu vien chuan) —
    PUT/GET/HEAD/DELETE object tren endpoint S3 tuong thich bat ky.
  - Dong bo TOAN BO du lieu: file webapp.db (Pages, hang doi, cai dat,
    log) + vi tri xoay vong profile Muse + state cu fb_poster_state.json.
  - Bau leader bang heartbeat: may dang chay worker that ghi heartbeat
    len S3 moi 60 giay. May khac theo doi: neu heartbeat cu qua 10 phut
    (may leader mat dien / tat ngang) thi 1 may se tiep quan worker
    tai dung diem do (tai DB moi nhat ve roi lam tiep).
  - Chi leader moi duoc xu ly bai + comment + sua du lieu. Follower
    chi doc + tai DB ve de giao dien hien dung. Neu leader khong ghi
    duoc heartbeat (mat mang toi S3) thi tu dung xu ly de tranh 2 may
    cung lam trung 1 bai.
  - Chuyen worker co chu dich: follower bam nut "Chuyen worker sang
    may nay" -> ghi yeu cau len S3 (handover.json). Leader doc duoc
    thi lam xong bai dang do, khong bat bai moi, roi nha quyen
    (heartbeat stopped + chi dinh may nhan). May nhan tiep quan ngay
    (khong cho 10 phut), may khac doi 5 phut (giu cho) roi moi duoc
    tiep quan neu may nhan khong nhan.

Cau hinh S3 (endpoint/bucket/key/secret) luu RIENG tung may trong file
s3_config.json (khong nam trong DB — may follower can no TRUOC khi tai
duoc DB). Machine ID luu trong machine_id.json (tao 1 lan).
"""

import hashlib
import hmac
import json
import os
import random
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse

import requests

# --- Thoi gian (giay) ---
HEARTBEAT_INTERVAL = 60    # leader ghi heartbeat moi 60s
HEARTBEAT_STALE = 600      # 10 phut khong thay heartbeat -> leader chet
SYNC_TICK = 30             # luong sync kiem tra moi 30s
DB_UPLOAD_INTERVAL = 60    # leader day DB dinh ky moi 60s (+ ngay khi co thay doi)
TAKEOVER_BACKOFF = (5, 15)  # cho ngau nhien truoc khi tiep quan (tranh 2 may cung cuop)
HANDOVER_BACKOFF = (0.5, 1.5)  # tiep quan theo chi dinh: nhanh, khong can cho lau
HANDOVER_REQUEST_MAX_AGE = 30 * 60  # yeu cau chuyen qua 30p thi bo (cu)
HANDOVER_RESERVE_SECONDS = 5 * 60   # giu cho may duoc chi dinh 5p, qua thi ai cung tiep quan duoc
HANDOVER_IDLE_SECONDS = 30  # leader phai ranh lien tuc 30s moi nha quyen
STUCK_RESET_SECONDS = 15 * 60  # bai 'processing' cu hon 15p moi reset khi tiep quan
ERROR_LOG_INTERVAL = 30 * 60   # loi S3 chi ghi log 1 lan / 30 phut

# --- Role ---
ROLE_OFF = "off"          # sync tat / chua cau hinh
ROLE_UNKNOWN = "unknown"  # khong noi duoc S3 (khong xu ly, khong tiep quan)
ROLE_LEADER = "leader"    # may nay dang chay worker that
ROLE_FOLLOWER = "follower"  # theo doi, leader la may khac

DEFAULT_PREFIX = "ai-automation/"     # khác tool dang-bai-HT để không ghi đè dữ liệu của nhau
CONFIG_FILE = "s3_config.json"
MACHINE_FILE = "machine_id.json"


def _base_dir(base_dir=None):
    if base_dir:
        return base_dir
    import paths
    return paths.DATA_DIR


# ---------------------------------------------------------------------------
# Cau hinh local + machine ID (khong dong bo — rieng tung may)
# ---------------------------------------------------------------------------

def default_config():
    # Region mặc định là "garage" (S3 ở nhà chạy Garage, region garage).
    # SigV4 ký theo region nên để sai region thì server từ chối dù key đúng.
    return {"enabled": False, "endpoint": "", "bucket": "",
            "access_key": "", "secret_key": "", "region": "garage",
            "prefix": DEFAULT_PREFIX}


def load_config(base_dir=None):
    cfg = default_config()
    path = os.path.join(_base_dir(base_dir), CONFIG_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
        for k in cfg:
            if k in data:
                cfg[k] = data[k]
    except (OSError, ValueError):
        pass
    cfg["enabled"] = bool(cfg.get("enabled"))
    return cfg


def save_config(cfg, base_dir=None):
    """Luu cau hinh S3 (chi cac key biet). Ghi nguyen tu."""
    data = default_config()
    for k in data:
        if k in (cfg or {}):
            data[k] = cfg[k]
    data["enabled"] = bool(data.get("enabled"))
    path = os.path.join(_base_dir(base_dir), CONFIG_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    return data


def config_complete(cfg):
    """Du thong tin de noi S3 chua (endpoint/bucket/key/secret)?"""
    return bool((cfg.get("endpoint") or "").strip() and
                (cfg.get("bucket") or "").strip() and
                (cfg.get("access_key") or "").strip() and
                (cfg.get("secret_key") or "").strip())


def get_machine_id(base_dir=None):
    """ID on dinh cua may nay (tao 1 lan, luu local). Tra ve
    (machine_id, machine_name)."""
    path = os.path.join(_base_dir(base_dir), MACHINE_FILE)
    host = socket.gethostname() or "may"

    def save(info):
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(info, f)
            os.replace(tmp, path)
        except OSError:
            pass

    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f) or {}
    except (OSError, ValueError):
        data = {}
    # "host" = may da tao file. data/ duoc chep sang may khac thi phai co ma
    # moi, khong thi 2 may tuong la 1 va cung lam worker (dang trung bai).
    if data.get("machine_id") and data.get("host", host) == host:
        if "host" not in data:       # file cu: ghi them ten may
            save(dict(data, host=host))
        return data["machine_id"], data.get("machine_name") or host
    mid = f"{host}-{uuid.uuid4().hex[:8]}"
    save({"machine_id": mid, "machine_name": host, "host": host})
    return mid, host


# ---------------------------------------------------------------------------
# Client S3 toi gian (SigV4, path-style: {endpoint}/{bucket}/{key})
# ---------------------------------------------------------------------------

def _hmac_sha256(key, msg):
    if isinstance(key, str):
        key = key.encode("utf-8")
    if isinstance(msg, str):
        msg = msg.encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).digest()


def _signing_key(secret, date_stamp, region, service="s3"):
    k_date = _hmac_sha256("AWS4" + secret, date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


class S3Client:
    """PUT/GET/HEAD/DELETE object. Moi ham tra ve (ket qua, loi):
    loi None = thanh cong. GET tra (bytes | None, loi, last_modified):
    bytes None + loi None = object chua co (404)."""

    def __init__(self, endpoint, bucket, access_key, secret_key,
                 region="garage"):
        self.endpoint = (endpoint or "").rstrip("/")
        self.bucket = (bucket or "").strip()
        self.access_key = (access_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.region = (region or "garage").strip() or "garage"

    def _url(self, key):
        return f"{self.endpoint}/{self.bucket}/{quote(key, safe='/~')}"

    def _request(self, method, key, data=None, timeout=30):
        url = self._url(key)
        body = data if data is not None else b""
        payload_hash = hashlib.sha256(body).hexdigest()
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        host = urlparse(url).netloc
        canonical_uri = urlparse(url).path or "/"
        headers = {"host": host, "x-amz-content-sha256": payload_hash,
                   "x-amz-date": amz_date}
        signed = ";".join(sorted(headers))
        canonical_headers = "".join(f"{k}:{headers[k].strip()}\n"
                                    for k in sorted(headers))
        canonical_req = "\n".join([
            method, canonical_uri, "", canonical_headers, signed,
            payload_hash])
        scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256", amz_date, scope,
            hashlib.sha256(canonical_req.encode("utf-8")).hexdigest()])
        sig = hmac.new(_signing_key(self.secret_key, date_stamp,
                                    self.region),
                       string_to_sign.encode("utf-8"),
                       hashlib.sha256).hexdigest()
        headers["Authorization"] = (
            "AWS4-HMAC-SHA256 "
            f"Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed}, Signature={sig}")
        try:
            resp = requests.request(method, url, headers=headers,
                                    data=body if method in ("PUT", "POST")
                                    else None, timeout=timeout)
        except requests.RequestException as e:
            return None, f"không nối được S3 ({self.endpoint}): {e}"
        return resp, None

    @staticmethod
    def _last_modified(resp):
        lm = resp.headers.get("Last-Modified")
        if not lm:
            return None
        try:
            dt = parsedate_to_datetime(lm)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None

    def put(self, key, data, timeout=30):
        resp, err = self._request("PUT", key, data, timeout)
        if err:
            return False, err
        if resp.status_code not in (200, 201, 204):
            return False, (f"S3 PUT {key} lỗi HTTP {resp.status_code}: "
                           f"{resp.text[:200]}")
        return True, None

    def get(self, key, timeout=30):
        resp, err = self._request("GET", key, None, timeout)
        if err:
            return None, err, None
        if resp.status_code == 404:
            return None, None, None
        if resp.status_code != 200:
            return None, (f"S3 GET {key} lỗi HTTP {resp.status_code}: "
                          f"{resp.text[:200]}"), None
        return resp.content, None, self._last_modified(resp)

    def head(self, key, timeout=15):
        resp, err = self._request("HEAD", key, None, timeout)
        if err:
            return False, None, err
        if resp.status_code == 404:
            return False, None, None
        if resp.status_code != 200:
            return False, None, (f"S3 HEAD {key} lỗi HTTP "
                                 f"{resp.status_code}: {resp.text[:200]}")
        return True, self._last_modified(resp), None

    def delete(self, key, timeout=15):
        resp, err = self._request("DELETE", key, None, timeout)
        if err:
            return False, err
        if resp.status_code not in (200, 201, 204, 404):
            return False, (f"S3 DELETE {key} lỗi HTTP {resp.status_code}: "
                           f"{resp.text[:200]}")
        return True, None


def test_connection(cfg):
    """Thu ghi + doc + xoa 1 object nho. Tra ve (ok, loi)."""
    if not config_complete(cfg):
        return False, "chưa điền đủ Endpoint/Bucket/Access Key/Secret Key"
    client = S3Client(cfg["endpoint"], cfg["bucket"], cfg["access_key"],
                      cfg["secret_key"], cfg.get("region") or "garage")
    prefix = (cfg.get("prefix") or DEFAULT_PREFIX)
    key = prefix + "connection-test.json"
    ok, err = client.put(key, b'{"test": true}')
    if not ok:
        return False, err
    data, err, _lm = client.get(key)
    if err:
        return False, err
    if data is None:
        return False, "ghi được nhưng đọc lại không thấy object"
    ok, err = client.delete(key)
    if not ok:
        return False, err
    return True, None


# ---------------------------------------------------------------------------
# SyncManager: heartbeat + bau leader + day/keo DB
# ---------------------------------------------------------------------------

def _utcnow_iso():
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(s):
    try:
        dt = datetime.fromisoformat(str(s))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


class SyncManager:
    """Giu role + chay 1 buoc dong bo moi lan tick() duoc goi (luong
    sync cua worker goi moi 30 giay). Khong tu tao luong."""

    def __init__(self, base_dir=None):
        self.base_dir = _base_dir(base_dir)
        self._lock = threading.Lock()
        self._config = load_config(self.base_dir)
        self._client = self._build_client()
        self.machine_id, self.machine_name = get_machine_id(self.base_dir)
        self.role = ROLE_OFF
        self.role_ready = threading.Event()
        self.current_item_fn = None  # worker gan vao: () -> dict | None
        self._dirty = False
        self._last_upload = 0.0
        self._last_download = 0.0
        self._last_remote_db_mtime = None
        self._last_heartbeat_write = 0.0
        self._heartbeat_ok = None  # None: chua thu ghi; True/False: lan ghi gan nhat
        self._leader = None  # heartbeat cua leader hien tai (dict)
        self._last_error = None
        self._last_error_logged = 0.0
        self._role_logged = None
        # Chuyen worker co chu dich (nut "Chuyen worker sang may nay"):
        # _handover_pending = id may xin chuyen (leader giu);
        # _handover_requested = thoi diem may nay gui yeu cau (follower giu).
        self.handover_pending = None
        self._handover_pending_name = None
        self._handover_requested = 0.0
        self._idle_since = None  # leader ranh tu luc nao (de nhan quyen)

    # -- cau hinh --

    def _build_client(self):
        cfg = self._config
        if not config_complete(cfg):
            return None
        return S3Client(cfg["endpoint"], cfg["bucket"], cfg["access_key"],
                        cfg["secret_key"], cfg.get("region") or "garage")

    def reload_config(self):
        with self._lock:
            self._config = load_config(self.base_dir)
            self._client = self._build_client()
            if not self.enabled():
                self._set_role(ROLE_OFF)

    def enabled(self):
        return bool(self._config.get("enabled")) and self._client is not None

    def configured(self):
        return config_complete(self._config)

    def _prefix(self):
        p = (self._config.get("prefix") or DEFAULT_PREFIX).strip()
        return p if p.endswith("/") else p + "/"

    def _key(self, name):
        return self._prefix() + name

    # -- trang thai --

    def is_leader(self):
        return self.role == ROLE_LEADER

    def mark_dirty(self):
        with self._lock:
            self._dirty = True

    def _set_role(self, role):
        changed = self.role != role
        self.role = role
        self.role_ready.set()
        if changed and role != self._role_logged:
            self._role_logged = role
            import webapp_db as db
            if role == ROLE_LEADER:
                db.add_log("info", "Đồng bộ: máy này là LEADER "
                                   "(đang chạy worker thật).")
            elif role == ROLE_FOLLOWER:
                name = (self._leader or {}).get("machine_name") or "máy khác"
                db.add_log("info", f"Đồng bộ: máy này THEO DÕI — "
                                   f"worker đang chạy ở {name}.")
            elif role == ROLE_UNKNOWN:
                db.add_log("warn", "Đồng bộ: không nối được S3 — "
                                   "tạm dừng xử lý để tránh trùng bài.")

    def _log_error(self, msg):
        now = time.time()
        if now - self._last_error_logged < ERROR_LOG_INTERVAL:
            return
        self._last_error_logged = now
        import webapp_db as db
        db.add_log("error", f"Đồng bộ: {msg}")

    def status(self):
        with self._lock:
            leader = dict(self._leader) if self._leader else None
            return {
                "enabled": self.enabled(),
                "configured": self.configured(),
                "role": self.role,
                "machine_id": self.machine_id,
                "machine_name": self.machine_name,
                "leader": leader,
                "last_upload": self._last_upload or None,
                "last_download": self._last_download or None,
                "last_error": self._last_error,
                "handover_pending": self._handover_pending_name,
                "handover_requested": bool(self._handover_requested),
            }

    # -- heartbeat --

    def read_heartbeat(self, timeout=10):
        """Doc heartbeat tu S3. Tra ve (hb dict | None, last_modified,
        loi | None). hb None + loi None = chua co heartbeat."""
        if self._client is None:
            return None, None, "chưa cấu hình S3"
        data, err, lm = self._client.get(self._key("heartbeat.json"),
                                         timeout=timeout)
        if err:
            return None, None, err
        if data is None:
            return None, None, None
        try:
            hb = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, lm, "heartbeat trên S3 không phải JSON"
        return hb if isinstance(hb, dict) else None, lm, None

    def write_heartbeat(self, status="running", handover_to=None):
        """Ghi heartbeat cua may nay. Tra ve (ok, loi).
        handover_to: khi dung de chuyen worker co chu dich — chi dinh
        may duoc tiep quan (may khac thay se doi, khong cuop)."""
        if self._client is None:
            return False, "chưa cấu hình S3"
        current = None
        if self.current_item_fn is not None:
            try:
                current = self.current_item_fn()
            except Exception:
                current = None
        hb = {"machine_id": self.machine_id,
              "machine_name": self.machine_name,
              "status": status,
              "updated_at": _utcnow_iso(),
              "current": current}
        if handover_to:
            hb["handover_to"] = handover_to
        ok, err = self._client.put(
            self._key("heartbeat.json"),
            json.dumps(hb, ensure_ascii=False).encode("utf-8"))
        self._heartbeat_ok = bool(ok)
        if ok:
            self._last_heartbeat_write = time.time()
            with self._lock:
                # Heartbeat stopped = khong con leader: xoa cache de
                # UI/guard khong hien ten may cu (chinh minh) lam leader.
                self._leader = hb if status == "running" else None
        return ok, err

    @staticmethod
    def heartbeat_fresh(hb, last_modified, now=None):
        """Heartbeat con tuoi khong? Dung Last-Modified cua S3 (gio
        server, khong phu thuoc dong ho cac may lech nhau); fallback
        ve updated_at trong noi dung neu thieu header."""
        now = now or datetime.now(timezone.utc)
        if hb is None:
            return False
        if (hb.get("status") or "") == "stopped":
            return False
        ref = last_modified or _parse_iso(hb.get("updated_at"))
        if ref is None:
            return False
        return (now - ref).total_seconds() < HEARTBEAT_STALE

    def write_allowed(self):
        """May nay co duoc sua du lieu khong? (dung cho webapp chan
        ghi khi la follower). Tra ve (duoc_sua, ten_leader).
        Chi chan khi CHAC CHAN co leader khac dang song; moi truong
        hop khac (sync tat, chua ro, S3 loi) thi cho sua."""
        if not self.enabled():
            return True, None
        if self.role == ROLE_FOLLOWER:
            name = (self._leader or {}).get("machine_name") or "máy khác"
            return False, name
        if self.role == ROLE_LEADER:
            return True, None
        # Worker chua chay / role chua xac dinh: doc truc tiep heartbeat.
        hb, lm, err = self.read_heartbeat()
        if err or hb is None:
            return True, None
        if hb.get("machine_id") == self.machine_id:
            return True, None
        if self.heartbeat_fresh(hb, lm):
            return False, hb.get("machine_name") or "máy khác"
        return True, None

    # -- chuyen worker co chu dich (nut "Chuyen worker sang may nay") --

    def request_handover(self):
        """May nay (follower) xin chuyen worker ve minh: ghi yeu cau
        len S3, leader doc duoc se lam xong bai dang do roi nha quyen.
        Tra ve (ok, loi)."""
        if self._client is None:
            return False, "chưa cấu hình S3"
        if not self.enabled():
            return False, "chưa bật đồng bộ"
        req = {"requested_by": self.machine_id,
               "machine_name": self.machine_name,
               "requested_at": _utcnow_iso(),
               "status": "requested"}
        ok, err = self._client.put(
            self._key("handover.json"),
            json.dumps(req, ensure_ascii=False).encode("utf-8"))
        if ok:
            self._handover_requested = time.time()
        return ok, err

    def read_handover_request(self):
        """Doc yeu cau chuyen worker. Tra ve (req dict | None, loi).
        None + loi None = khong co yeu cau."""
        if self._client is None:
            return None, "chưa cấu hình S3"
        data, err, _lm = self._client.get(self._key("handover.json"))
        if err:
            return None, err
        if data is None:
            return None, None
        try:
            req = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None, None
        return req if isinstance(req, dict) else None, None

    def _current_item(self):
        if self.current_item_fn is None:
            return None
        try:
            return self.current_item_fn()
        except Exception:
            return None

    def _check_handover_request(self):
        """Leader: co may khac xin chuyen worker khong? Co thi ghi nho
        (worker se khong bat bai moi nua) va khi ranh thi nha quyen."""
        req, err = self.read_handover_request()
        if err is not None:
            return  # doc loi: giu nguyen trang thai, thu lai tick sau
        if req is None or req.get("status") != "requested":
            self.handover_pending = None
            self._handover_pending_name = None
            self._idle_since = None
            return
        if req.get("requested_by") == self.machine_id:
            return  # yeu cau cua chinh minh (cu): bo qua
        asked = _parse_iso(req.get("requested_at"))
        if asked is None or (datetime.now(timezone.utc) - asked
                             ).total_seconds() > HANDOVER_REQUEST_MAX_AGE:
            return  # yeu cau cu qua 30p: bo qua
        target = req.get("requested_by")
        if self.handover_pending != target:
            import webapp_db as db
            db.add_log("info",
                       f"Đồng bộ: {req.get('machine_name') or 'máy khác'} "
                       f"xin chuyển worker sang đó — sẽ nhả quyền sau "
                       f"khi làm xong bài hiện tại.")
        self.handover_pending = target
        self._handover_pending_name = (req.get("machine_name") or
                                       "máy khác")
        # Chi nha quyen khi ranh LIEN TUC du 30s: tranh truong hop
        # worker vua xong 1 bai, chua kip bat bai moi (khoang nghi
        # 5s giua 2 bai) ma sync doc duoc "ranh" roi nha quyen som.
        if self._current_item() is not None:
            self._idle_since = None
            return
        now = time.time()
        if self._idle_since is None:
            self._idle_since = now
            return
        if now - self._idle_since >= HANDOVER_IDLE_SECONDS:
            self.release_for_handover(target)

    def release_for_handover(self, target_id):
        """Leader nha quyen cho may target: day DB lan cuoi + ghi
        heartbeat stopped (chi dinh target) + xoa yeu cau. Sau do
        may nay ve che do theo doi. Tra ve True neu nha xong."""
        if not self.enabled() or self.role != ROLE_LEADER:
            return False
        import webapp_db as db
        name = self._handover_pending_name or "máy khác"
        db.add_log("info", f"Đồng bộ: đã làm xong bài hiện tại — "
                           f"chuyển worker sang {name}.")
        ok, err = self.upload_all()
        if not ok:
            self._last_error = err
            self._log_error(f"không đẩy được DB lần cuối trước khi "
                            f"chuyển: {err}")
        ok, err = self.write_heartbeat("stopped", handover_to=target_id)
        if not ok:
            self._last_error = err
            self._log_error(f"không ghi được heartbeat để chuyển: {err}")
            return False  # giu quyen, thu lai tick sau
        if self._client is not None:
            self._client.delete(self._key("handover.json"))
        self.handover_pending = None
        self._handover_pending_name = None
        self._idle_since = None
        self._set_role(ROLE_FOLLOWER)
        return True

    # -- day/keo du lieu --

    def upload_all(self):
        """Snapshot DB + day len S3 (kem state cu neu co). Tra ve (ok, loi)."""
        import webapp_db as db
        if self._client is None:
            return False, "chưa cấu hình S3"
        tmp = os.path.join(self.base_dir, ".webapp_upload.db")
        try:
            db.snapshot_db(tmp)
            with open(tmp, "rb") as f:
                data = f.read()
        except OSError as e:
            return False, f"không snapshot được DB: {e}"
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        ok, err = self._client.put(self._key("webapp.db"), data)
        if not ok:
            return False, err
        for name in ("fb_poster_state.json",):
            path = os.path.join(self.base_dir, name)
            if not os.path.exists(path):
                continue
            try:
                with open(path, "rb") as f:
                    blob = f.read()
            except OSError:
                continue
            ok, err = self._client.put(self._key(name), blob)
            if not ok:
                return False, err
        with self._lock:
            self._dirty = False
            self._last_upload = time.time()
            self._last_error = None
        return True, None

    def download_all(self):
        """Tai DB moi nhat ve + restore. Tra ve (ok, loi)."""
        import webapp_db as db
        if self._client is None:
            return False, "chưa cấu hình S3"
        data, err, lm = self._client.get(self._key("webapp.db"))
        if err:
            return False, err
        if data is None:
            return False, "trên S3 chưa có file webapp.db"
        tmp = os.path.join(self.base_dir, ".webapp_download.db")
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            db.restore_db(tmp)
        except (OSError, ValueError) as e:
            return False, f"không restore được DB tải về: {e}"
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        with self._lock:
            self._last_download = time.time()
            self._last_remote_db_mtime = lm
            self._last_error = None
        return True, None

    def _remote_db_newer(self):
        """DB tren S3 co moi hon lan tai truoc khong? (HEAD
        Last-Modified). Khong xac dinh duoc thi coi la moi (tai lai
        cho chac)."""
        if self._client is None:
            return False
        exists, lm, err = self._client.head(self._key("webapp.db"))
        if err or not exists:
            return False
        if lm is None or self._last_remote_db_mtime is None:
            return True
        return lm > self._last_remote_db_mtime

    # -- 1 buoc dong bo (luong sync goi moi 30s) --

    def tick(self, stop_event=None):
        """Doc heartbeat -> quyet dinh role -> lam viec cua role do.
        stop_event: dung backoff tiep quan som neu worker dang dung."""
        if not self.enabled():
            self._set_role(ROLE_OFF)
            return
        hb, lm, err = self.read_heartbeat()
        if err:
            self._last_error = err
            self._log_error(err)
            self._set_role(ROLE_UNKNOWN)
            return
        now = time.time()
        if hb is not None and self.heartbeat_fresh(hb, lm):
            with self._lock:
                self._leader = hb
            if hb.get("machine_id") == self.machine_id:
                # Chi (re)claim leader khi ghi heartbeat THANH CONG —
                # neu lan ghi truoc loi (S3 khong nhan ghi) thi khong
                # duoc tu nhan leader tro lai chi vi heartbeat cu van
                # tuoi (se flap leader/unknown va co the lam trung bai
                # voi may da tiep quan).
                if self._heartbeat_ok is not True:
                    ok, err = self.write_heartbeat("running")
                    if not ok:
                        self._last_error = err
                        self._log_error(
                            f"không ghi được heartbeat: {err}")
                        self._set_role(ROLE_UNKNOWN)
                        return
                self._set_role(ROLE_LEADER)
                self._leader_tick(now)
            else:
                # Tai DB TRUOC roi moi ghi log doi role — restore DB
                # se ghi de bang logs, log viet truoc restore se mat.
                self._follower_tick()
                self._set_role(ROLE_FOLLOWER)
            return
        # Heartbeat cu / da dung / chua co.
        if hb is not None and (hb.get("status") or "") == "stopped":
            target = hb.get("handover_to")
            if target == self.machine_id:
                # Leader chi dinh chuyen cho may nay -> tiep quan ngay.
                self._try_takeover(stop_event, fast=True)
                return
            if target:
                # Giu cho may duoc chi dinh 5 phut: may khac doi,
                # khong cuop. Qua 5p ma may do khong nhan thi ai
                # cung tiep quan duoc (du phong).
                ref = lm or _parse_iso(hb.get("updated_at"))
                if ref is not None and (
                        datetime.now(timezone.utc) - ref
                        ).total_seconds() < HANDOVER_RESERVE_SECONDS:
                    self._follower_tick()
                    self._set_role(ROLE_FOLLOWER)
                    return
        # Heartbeat cu / chua co / het giu cho -> tiep quan binh thuong.
        self._try_takeover(stop_event)

    def _leader_tick(self, now):
        if now - self._last_heartbeat_write >= HEARTBEAT_INTERVAL:
            ok, err = self.write_heartbeat("running")
            if not ok:
                self._last_error = err
                self._log_error(f"không ghi được heartbeat: {err}")
                # Khong chung minh duoc minh con song -> dung xu ly
                # de may khac tiep quan, tranh 2 may cung lam.
                self._set_role(ROLE_UNKNOWN)
                return
        with self._lock:
            dirty = self._dirty
            last_up = self._last_upload
        if dirty or now - last_up >= DB_UPLOAD_INTERVAL:
            ok, err = self.upload_all()
            if not ok:
                self._last_error = err
                self._log_error(f"không đẩy được DB lên S3: {err}")
        # Co may khac xin chuyen worker sang do khong?
        self._check_handover_request()

    def _follower_tick(self):
        if self._remote_db_newer():
            ok, err = self.download_all()
            if not ok:
                self._last_error = err
                self._log_error(f"không tải được DB từ S3: {err}")
        # Neu may nay dang cho chuyen worker: kiem tra yeu cau cua
        # minh con khong (may khac co the ghi de yeu cau moi hon).
        if self._handover_requested:
            req, err = self.read_handover_request()
            if err is None and (req is None or req.get("requested_by")
                                != self.machine_id):
                self._handover_requested = 0.0

    def _try_takeover(self, stop_event=None, fast=False):
        # Cho ngau nhien roi doc lai — neu trong luc cho co may khac
        # tiep quan truoc thi heartbeat da tuoi, minh o lai follower.
        # fast=True (duoc chi dinh chuyen cho): cho rat ngan.
        wait = random.uniform(*(HANDOVER_BACKOFF if fast
                                else TAKEOVER_BACKOFF))
        deadline = time.time() + wait
        while time.time() < deadline:
            if stop_event is not None and stop_event.is_set():
                return
            time.sleep(0.5)
        hb, lm, err = self.read_heartbeat()
        if err:
            self._last_error = err
            self._set_role(ROLE_UNKNOWN)
            return
        if hb is not None and self.heartbeat_fresh(hb, lm):
            with self._lock:
                self._leader = hb
            self._set_role(ROLE_FOLLOWER)
            return
        # Van khong co leader song -> tiep quan: ghi heartbeat truoc
        # (nhan quyen), roi tai DB moi nhat ve.
        ok, err = self.write_heartbeat("running")
        if not ok:
            self._last_error = err
            self._log_error(f"không ghi được heartbeat để tiếp quản: {err}")
            self._set_role(ROLE_UNKNOWN)
            return
        import webapp_db as db
        ok, err = self.download_all()
        if not ok:
            # Chua co DB tren S3 (may dau tien chay) thi khong sao —
            # dung DB local hien co, day len ngay sau khi nhan role.
            if "chưa có file webapp.db" not in (err or ""):
                self._last_error = err
                self._log_error(f"tiếp quản nhưng không tải được DB: {err}")
                self._set_role(ROLE_UNKNOWN)
                return
        n = db.recover_stuck_items_older_than(STUCK_RESET_SECONDS)
        if n:
            db.add_log("warn", f"Tiếp quản worker: {n} bài kẹt ở trạng thái "
                               f"đang làm (máy cũ tắt ngang) — đưa về chờ.")
        self._set_role(ROLE_LEADER)
        self._handover_requested = 0.0
        db.add_log("info", "Tiếp quản worker: máy này đã thành LEADER.")
        # Don yeu cau chuyen cua minh (neu leader xoa sot) de no
        # khong kich hoat chuyen nguoc lai sau nay.
        req, err = self.read_handover_request()
        if err is None and req is not None and req.get("requested_by") \
                == self.machine_id and self._client is not None:
            self._client.delete(self._key("handover.json"))
        # Day DB ngay (kem log tiep quan + bai ket vua reset) de may
        # khac thay dung trang thai moi nhat.
        ok, err = self.upload_all()
        if not ok:
            self._last_error = err
            self._log_error(f"không đẩy được DB lên S3 sau tiếp quản: {err}")
            self.mark_dirty()

    def release(self):
        """Nha quyen leader khi dung worker: day DB lan cuoi + ghi
        heartbeat 'stopped' de may khac tiep quan NGAY (khoi doi
        10 phut). Chi goi khi worker that su dung (bai dang lam da xong)."""
        if not self.enabled() or self.role != ROLE_LEADER:
            return
        import webapp_db as db
        # Dung worker (chua chuyen xong thi yeu cau chuyen cung het
        # hieu luc — heartbeat stopped khong chi dinh ai, may nao
        # cung tiep quan duoc ke ca may da xin chuyen).
        self.handover_pending = None
        self._handover_pending_name = None
        self._idle_since = None
        db.add_log("info", "Đồng bộ: đã dừng worker, nhả quyền leader — "
                           "máy khác có thể tiếp quản ngay.")
        ok, err = self.upload_all()
        if not ok:
            self._last_error = err
            self._log_error(f"không đẩy được DB lần cuối: {err}")
        ok, err = self.write_heartbeat("stopped")
        if not ok:
            self._last_error = err
            self._log_error(f"không ghi được heartbeat stopped: {err}")
        self._set_role(ROLE_OFF)
