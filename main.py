import os
import re
import json
import time
import random
import string
import asyncio
from datetime import datetime
from collections import deque
from urllib import request as url_request

import requests
from user_agent import generate_user_agent

from telethon import TelegramClient, events, Button
from telethon.sessions import StringSession
from telethon.errors import (
    FloodWaitError,
    UsernameOccupiedError,
    UsernameInvalidError,
    UsernamePurchaseAvailableError,
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneCodeExpiredError,
    PasswordHashInvalidError,
    PhoneNumberBannedError,
    PhoneNumberFloodError,
    ChannelsAdminPublicTooMuchError,
    ChatAdminRequiredError,
    RPCError
)
from telethon.tl.functions.account import (
    CheckUsernameRequest as AccountCheckUsernameRequest,
    UpdateUsernameRequest as AccountUpdateUsernameRequest
)
from telethon.tl.functions.channels import (
    CheckUsernameRequest as ChannelCheckUsernameRequest,
    UpdateUsernameRequest as ChannelUpdateUsernameRequest
)
from telethon.tl.functions.auth import ResendCodeRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputUserSelf, Channel

# ================= الإعدادات الأساسية =================
OWNER_ID = 8084315215
BOT_TOKEN = "9282702185:AAGZu0RBpf8Qe_-i_NjorzgkP53Z4Xco8sA"

DEFAULT_API_ID = int(os.getenv("API_ID", "2040"))
DEFAULT_API_HASH = os.getenv("API_HASH", "b18441a1ff607e10a989891a5462e627")

DATA_FILE = "data.json"
BACKUP_FILE = "cloud_backup.json"
CLOUD_BACKUP_URL = os.getenv("CLOUD_BACKUP_URL", "").strip()
CLOUD_BACKUP_TOKEN = os.getenv("CLOUD_BACKUP_TOKEN", "").strip()

DEFAULT_PATTERN = "حرف1_رقم1_حرف1"
DEFAULT_DELAY_MODE = "random"
DEFAULT_FIXED_DELAY = 3.0

# إعدادات فلتر Fragment (الافتراضية)
DEFAULT_FRAGMENT_ENABLED = True
DEFAULT_FRAGMENT_HASH = os.getenv("FRAGMENT_HASH", "227443505f25fcccd9").strip()
FRAGMENT_COOKIES = {
    "stel_ssid": os.getenv("FRAGMENT_STEL_SSID", "da62745ef7a769fb4d_1510026423265317690").strip(),
    "stel_dt": os.getenv("FRAGMENT_STEL_DT", "-180").strip(),
}


# ================= دوال مساعدة للأنماط والفاصل والهدنة وFragment =================
def parse_patterns_input(raw_text):
    if not raw_text:
        return []
    parts = re.split(r"[,\n،|]+", str(raw_text))
    result = []
    for p in parts:
        item = p.strip()
        if item and item not in result:
            result.append(item)
    return result


def resolve_account_api(acc_info):
    if isinstance(acc_info, dict):
        raw_id = acc_info.get("api_id")
        raw_hash = str(acc_info.get("api_hash") or "").strip()
        if raw_id and raw_hash:
            try:
                return int(raw_id), raw_hash
            except (ValueError, TypeError):
                pass
    return DEFAULT_API_ID, DEFAULT_API_HASH


def has_custom_api(acc_info):
    if not isinstance(acc_info, dict):
        return False
    return bool(acc_info.get("api_id") and str(acc_info.get("api_hash") or "").strip())


def normalize_user_record(user_obj, user_id):
    if not isinstance(user_obj, dict):
        user_obj = {}

    raw_patterns = user_obj.get("patterns")
    if isinstance(raw_patterns, list):
        cleaned = [str(p).strip() for p in raw_patterns if str(p).strip()]
    else:
        cleaned = []

    if not cleaned:
        single_pat = str(user_obj.get("pattern") or DEFAULT_PATTERN).strip()
        cleaned = parse_patterns_input(single_pat) or [DEFAULT_PATTERN]

    delay_mode = user_obj.get("delay_mode", DEFAULT_DELAY_MODE)
    if delay_mode not in ("random", "fixed"):
        delay_mode = DEFAULT_DELAY_MODE

    try:
        fixed_delay = float(user_obj.get("fixed_delay", DEFAULT_FIXED_DELAY))
        if fixed_delay < 0.2 or fixed_delay > 3600:
            fixed_delay = DEFAULT_FIXED_DELAY
    except (ValueError, TypeError):
        fixed_delay = DEFAULT_FIXED_DELAY

    cooldown_enabled = bool(user_obj.get("cooldown_enabled", False))
    try:
        cooldown_attempts = int(user_obj.get("cooldown_attempts", 20))
        if cooldown_attempts < 1:
            cooldown_attempts = 20
    except (ValueError, TypeError):
        cooldown_attempts = 20

    try:
        cooldown_minutes = float(user_obj.get("cooldown_minutes", 5.0))
        if cooldown_minutes <= 0:
            cooldown_minutes = 5.0
    except (ValueError, TypeError):
        cooldown_minutes = 5.0

    fragment_enabled = bool(user_obj.get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED))
    fragment_hash = str(user_obj.get("fragment_hash") or DEFAULT_FRAGMENT_HASH).strip() or DEFAULT_FRAGMENT_HASH

    raw_accounts = user_obj.get("accounts")
    clean_accounts = {}
    if isinstance(raw_accounts, dict):
        for ph, acc_info in raw_accounts.items():
            phone_key = str(ph).strip()
            if isinstance(acc_info, dict):
                entry = {"session": str(acc_info.get("session") or "").strip()}
                if acc_info.get("api_id") and str(acc_info.get("api_hash") or "").strip():
                    try:
                        entry["api_id"] = int(acc_info["api_id"])
                        entry["api_hash"] = str(acc_info["api_hash"]).strip()
                    except (ValueError, TypeError):
                        pass
                clean_accounts[phone_key] = entry
            elif isinstance(acc_info, str) and acc_info.strip():
                clean_accounts[phone_key] = {"session": acc_info.strip()}

    raw_channels = user_obj.get("channels")
    clean_channels = {}
    if isinstance(raw_channels, dict):
        for ch_key, ch_info in raw_channels.items():
            if isinstance(ch_info, dict) and ch_info.get("ref"):
                clean_channels[str(ch_key)] = {
                    "ref": str(ch_info["ref"]).strip(),
                    "title": str(ch_info.get("title") or ch_info["ref"]).strip(),
                    "selected": bool(ch_info.get("selected", True))
                }

    return {
        "expires_at": 9999999999 if int(user_id) == OWNER_ID else user_obj.get("expires_at", 0),
        "sniped_count": int(user_obj.get("sniped_count", 0) or 0),
        "patterns": cleaned,
        "pattern": cleaned[0],
        "auto_claim": bool(user_obj.get("auto_claim", True)),
        "delay_mode": delay_mode,
        "fixed_delay": fixed_delay,
        "cooldown_enabled": cooldown_enabled,
        "cooldown_attempts": cooldown_attempts,
        "cooldown_minutes": cooldown_minutes,
        "fragment_enabled": fragment_enabled,
        "fragment_hash": fragment_hash,
        "accounts": clean_accounts,
        "channels": clean_channels
    }


def _normalize_full_db(loaded):
    normalized_users = {}
    for uid_key, u_val in loaded.get("users", {}).items():
        normalized_users[str(uid_key)] = normalize_user_record(u_val, uid_key)
    if str(OWNER_ID) not in normalized_users:
        normalized_users[str(OWNER_ID)] = normalize_user_record({}, OWNER_ID)
    return {
        "keys": loaded.get("keys", {}) if isinstance(loaded.get("keys"), dict) else {},
        "users": normalized_users
    }


def _fetch_remote_cloud_sync():
    if not CLOUD_BACKUP_URL:
        return None
    try:
        headers = {"Accept": "application/json"}
        if CLOUD_BACKUP_TOKEN:
            headers["Authorization"] = f"Bearer {CLOUD_BACKUP_TOKEN}"
        req = url_request.Request(CLOUD_BACKUP_URL, headers=headers, method="GET")
        with url_request.urlopen(req, timeout=6) as resp:
            if resp.status == 200:
                raw = resp.read().decode("utf-8")
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and "users" in parsed:
                    return _normalize_full_db(parsed)
    except Exception:
        return None
    return None


def _push_remote_cloud_sync(payload_str):
    if not CLOUD_BACKUP_URL:
        return
    try:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if CLOUD_BACKUP_TOKEN:
            headers["Authorization"] = f"Bearer {CLOUD_BACKUP_TOKEN}"
        data_bytes = payload_str.encode("utf-8")
        req = url_request.Request(CLOUD_BACKUP_URL, data=data_bytes, headers=headers, method="POST")
        with url_request.urlopen(req, timeout=6):
            pass
    except Exception:
        pass


# ================= إدارة قاعدة البيانات والحفظ السحابي =================
def load_data():
    candidates = []
    for path in (DATA_FILE, BACKUP_FILE):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict) and "users" in loaded:
                        candidates.append((os.path.getmtime(path), _normalize_full_db(loaded)))
            except Exception:
                continue

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]

    remote_data = _fetch_remote_cloud_sync()
    if remote_data:
        save_data(remote_data, push_remote=False)
        return remote_data

    default_data = {
        "keys": {},
        "users": {
            str(OWNER_ID): normalize_user_record({}, OWNER_ID)
        }
    }
    save_data(default_data, push_remote=False)
    return default_data


def _write_atomic(target_path, content_str):
    tmp_path = f"{target_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content_str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, target_path)


def save_data(data, push_remote=True):
    try:
        serialized = json.dumps(data, ensure_ascii=False, indent=4)
    except Exception:
        return

    for path in (DATA_FILE, BACKUP_FILE):
        try:
            _write_atomic(path, serialized)
        except Exception:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(serialized)
            except Exception:
                pass

    if push_remote and CLOUD_BACKUP_URL:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(asyncio.to_thread(_push_remote_cloud_sync, serialized))
        except RuntimeError:
            _push_remote_cloud_sync(serialized)


db = load_data()


def ensure_user(user_id):
    uid = str(user_id)
    if uid not in db["users"]:
        db["users"][uid] = normalize_user_record({}, user_id)
        save_data(db)
    else:
        db["users"][uid] = normalize_user_record(db["users"][uid], user_id)
        if int(user_id) == OWNER_ID:
            db["users"][uid]["expires_at"] = 9999999999


def is_authorized(user_id):
    if user_id == OWNER_ID:
        return True
    uid = str(user_id)
    if uid not in db["users"]:
        return False
    return db["users"][uid].get("expires_at", 0) > time.time()


def get_sleep_duration(u_data):
    if u_data.get("delay_mode") == "fixed":
        try:
            val = float(u_data.get("fixed_delay", DEFAULT_FIXED_DELAY))
            return max(0.2, min(3600.0, val))
        except (ValueError, TypeError):
            return DEFAULT_FIXED_DELAY
    return random.uniform(2.5, 4.0)


def format_delay_label(u_data):
    if u_data.get("delay_mode") == "fixed":
        sec = u_data.get("fixed_delay", DEFAULT_FIXED_DELAY)
        return f"ثابت ({sec:g} ث) ⏱️"
    return "عشوائي (2.5 - 4 ث) 🎲"


def format_cooldown_label(u_data):
    if u_data.get("cooldown_enabled", False):
        atts = u_data.get("cooldown_attempts", 20)
        mins = u_data.get("cooldown_minutes", 5.0)
        return f"مفعلة ✅ (كل {atts} محاولة يريح {mins:g} د)"
    return "معطلة ❌"


def format_fragment_label(u_data):
    if u_data.get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED):
        return "مفعل ✅ (فلتر أولي)"
    return "معطل ❌"


def check_fragment_sync(username, fragment_hash):
    """
    يرجع:
    - True: يستحق التحقق والتثبيت عبر Telethon
    - False: معروض في مزاد/مباع/مأخوذ على Fragment (نتخطاه سريعاً)
    - None: تعذر الوصول للموقع (نرجع لفحص Telethon مباشرة)
    """
    frag_hash = (fragment_hash or DEFAULT_FRAGMENT_HASH).strip()
    if not frag_hash:
        return None

    headers = {
        "authority": "fragment.com",
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
        "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
        "origin": "https://fragment.com",
        "referer": f"https://fragment.com/?query={username}",
        "user-agent": str(generate_user_agent()),
        "x-requested-with": "XMLHttpRequest",
    }
    payload = {
        "type": "usernames",
        "sort": "",
        "filter": "",
        "query": username,
        "method": "searchAuctions",
    }
    try:
        resp = requests.post(
            "https://fragment.com/api",
            params={"hash": frag_hash},
            cookies=FRAGMENT_COOKIES,
            headers=headers,
            data=payload,
            timeout=5,
        )
        if resp.status_code != 200:
            return None
        text = resp.text or ""
        if "Unavailable" in text:
            return True
        if any(k in text for k in ("For sale", "On auction", "Sold", "Taken")):
            return False
        return True
    except Exception:
        return None


# ================= متغيرات التشغيل بالذاكرة =================
user_states = {}
active_tasks = {}
live_logs = {}
found_cache = set()
user_tested_cache = {}

bot = TelegramClient("bot_session", DEFAULT_API_ID, DEFAULT_API_HASH)


def pick_unique_username(user_id, pattern):
    if user_id not in user_tested_cache:
        user_tested_cache[user_id] = deque(maxlen=4000)
    cache = user_tested_cache[user_id]

    for _ in range(25):
        candidate = generate_from_pattern(pattern)
        if candidate not in cache:
            cache.append(candidate)
            return candidate

    fallback = generate_from_pattern(pattern)
    cache.append(fallback)
    return fallback


# ================= مولد اليوزرات الذكي =================
def _tokenize_pattern_part(part_str):
    tokens = []
    i = 0
    n = len(part_str)
    while i < n:
        ch = part_str[i]
        if ch.isspace() or ch == "_":
            i += 1
            continue

        matched_word = None
        for kw in ("حرف", "رقم", "عشوائي", "مكرر", "نفسه", "repeat", "rep"):
            if part_str[i:].startswith(kw):
                matched_word = kw
                break

        if matched_word:
            j = i + len(matched_word)
            num_suffix = ""
            while j < n and part_str[j].isdigit():
                num_suffix += part_str[j]
                j += 1
            tokens.append(("word", matched_word + num_suffix))
            i = j
            continue

        if ch.lower() in ("l", "d", "x"):
            j = i + 1
            num_suffix = ""
            while j < n and part_str[j].isdigit():
                num_suffix += part_str[j]
                j += 1
            if num_suffix or (j == n or not part_str[j].isalnum()):
                tokens.append(("word", ch.lower() + num_suffix))
                i = j
                continue

        if ch.isascii() and ch.isalnum():
            j = i
            literal_buf = ""
            while j < n and part_str[j].isascii() and part_str[j].isalnum():
                rest = part_str[j:]
                if any(rest.startswith(kw) for kw in ("حرف", "رقم", "عشوائي", "مكرر", "نفسه")):
                    break
                literal_buf += part_str[j].lower()
                j += 1
            if literal_buf:
                tokens.append(("literal", literal_buf))
            i = j
            continue

        i += 1

    return tokens


def generate_from_pattern(pattern_str):
    clean = str(pattern_str or DEFAULT_PATTERN).strip()
    clean = re.sub(r"\s*_\s*", "_", clean)

    underscore_parts = clean.split("_")
    final_parts = []

    letter_memory = {}
    digit_memory = {}
    last_char = ""
    is_first_char = True

    for part in underscore_parts:
        tokens = _tokenize_pattern_part(part)
        sub_res = ""

        for kind, val in tokens:
            if kind == "literal":
                lit = val
                if is_first_char and lit and lit[0].isdigit():
                    lit = random.choice(string.ascii_lowercase) + lit
                sub_res += lit
                last_char = lit[-1]
                is_first_char = False
                continue

            t = val.lower()

            if t in ("مكرر", "نفسه", "repeat", "rep"):
                ch = last_char if last_char else random.choice(string.ascii_lowercase)
                if is_first_char and ch.isdigit():
                    ch = random.choice(string.ascii_lowercase)
                sub_res += ch
                last_char = ch
                is_first_char = False
                continue

            m = re.match(r"^(حرف|رقم|عشوائي|l|d|x)(\d+)?$", t)
            if m:
                base_type = m.group(1)
                group_id = m.group(2)

                if base_type in ("حرف", "l"):
                    if group_id:
                        if group_id not in letter_memory:
                            letter_memory[group_id] = random.choice(string.ascii_lowercase)
                        ch = letter_memory[group_id]
                    else:
                        ch = random.choice(string.ascii_lowercase)

                elif base_type in ("رقم", "d"):
                    if group_id:
                        if group_id not in digit_memory:
                            digit_memory[group_id] = random.choice(string.digits)
                        ch = digit_memory[group_id]
                    else:
                        ch = random.choice(string.digits)

                    if is_first_char:
                        ch = random.choice(string.ascii_lowercase)

                else:
                    pool = string.ascii_lowercase if is_first_char else (string.ascii_lowercase + string.digits)
                    if group_id:
                        key = f"x_{group_id}"
                        if key not in letter_memory:
                            letter_memory[key] = random.choice(pool)
                        ch = letter_memory[key]
                    else:
                        ch = random.choice(pool)

                sub_res += ch
                last_char = ch
                is_first_char = False

        if sub_res:
            final_parts.append(sub_res)

    result = "_".join(final_parts)
    result = re.sub(r"[^a-z0-9_]", "", result.lower())
    result = re.sub(r"_+", "_", result).strip("_")

    if not result:
        return f"{random.choice(string.ascii_lowercase)}_{random.choice(string.digits)}_{random.choice(string.ascii_lowercase)}"
    if result[0].isdigit():
        result = random.choice(string.ascii_lowercase) + result

    return result[:32]


# ================= دوال مساعدة للاتصال =================
async def get_current_account_username(client):
    try:
        users = await client(GetUsersRequest([InputUserSelf()]))
        if users and getattr(users[0], "username", None):
            return users[0].username
    except Exception:
        pass
    return None


async def _safe_disconnect(client):
    if not client:
        return
    try:
        if client.is_connected():
            await client.disconnect()
    except Exception:
        pass


async def _safe_send(chat_id, text, buttons=None):
    try:
        await bot.send_message(chat_id, text, buttons=buttons)
    except Exception:
        pass


def parse_channel_identifier(raw_text):
    text = str(raw_text or "").strip()
    if not text:
        return None
    if text.startswith("-100") and text[1:].isdigit():
        return int(text)
    if text.isdigit():
        return int(f"-100{text}")
    m = re.search(r"(?:https?://)?(?:t\.me|telegram\.me)/([a-zA-Z0-9_]{3,})", text)
    if m:
        uname = m.group(1)
        if uname.lower() not in ("joinchat", "s", "c"):
            return f"@{uname}"
    if text.startswith("@"):
        cleaned = "@" + re.sub(r"[^a-zA-Z0-9_]", "", text[1:])
        return cleaned if len(cleaned) >= 4 else None
    if re.match(r"^[a-zA-Z][a-zA-Z0-9_]{2,}$", text):
        return f"@{text}"
    return None


# ================= محرك الصيد على الحساب نفسه =================
async def sniper_worker(user_id, phone, acc_info):
    uid = str(user_id)
    ensure_user(user_id)

    if user_id not in live_logs:
        live_logs[user_id] = {}

    log_key = f"📱 {phone}"
    live_logs[user_id][log_key] = {
        "current": "جاري الاتصال...",
        "active_pattern": "-",
        "attempts": 0,
        "status": "يربط الحساب 🔄",
        "history": deque(maxlen=6)
    }

    session_str = acc_info.get("session", "") if isinstance(acc_info, dict) else str(acc_info)
    acc_api_id, acc_api_hash = resolve_account_api(acc_info)

    client = TelegramClient(StringSession(session_str), acc_api_id, acc_api_hash)
    batch_counter = 0

    try:
        await client.connect()
        if not await client.is_user_authorized():
            live_logs[user_id][log_key]["status"] = "الجلسة منتهية ❌"
            await _safe_send(user_id, f"⚠️ الحساب `{phone}` خرج من الجلسة، يرجى إضافته من جديد.")
            return

        existing_username = await get_current_account_username(client)
        if existing_username:
            await _safe_send(
                user_id,
                f"ℹ️ الحساب `{phone}` عليه يوزر حالي `@{existing_username}`. في حال صيد يوزر جديد مع تفعيل التثبيت التلقائي سيتم استبداله."
            )

        live_logs[user_id][log_key]["status"] = "شغال يصيد (حساب) 🟢"

        while True:
            if not is_authorized(user_id):
                live_logs[user_id][log_key]["status"] = "انتهى الاشتراك 🛑"
                await _safe_send(user_id, "⏰ انتهت مدة مفتاح التفعيل الخاص بك! توقف الصيد تلقائياً.")
                break

            ensure_user(user_id)
            u_cfg = db["users"][uid]

            if u_cfg.get("cooldown_enabled", False):
                max_batch = u_cfg.get("cooldown_attempts", 20)
                rest_mins = u_cfg.get("cooldown_minutes", 5.0)
                if batch_counter >= max_batch:
                    batch_counter = 0
                    now_str = datetime.now().strftime("%H:%M:%S")
                    live_logs[user_id][log_key]["status"] = f"💤 في هدنة ({rest_mins:g} دقيقة)..."
                    live_logs[user_id][log_key]["history"].appendleft(f"💤 هدنة {rest_mins:g}د بعد {max_batch} محاولة [{now_str}]")
                    await asyncio.sleep(rest_mins * 60)
                    live_logs[user_id][log_key]["status"] = "شغال يصيد (حساب) 🟢"

            user_patterns = u_cfg.get("patterns") or [DEFAULT_PATTERN]
            pattern = random.choice(user_patterns)
            auto_claim = u_cfg.get("auto_claim", True)
            username = pick_unique_username(user_id, pattern)

            live_logs[user_id][log_key]["current"] = f"@{username}"
            live_logs[user_id][log_key]["active_pattern"] = pattern
            live_logs[user_id][log_key]["attempts"] += 1
            batch_counter += 1
            now_str = datetime.now().strftime("%H:%M:%S")

            if u_cfg.get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED):
                frag_ok = await asyncio.to_thread(check_fragment_sync, username, u_cfg.get("fragment_hash"))
                if frag_ok is False:
                    live_logs[user_id][log_key]["history"].appendleft(f"⏭️ @{username} [{pattern}] (تخطي Fragment) [{now_str}]")
                    await asyncio.sleep(0.15)
                    continue

            try:
                is_avail = await client(AccountCheckUsernameRequest(username))
                if is_avail:
                    if auto_claim:
                        current_user = await get_current_account_username(client)
                        if current_user and current_user.lower() == username.lower():
                            live_logs[user_id][log_key]["history"].appendleft(f"ℹ️ @{username} [{pattern}] (مثبت مسبقاً) [{now_str}]")
                            await asyncio.sleep(get_sleep_duration(u_cfg))
                            continue

                        await client(AccountUpdateUsernameRequest(username))
                        db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1
                        save_data(db)

                        live_logs[user_id][log_key]["history"].appendleft(f"✅ @{username} [{pattern}] (تم التثبيت!) [{now_str}]")
                        live_logs[user_id][log_key]["status"] = f"صاد @{username} وتوقف لحمايته 🏆"

                        replaced_note = f"\n🔄 **تم استبدال اليوزر السابق:** `@{current_user}`" if current_user else ""
                        msg = (
                            f"🎉 **مبروك! تم صيد وتثبيت يوزر جديد على الحساب!**\n\n"
                            f"🔹 **اليوزر:** @{username}\n"
                            f"🔣 **النمط المطابق:** `{pattern}`\n"
                            f"📱 **الحساب:** `{phone}`{replaced_note}\n"
                            f"🎯 **عدد المحاولات:** `{live_logs[user_id][log_key]['attempts']}`\n\n"
                            f"ℹ️ *تم إيقاف الصيد على هذا الرقم تلقائياً لحماية اليوزر.*"
                        )
                        await _safe_send(user_id, msg)
                        if user_id != OWNER_ID:
                            await _safe_send(OWNER_ID, f"🔔 المستخدم `{user_id}` صاد اليوزر @{username} بالنمط `{pattern}` على الحساب `{phone}`!")
                        break
                    else:
                        if username not in found_cache:
                            found_cache.add(username)
                            db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1
                            save_data(db)
                            live_logs[user_id][log_key]["history"].appendleft(f"🟢 @{username} [{pattern}] (متاح!) [{now_str}]")

                            msg = (
                                f"🚨 **لقطة! يوزر متاح للصيد الآن:**\n\n"
                                f"🔹 **اليوزر المتاح:** @{username}\n"
                                f"🔣 **النمط المطابق:** `{pattern}`\n"
                                f"📱 **بواسطة الحساب:** `{phone}`\n"
                                f"⚙️ **وضع التثبيت التلقائي:** معطل (إشعار فقط)"
                            )
                            await _safe_send(user_id, msg)
                else:
                    live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")

            except FloodWaitError as e:
                live_logs[user_id][log_key]["history"].appendleft(f"⏳ حظر مؤقت {e.seconds}ث [{now_str}]")
                if e.seconds > 300:
                    hours_left = round(e.seconds / 3600, 1)
                    live_logs[user_id][log_key]["status"] = f"متوقف لحظر طويل ({hours_left} س) 🛑"
                    active_tasks.get(user_id, {}).pop(log_key, None)
                    await _safe_send(
                        user_id,
                        f"🛑 **تم إيقاف الحساب `{phone}` تلقائياً** لحظر `FloodWait` طويل (`{e.seconds}` ثانية ≈ `{hours_left}` ساعة)."
                    )
                    break

                live_logs[user_id][log_key]["status"] = f"استراحة FloodWait ({e.seconds} ث) ⏳"
                await asyncio.sleep(e.seconds + 2)
                live_logs[user_id][log_key]["status"] = "شغال يصيد (حساب) 🟢"
            except UsernamePurchaseAvailableError:
                live_logs[user_id][log_key]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
            except UsernameOccupiedError:
                live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")
            except UsernameInvalidError:
                live_logs[user_id][log_key]["history"].appendleft(f"🚫 @{username} [{pattern}] (محظور) [{now_str}]")
            except RPCError as e:
                err_name = e.__class__.__name__
                if "Purchase" in err_name or "FRAGMENT" in str(e).upper():
                    live_logs[user_id][log_key]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
                else:
                    live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مرفوض) [{now_str}]")
            except (ConnectionError, OSError):
                live_logs[user_id][log_key]["status"] = "إعادة اتصال بالسيرفر 🔄"
                await asyncio.sleep(3)
                try:
                    await client.connect()
                except Exception:
                    pass
                live_logs[user_id][log_key]["status"] = "شغال يصيد (حساب) 🟢"
            except Exception:
                await asyncio.sleep(2)

            ensure_user(user_id)
            await asyncio.sleep(get_sleep_duration(db["users"][uid]))

    except asyncio.CancelledError:
        if user_id in live_logs and log_key in live_logs[user_id]:
            live_logs[user_id][log_key]["status"] = "متوقف 🛑"
    except Exception:
        if user_id in live_logs and log_key in live_logs[user_id]:
            live_logs[user_id][log_key]["status"] = "توقف غير متوقع ⚠️"
    finally:
        await _safe_disconnect(client)


# ================= محرك الصيد على القنوات (متوازي بدون تكرار) =================
async def channel_sniper_worker(user_id, phone, acc_info, ch_id, ch_info):
    uid = str(user_id)
    ensure_user(user_id)

    if user_id not in live_logs:
        live_logs[user_id] = {}

    ch_title = ch_info.get("title") or ch_info.get("ref") or ch_id
    ch_ref = ch_info.get("ref")
    log_key = f"📢 {ch_title}"

    live_logs[user_id][log_key] = {
        "current": "جاري ربط القناة...",
        "active_pattern": "-",
        "attempts": 0,
        "status": f"يربط القناة عبر {phone} 🔄",
        "history": deque(maxlen=6)
    }

    session_str = acc_info.get("session", "") if isinstance(acc_info, dict) else str(acc_info)
    acc_api_id, acc_api_hash = resolve_account_api(acc_info)

    client = TelegramClient(StringSession(session_str), acc_api_id, acc_api_hash)
    batch_counter = 0

    try:
        await client.connect()
        if not await client.is_user_authorized():
            live_logs[user_id][log_key]["status"] = "جلسة الحساب منتهية ❌"
            await _safe_send(user_id, f"⚠️ تعذر تشغيل القناة `{ch_title}` لأن جلسة الحساب `{phone}` منتهية.")
            return

        target_ref = int(ch_ref) if str(ch_ref).lstrip("-").isdigit() else ch_ref
        entity = await client.get_entity(target_ref)
        if not isinstance(entity, Channel):
            live_logs[user_id][log_key]["status"] = "ليست قناة صالحة ❌"
            await _safe_send(user_id, f"⚠️ `{ch_title}` ليست قناة صالحة للصيد.")
            return

        input_channel = await client.get_input_entity(entity)
        live_logs[user_id][log_key]["status"] = f"شغال يصيد على القناة ({phone}) 🟢"

        while True:
            if not is_authorized(user_id):
                live_logs[user_id][log_key]["status"] = "انتهى الاشتراك 🛑"
                break

            ensure_user(user_id)
            u_cfg = db["users"][uid]

            if u_cfg.get("cooldown_enabled", False):
                max_batch = u_cfg.get("cooldown_attempts", 20)
                rest_mins = u_cfg.get("cooldown_minutes", 5.0)
                if batch_counter >= max_batch:
                    batch_counter = 0
                    now_str = datetime.now().strftime("%H:%M:%S")
                    live_logs[user_id][log_key]["status"] = f"💤 في هدنة ({rest_mins:g} د)..."
                    live_logs[user_id][log_key]["history"].appendleft(f"💤 هدنة {rest_mins:g}د بعد {max_batch} محاولة [{now_str}]")
                    await asyncio.sleep(rest_mins * 60)
                    live_logs[user_id][log_key]["status"] = f"شغال يصيد على القناة ({phone}) 🟢"

            user_patterns = u_cfg.get("patterns") or [DEFAULT_PATTERN]
            pattern = random.choice(user_patterns)
            auto_claim = u_cfg.get("auto_claim", True)
            username = pick_unique_username(user_id, pattern)

            live_logs[user_id][log_key]["current"] = f"@{username}"
            live_logs[user_id][log_key]["active_pattern"] = pattern
            live_logs[user_id][log_key]["attempts"] += 1
            batch_counter += 1
            now_str = datetime.now().strftime("%H:%M:%S")

            if u_cfg.get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED):
                frag_ok = await asyncio.to_thread(check_fragment_sync, username, u_cfg.get("fragment_hash"))
                if frag_ok is False:
                    live_logs[user_id][log_key]["history"].appendleft(f"⏭️ @{username} [{pattern}] (تخطي Fragment) [{now_str}]")
                    await asyncio.sleep(0.15)
                    continue

            try:
                is_avail = await client(ChannelCheckUsernameRequest(channel=input_channel, username=username))
                if is_avail:
                    if auto_claim:
                        await client(ChannelUpdateUsernameRequest(channel=input_channel, username=username))
                        db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1

                        if ch_id in db["users"][uid]["channels"]:
                            db["users"][uid]["channels"][ch_id]["ref"] = f"@{username}"
                            db["users"][uid]["channels"][ch_id]["selected"] = False
                        save_data(db)

                        live_logs[user_id][log_key]["history"].appendleft(f"✅ @{username} [{pattern}] (تم تثبيته بالقناة!) [{now_str}]")
                        live_logs[user_id][log_key]["status"] = f"صاد @{username} وتوقفت القناة 🏆"

                        msg = (
                            f"🎉 **مبروك! تم صيد وتثبيت يوزر على القناة بنجاح!**\n\n"
                            f"📢 **القناة:** `{ch_title}`\n"
                            f"🔹 **اليوزر الجديد:** @{username}\n"
                            f"🔣 **النمط المطابق:** `{pattern}`\n"
                            f"📱 **عبر الحساب:** `{phone}`\n"
                            f"🎯 **عدد المحاولات:** `{live_logs[user_id][log_key]['attempts']}`\n\n"
                            f"ℹ️ *تم إيقاف الصيد على هذه القناة تلقائياً لحماية اليوزر، وتستمر باقي القنوات في الصيد.*"
                        )
                        await _safe_send(user_id, msg)
                        if user_id != OWNER_ID:
                            await _safe_send(OWNER_ID, f"🔔 المستخدم `{user_id}` صاد اليوزر @{username} على القناة `{ch_title}` بالنمط `{pattern}`!")
                        break
                    else:
                        if username not in found_cache:
                            found_cache.add(username)
                            db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1
                            save_data(db)
                            live_logs[user_id][log_key]["history"].appendleft(f"🟢 @{username} [{pattern}] (متاح!) [{now_str}]")

                            msg = (
                                f"🚨 **لقطة! يوزر متاح للصيد الآن:**\n\n"
                                f"🔹 **اليوزر المتاح:** @{username}\n"
                                f"🔣 **النمط المطابق:** `{pattern}`\n"
                                f"📢 **بواسطة فحص القناة:** `{ch_title}`\n"
                                f"⚙️ **وضع التثبيت التلقائي:** معطل (إشعار فقط)"
                            )
                            await _safe_send(user_id, msg)
                else:
                    live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")

            except ChannelsAdminPublicTooMuchError:
                live_logs[user_id][log_key]["status"] = "وصلت للحد الأقصى للقنوات العامة ❌"
                await _safe_send(
                    user_id,
                    f"⚠️ الحساب `{phone}` وصل للحد الأقصى لعدد القنوات العامة المسموحة في تليجرام؛ تعذر تعيين يوزر عام للقناة `{ch_title}`."
                )
                break
            except ChatAdminRequiredError:
                live_logs[user_id][log_key]["status"] = "الحساب ليس مالك القناة ❌"
                await _safe_send(
                    user_id,
                    f"⚠️ الحساب `{phone}` لا يملك صلاحية تغيير يوزر القناة `{ch_title}` (يجب أن يكون منشئ القناة)."
                )
                break
            except FloodWaitError as e:
                live_logs[user_id][log_key]["history"].appendleft(f"⏳ حظر مؤقت {e.seconds}ث [{now_str}]")
                if e.seconds > 300:
                    hours_left = round(e.seconds / 3600, 1)
                    live_logs[user_id][log_key]["status"] = f"متوقف لحظر طويل ({hours_left} س) 🛑"
                    active_tasks.get(user_id, {}).pop(log_key, None)
                    await _safe_send(
                        user_id,
                        f"🛑 **تم إيقاف القناة `{ch_title}` تلقائياً** لحظر `FloodWait` طويل (`{e.seconds}` ثانية ≈ `{hours_left}` ساعة)."
                    )
                    break

                live_logs[user_id][log_key]["status"] = f"استراحة FloodWait ({e.seconds} ث) ⏳"
                await asyncio.sleep(e.seconds + 2)
                live_logs[user_id][log_key]["status"] = f"شغال يصيد على القناة ({phone}) 🟢"
            except UsernamePurchaseAvailableError:
                live_logs[user_id][log_key]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
            except UsernameOccupiedError:
                live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")
            except UsernameInvalidError:
                live_logs[user_id][log_key]["history"].appendleft(f"🚫 @{username} [{pattern}] (محظور) [{now_str}]")
            except RPCError as e:
                err_name = e.__class__.__name__
                if "Purchase" in err_name or "FRAGMENT" in str(e).upper():
                    live_logs[user_id][log_key]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
                else:
                    live_logs[user_id][log_key]["history"].appendleft(f"❌ @{username} [{pattern}] (مرفوض) [{now_str}]")
            except (ConnectionError, OSError):
                live_logs[user_id][log_key]["status"] = "إعادة اتصال بالسيرفر 🔄"
                await asyncio.sleep(3)
                try:
                    await client.connect()
                except Exception:
                    pass
                live_logs[user_id][log_key]["status"] = f"شغال يصيد على القناة ({phone}) 🟢"
            except Exception:
                await asyncio.sleep(2)

            ensure_user(user_id)
            await asyncio.sleep(get_sleep_duration(db["users"][uid]))

    except asyncio.CancelledError:
        if user_id in live_logs and log_key in live_logs[user_id]:
            live_logs[user_id][log_key]["status"] = "متوقف 🛑"
    except Exception as e:
        if user_id in live_logs and log_key in live_logs[user_id]:
            live_logs[user_id][log_key]["status"] = "تعذر الوصول للقناة ⚠️"
        await _safe_send(user_id, f"⚠️ تعذر تشغيل الصيد على القناة `{ch_title}`:\n`{e}`")
    finally:
        await _safe_disconnect(client)


def stop_user_tasks(user_id, specific_key=None):
    if user_id not in active_tasks:
        return 0
    stopped = 0
    keys = [specific_key] if specific_key else list(active_tasks[user_id].keys())
    for k in keys:
        task = active_tasks[user_id].pop(k, None)
        if task and not task.done():
            task.cancel()
            stopped += 1
        if user_id in live_logs and k in live_logs[user_id]:
            live_logs[user_id][k]["status"] = "متوقف 🛑"
    return stopped


# ================= لوحة تسجيل الأرقام والكود و API الحساب =================
def _describe_code_delivery(sent_code_obj):
    delivery_type = type(getattr(sent_code_obj, "type", None)).__name__
    if "App" in delivery_type:
        return "داخل **تطبيق تليجرام نفسه** (محادثة Telegram الرسمية) وليس SMS"
    if "Sms" in delivery_type:
        return "رسالة نصية **SMS** على شريحة الهاتف"
    if "Call" in delivery_type:
        return "**مكالمة صوتية** على الهاتف"
    return "تطبيق تليجرام أو رسالة SMS"


def build_login_pad_view(phone, entered_digits, delivery_hint="", api_id=None):
    shown_code = " ".join(entered_digits) if entered_digits else "—"
    hint_block = f"📍 **مكان وصول الكود:** {delivery_hint}\n" if delivery_hint else ""
    api_block = f"🔑 **API ID المستخدم:** `{api_id}`\n" if api_id else ""
    text = (
        f"📲 **لوحة تسجيل الدخول للحساب:** `{phone}`\n"
        f"{api_block}"
        f"{hint_block}\n"
        f"🔢 **الكود المدخل حالياً:** `{shown_code}`\n\n"
        "أدخل الكود عبر **الأزرار بالأسفل** أو **اكتبه في رسالة** ثم اضغط **✅ تأكيد الكود**:"
    )
    buttons = [
        [Button.inline("1", b"otp_d:1"), Button.inline("2", b"otp_d:2"), Button.inline("3", b"otp_d:3")],
        [Button.inline("4", b"otp_d:4"), Button.inline("5", b"otp_d:5"), Button.inline("6", b"otp_d:6")],
        [Button.inline("7", b"otp_d:7"), Button.inline("8", b"otp_d:8"), Button.inline("9", b"otp_d:9")],
        [Button.inline("⌫ مسح", b"otp_back"), Button.inline("0", b"otp_d:0"), Button.inline("🧹 تصفير", b"otp_clear")],
        [Button.inline("✅ تأكيد الكود", b"otp_submit")],
        [Button.inline("🔄 إعادة إرسال الكود (SMS)", b"otp_resend")],
        [Button.inline("❌ إلغاء التسجيل", b"cancel_action")]
    ]
    return text, buttons


async def _send_login_code_for_state(msg_or_event, user_id, state_info):
    phone = state_info["phone"]
    acc_api_id = state_info.get("api_id", DEFAULT_API_ID)
    acc_api_hash = state_info.get("api_hash", DEFAULT_API_HASH)
    client = TelegramClient(StringSession(), acc_api_id, acc_api_hash)

    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        delivery_hint = _describe_code_delivery(sent)
        state_info["state"] = "awaiting_code"
        state_info["client"] = client
        state_info["phone_code_hash"] = sent.phone_code_hash
        state_info["delivery_hint"] = delivery_hint
        state_info["otp_digits"] = []
        user_states[user_id] = state_info

        pad_text, pad_btns = build_login_pad_view(phone, [], delivery_hint, api_id=acc_api_id)
        if hasattr(msg_or_event, "edit"):
            await msg_or_event.edit(f"📩 **تم طلب الكود للحساب `{phone}` بنجاح!**\n\n{pad_text}", buttons=pad_btns)
        else:
            await msg_or_event.respond(f"📩 **تم طلب الكود للحساب `{phone}` بنجاح!**\n\n{pad_text}", buttons=pad_btns)
    except PhoneNumberBannedError:
        await _safe_disconnect(client)
        user_states.pop(user_id, None)
        await msg_or_event.respond("❌ **هذا الرقم محظور من تليجرام!**", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])
    except PhoneNumberFloodError:
        await _safe_disconnect(client)
        user_states.pop(user_id, None)
        await msg_or_event.respond("⏳ **تم طلب الكود لهذا الرقم مرات كثيرة مؤخراً.** انتظر بضع ساعات ثم حاول مجدداً.", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])
    except FloodWaitError as e:
        await _safe_disconnect(client)
        user_states.pop(user_id, None)
        await msg_or_event.respond(f"⏳ **حظر مؤقت من تليجرام على طلبات الدخول:** انتظر `{e.seconds}` ثانية.", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])
    except Exception as e:
        await _safe_disconnect(client)
        user_states.pop(user_id, None)
        await msg_or_event.respond(
            f"❌ **حدث خطأ أثناء إرسال الكود:**\n`{e}`",
            buttons=[[Button.inline("🔙 رجوع", b"main_menu")]]
        )


async def _complete_account_login(event, user_id, phone, client, state_info=None):
    session_str = client.session.save()
    await _safe_disconnect(client)
    user_states.pop(user_id, None)

    ensure_user(user_id)
    uid = str(user_id)
    existing_acc = db["users"][uid]["accounts"].get(phone, {})
    entry = {"session": session_str}

    custom_id = (state_info or {}).get("api_id") or existing_acc.get("api_id")
    custom_hash = (state_info or {}).get("api_hash") or existing_acc.get("api_hash")
    if custom_id and custom_hash:
        entry["api_id"] = int(custom_id)
        entry["api_hash"] = str(custom_hash).strip()

    db["users"][uid]["accounts"][phone] = entry
    save_data(db)

    await event.respond(
        f"✅ **تم تسجيل الدخول وإضافة الحساب `{phone}` بنجاح!**",
        buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
    )


async def _process_otp_submission(event, user_id, state_info, raw_code):
    cleaned_code = re.sub(r"\D", "", str(raw_code or ""))
    if not cleaned_code:
        await event.respond("❌ يرجى إدخال أرقام الكود أولاً أو كتابته في رسالة.")
        return

    client = state_info.get("client")
    phone = state_info.get("phone")
    phone_code_hash = state_info.get("phone_code_hash")
    delivery_hint = state_info.get("delivery_hint", "")
    acc_api_id = state_info.get("api_id", DEFAULT_API_ID)
    acc_api_hash = state_info.get("api_hash", DEFAULT_API_HASH)

    try:
        if not client or not client.is_connected():
            client = TelegramClient(StringSession(), acc_api_id, acc_api_hash)
            await client.connect()
            state_info["client"] = client

        await client.sign_in(phone=phone, code=cleaned_code, phone_code_hash=phone_code_hash)
        await _complete_account_login(event, user_id, phone, client, state_info=state_info)
    except SessionPasswordNeededError:
        state_info["state"] = "awaiting_2fa"
        state_info["otp_digits"] = []
        user_states[user_id] = state_info
        await event.respond(
            "🔐 الحساب محمي **بالتحقق بخطوتين (2FA)**.\nأرسل كلمة المرور الآن:",
            buttons=[[Button.inline("❌ إلغاء", b"cancel_action")]]
        )
    except (PhoneCodeInvalidError, PhoneCodeExpiredError):
        state_info["otp_digits"] = []
        user_states[user_id] = state_info
        txt, btns = build_login_pad_view(phone, [], delivery_hint, api_id=acc_api_id)
        await event.respond(f"❌ **الكود غير صحيح أو انتهت صلاحيته.**\n\n{txt}", buttons=btns)
    except Exception as e:
        await _safe_disconnect(client)
        user_states.pop(user_id, None)
        await event.respond(
            f"❌ **تعذر إتمام تسجيل الدخول:**\n`{e}`",
            buttons=[[Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]]
        )


# ================= القوائم والأزرار =================
def get_main_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    u_data = db["users"][uid]

    auto_status = "مفعل ✅" if u_data.get("auto_claim", True) else "معطل ❌ (إشعار فقط)"
    patterns_list = u_data.get("patterns") or [DEFAULT_PATTERN]
    patterns_preview = " | ".join(patterns_list[:3]) + (" ..." if len(patterns_list) > 3 else "")
    accounts_dict = u_data.get("accounts", {})
    channels_dict = u_data.get("channels", {})
    acc_count = len(accounts_dict)
    ch_count = len(channels_dict)
    ch_selected = sum(1 for c in channels_dict.values() if c.get("selected", True))
    running_count = len([t for t in active_tasks.get(user_id, {}).values() if not t.done()])

    if user_id == OWNER_ID:
        exp_text = "مفتوح دائماً (الأونر 👑)"
    else:
        rem_hours = max(0, (u_data.get("expires_at", 0) - time.time()) / 3600)
        exp_text = f"{rem_hours:.1f} ساعة"

    text = (
        f"🎯 **لوحة تحكم صائد اليوزرات الذكي**\n\n"
        f"👤 **معرفك:** `{user_id}`\n"
        f"⏳ **صلاحية الاشتراك:** `{exp_text}`\n"
        f"🏆 **اليوزرات المصيدة:** `{u_data.get('sniped_count', 0)}`\n"
        f"📱 **الأرقام:** `{acc_count}` | 📢 **القنوات:** `{ch_count}` (محدد: `{ch_selected}`)\n"
        f"⚡ **العمليات النشطة الآن:** `{running_count}`\n"
        f"🌐 **فلتر Fragment:** {format_fragment_label(u_data)}\n"
        f"🔣 **الأنماط ({len(patterns_list)}) [عشوائي]:** `{patterns_preview}`\n"
        f"⏱️ **الفاصل بين التجارب:** {format_delay_label(u_data)}\n"
        f"💤 **نظام الهدنة:** {format_cooldown_label(u_data)}\n"
        f"⚙️ **التثبيت التلقائي:** {auto_status}\n"
    )

    buttons = [
        [Button.inline("🚀 صيد على الحسابات", b"start_snipe_menu"), Button.inline("📢 صيد على القنوات", b"start_channels_menu")],
        [Button.inline("🛑 إيقاف كل الصيد", b"stop_snipe"), Button.inline("📡 Live Check", b"live_check")],
        [Button.inline("🌐 فلتر Fragment", b"fragment_menu"), Button.inline("🔣 الأنماط (متعدد)", b"set_pattern")],
        [Button.inline("⏱️ الفاصل الزمني", b"delay_menu"), Button.inline("💤 الهدنة (الاستراحة)", b"cooldown_menu")],
        [Button.inline("⚙️ التثبيت التلقائي", b"toggle_claim"), Button.inline("📲 تسجيل رقم", b"add_account")],
        [Button.inline("🔑 API الحساب", b"account_api_menu"), Button.inline("📱 إدارة أرقامي", b"manage_accounts")],
        [Button.inline("📢 إدارة القنوات", b"channels_menu")]
    ]

    if user_id == OWNER_ID:
        buttons.append([Button.inline("👑 لوحة تحكم الأونر (المفاتيح والمستخدمين)", b"owner_panel")])

    return text, buttons


def get_fragment_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    u_data = db["users"][uid]
    enabled = u_data.get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED)
    frag_hash = u_data.get("fragment_hash", DEFAULT_FRAGMENT_HASH)

    toggle_text = "🔴 إيقاف فلتر Fragment" if enabled else "🟢 تفعيل فلتر Fragment"
    text = (
        "🌐 **إعدادات فلتر Fragment (المرحلة الأولى السريعة)**\n\n"
        f"▪️ **الحالة:** {format_fragment_label(u_data)}\n"
        f"▪️ **Hash الحالي:** `{frag_hash}`\n\n"
        "• يفحص اليوزر أولاً على Fragment لتصفية المعروض في المزادات/المأخوذ قبل إرساله لفحص `Telethon` والتثبيت.\n"
        "• لو الموقع غيّر الـ `hash`، اضغط **✏️ تحديث Fragment Hash**."
    )
    buttons = [
        [Button.inline(toggle_text, b"toggle_fragment")],
        [Button.inline("✏️ تحديث Fragment Hash", b"set_fragment_hash")],
        [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
    ]
    return text, buttons


def get_channels_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    channels = db["users"][uid].get("channels", {})

    lines = [
        "📢 **إدارة وتحديد قنوات الصيد**\n",
        "• أضف قنواتك العامة (التي أنشأتها بحسابك)، ثم اختر القنوات اللي عاوز تفعل الصيد عليها (`✅` / `⬜`) واضغط **✅ تم (بدء الصيد على المحدد)**.\n",
        "• البوت يجرب عشوائياً على كل القنوات المحددة في نفس الوقت بدون تكرار نفس اليوزر بين القنوات.\n"
    ]

    buttons = [
        [Button.inline("➕ إضافة قناة جديدة", b"add_channel")]
    ]

    if channels:
        lines.append("**قنواتك المضافة (اضغط للتحديد أو الإلغاء):**")
        for ch_id, info in channels.items():
            is_sel = info.get("selected", True)
            mark = "✅" if is_sel else "⬜"
            title = info.get("title") or info.get("ref")
            lines.append(f"{mark} `{title}` (`{info.get('ref')}`)")
            buttons.append([
                Button.inline(f"{mark} {title[:22]}", f"tog_ch:{ch_id}".encode()),
                Button.inline("🗑️ حذف", f"del_ch:{ch_id}".encode())
            ])
        buttons.append([Button.inline("✅ تم (بدء الصيد على القنوات المحددة)", b"start_channels_menu")])
    else:
        lines.append("⚠️ *لا توجد قنوات مضافة بعد. اضغط على (➕ إضافة قناة جديدة).*")

    buttons.append([Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")])
    return "\n".join(lines), buttons


def get_account_api_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    accounts = db["users"][uid].get("accounts", {})

    lines = [
        "🔑 **ضبط `api_id` و `api_hash` خاص بكل حساب**\n",
        "اختر حساباً لتعيين أو تحديث `api_id` و `api_hash` الخاص به، أو اضغط **إضافة رقم بـ API خاص** لتسجيل حساب جديد مباشرة ببياناته:\n"
    ]
    buttons = [[Button.inline("➕ تسجيل رقم جديد بـ API خاص", b"add_account_custom_api")]]

    for ph, info in accounts.items():
        badge = "🔑 API خاص" if has_custom_api(info) else "⚙️ افتراضي"
        lines.append(f"• `{ph}` — `{badge}`")
        buttons.append([Button.inline(f"🔑 ضبط API: {ph} ({badge})", f"set_acc_api:{ph}".encode())])

    buttons.append([Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")])
    return "\n".join(lines), buttons


def get_cooldown_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    u_data = db["users"][uid]

    enabled = u_data.get("cooldown_enabled", False)
    atts = u_data.get("cooldown_attempts", 20)
    mins = u_data.get("cooldown_minutes", 5.0)

    toggle_btn_text = "🔴 إيقاف الهدنة" if enabled else "🟢 تفعيل الهدنة"

    text = (
        "💤 **إعدادات الهدنة (الاستراحة الدورية للحساب)**\n\n"
        f"▪️ **الحالة:** {format_cooldown_label(u_data)}\n"
        f"▪️ **عدد المحاولات قبل الراحة:** `{atts}` محاولة\n"
        f"▪️ **مدة الراحة:** `{mins:g}` دقيقة\n\n"
        "💡 *فائدة الهدنة:* تريح الحساب والقنوات تلقائياً بعد كل عدد محدد من المحاولات لتجنب الحظر المؤقت `FloodWait`."
    )

    buttons = [
        [Button.inline(toggle_btn_text, b"toggle_cooldown")],
        [Button.inline(f"🔢 تغيير عدد المحاولات ({atts})", b"set_cd_attempts")],
        [Button.inline(f"⏳ تغيير وقت الراحة بالدقائق ({mins:g} د)", b"set_cd_minutes")],
        [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
    ]
    return text, buttons


def get_delay_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    u_data = db["users"][uid]

    text = (
        "⏱️ **إعداد الفاصل الزمني بين كل تجربة وأخرى**\n\n"
        f"▪️ **الوضع الحالي:** {format_delay_label(u_data)}\n\n"
        "• **عشوائي افتراضي:** ينتظر بين `2.5` و `4` ثواني عشوائياً بعد كل تجربة.\n"
        "• **ثابت بالثواني:** أرسل رقماً بالثواني (مثلاً `2` أو `5` أو `10`) أو اختر زر سريع بالأسفل."
    )

    buttons = [
        [Button.inline("🎲 تخليه زي ما هو (عشوائي افتراضي)", b"set_delay_random")],
        [
            Button.inline("2 ث", b"set_delay_fixed:2"),
            Button.inline("3 ث", b"set_delay_fixed:3"),
            Button.inline("5 ث", b"set_delay_fixed:5"),
            Button.inline("10 ث", b"set_delay_fixed:10")
        ],
        [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
    ]
    return text, buttons


def get_patterns_menu(user_id, session_added=None):
    uid = str(user_id)
    ensure_user(user_id)
    patterns_list = db["users"][uid].get("patterns") or [DEFAULT_PATTERN]

    lines = ["🔣 **إضافة أنماط الصيد (وضع الإضافة المتتالية)**\n"]
    if session_added:
        lines.append(f"✅ **تمت إضافة:** `{session_added}`\n")

    lines.append("🎲 البوت يختار **عشوائياً** من كل الأنماط الموجودة في قائمتك أثناء الصيد:\n")
    for i, pat in enumerate(patterns_list, start=1):
        lines.append(f"{i}. `{pat}`")

    lines.append(
        "\n✍️ **أرسل النمط الأول الآن**، وبعدها ابعت التاني والتالت وأكتر براحتك، ولما تخلص اكتب **`تم`**."
    )

    buttons = [
        [Button.inline("✅ تم (حفظ وإنهاء)", b"finish_patterns")]
    ]
    for i, pat in enumerate(patterns_list):
        short_label = pat if len(pat) <= 22 else pat[:20] + ".."
        buttons.append([Button.inline(f"🗑️ حذف: {short_label}", f"del_pat:{i}".encode())])

    buttons.append([Button.inline("♻️ إعادة ضبط لنمط افتراضي واحد", b"reset_patterns")])
    buttons.append([Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")])
    return "\n".join(lines), buttons


def get_live_check_view(user_id):
    logs = live_logs.get(user_id, {})
    if not logs:
        text = (
            "📡 **شاشة الفحص المباشر (Live Check)**\n\n"
            "⚠️ لا توجد أي عمليات صيد نشطة أو سابقة حتى الآن.\n"
            "اضغط على **صيد على الحسابات** أو **صيد على القنوات** من القائمة الرئيسية."
        )
    else:
        lines = ["📡 **شاشة الفحص المباشر (Live Check)**\n"]
        for target_label, info in logs.items():
            lines.append(f"**{target_label}**")
            lines.append(f"▪️ **الحالة:** {info['status']}")
            lines.append(f"▪️ **النمط العشوائي المختار:** `{info.get('active_pattern', '-')}`")
            lines.append(f"▪️ **يجرب الآن:** `{info['current']}` (محاولة رقم `{info['attempts']}`)")
            lines.append("▪️ **آخر المحاولات:**")
            if info["history"]:
                for h in info["history"]:
                    lines.append(f"   • `{h}`")
            else:
                lines.append("   • لا توجد محاولات مسجلة بعد...")
            lines.append("───────────────────")
        text = "\n".join(lines)

    buttons = [
        [Button.inline("🔄 تحديث الآن (Live Refresh)", b"live_check")],
        [Button.inline("🛑 إيقاف كل الصيد فوراً", b"stop_snipe")],
        [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
    ]
    return text, buttons


# ================= معالجة الأوامر والرسائل =================
@bot.on(events.NewMessage(pattern="/start"))
async def start_handler(event):
    user_id = event.sender_id
    prev_state = user_states.pop(user_id, None)
    if prev_state and "client" in prev_state:
        await _safe_disconnect(prev_state["client"])

    if not is_authorized(user_id):
        user_states[user_id] = {"state": "awaiting_key"}
        await event.respond(
            "🔒 **مرحباً بك في بوت صيد اليوزرات المتطور!**\n\n"
            "⚠️ البوت محمي بنظام التراخيص. يرجى إرسال **مفتاح التفعيل (Key)** الخاص بك لتفعيل البوت:",
        )
        return

    text, buttons = get_main_menu(user_id)
    await event.respond(text, buttons=buttons)


@bot.on(events.NewMessage)
async def message_handler(event):
    if event.text and event.text.startswith("/start"):
        return

    user_id = event.sender_id
    state_info = user_states.get(user_id)

    if not is_authorized(user_id):
        key_input = (event.text or "").strip()
        if key_input in db["keys"] and db["keys"][key_input]["used_by"] is None:
            hours = db["keys"][key_input]["hours"]
            ensure_user(user_id)
            db["users"][str(user_id)]["expires_at"] = time.time() + (hours * 3600)
            db["keys"][key_input]["used_by"] = user_id
            save_data(db)
            user_states.pop(user_id, None)

            await event.respond(f"✅ **تم تفعيل اشتراكك بنجاح لمدة `{hours}` ساعة!**")
            text, buttons = get_main_menu(user_id)
            await event.respond(text, buttons=buttons)
            await _safe_send(OWNER_ID, f"🔑 قام المستخدم `{user_id}` بتفعيل المفتاح `{key_input}` لمدة `{hours}` ساعة.")
        else:
            await event.respond("❌ **مفتاح غير صالح أو مستخدم من قبل!**\nأرسل مفتاح تفعيل صحيح للتشغيل:")
        return

    if not state_info:
        return

    state = state_info.get("state")

    if state == "awaiting_fragment_hash":
        new_hash = re.sub(r"[^a-zA-Z0-9]", "", (event.text or "").strip())
        if len(new_hash) < 6:
            await event.respond("❌ الـ `hash` غير صحيح، أرسله كما يظهر في رابط Fragment API:")
            return
        ensure_user(user_id)
        db["users"][str(user_id)]["fragment_hash"] = new_hash
        save_data(db)
        user_states.pop(user_id, None)
        text, buttons = get_fragment_menu(user_id)
        await event.respond(f"✅ **تم تحديث Fragment Hash إلى:** `{new_hash}`\n\n{text}", buttons=buttons)

    elif state == "awaiting_channel_input":
        raw_lines = [ln.strip() for ln in re.split(r"[\n,،]+", event.text or "") if ln.strip()]
        if not raw_lines:
            await event.respond("❌ أرسل يوزر القناة (مثل `@mychannel`) أو رابطها أو الـ ID الخاص بها:")
            return

        ensure_user(user_id)
        uid = str(user_id)
        added_names = []

        for item in raw_lines:
            parsed_ref = parse_channel_identifier(item)
            if not parsed_ref:
                continue
            ch_id = "ch_" + "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
            db["users"][uid]["channels"][ch_id] = {
                "ref": str(parsed_ref),
                "title": str(parsed_ref),
                "selected": True
            }
            added_names.append(str(parsed_ref))

        if not added_names:
            await event.respond("❌ لم أتمكن من قراءة رابط أو يوزر قناة صحيح. أرسل مثل `@channel_name` أو `https://t.me/channel_name`:")
            return

        save_data(db)
        user_states.pop(user_id, None)
        text, buttons = get_channels_menu(user_id)
        await event.respond(
            f"✅ **تمت إضافة القناة بنجاح:** `{' ، '.join(added_names)}`\n\n{text}",
            buttons=buttons
        )

    elif state == "awaiting_acc_api_id":
        raw_id = re.sub(r"\D", "", (event.text or "").strip())
        if not raw_id:
            await event.respond("❌ أرسل رقم `api_id` صحيح (أرقام فقط):")
            return
        state_info["temp_api_id"] = int(raw_id)
        state_info["state"] = "awaiting_acc_api_hash"
        user_states[user_id] = state_info
        await event.respond(
            f"✅ تم حفظ `api_id`: `{raw_id}`\n\n"
            "الآن أرسل **`api_hash`** الخاص بهذا الحساب:",
            buttons=[[Button.inline("❌ إلغاء", b"cancel_action")]]
        )

    elif state == "awaiting_acc_api_hash":
        raw_hash = (event.text or "").strip()
        if len(raw_hash) < 10:
            await event.respond("❌ `api_hash` يبدو غير صحيح، أرسله كاملاً كما يظهر في my.telegram.org:")
            return

        acc_api_id = state_info.get("temp_api_id")
        acc_api_hash = raw_hash
        target_phone = state_info.get("target_phone")
        login_after_api = bool(state_info.get("login_after_api", False))

        ensure_user(user_id)
        uid = str(user_id)

        if target_phone:
            acc_entry = db["users"][uid]["accounts"].get(target_phone, {"session": ""})
            if not isinstance(acc_entry, dict):
                acc_entry = {"session": str(acc_entry)}
            acc_entry["api_id"] = acc_api_id
            acc_entry["api_hash"] = acc_api_hash
            db["users"][uid]["accounts"][target_phone] = acc_entry
            save_data(db)
            user_states.pop(user_id, None)

            await event.respond(
                f"✅ **تم حفظ `api_id` و `api_hash` الخاصين بالحساب `{target_phone}` بنجاح!**",
                buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
            )
        elif login_after_api:
            user_states[user_id] = {
                "state": "awaiting_phone",
                "api_id": acc_api_id,
                "api_hash": acc_api_hash
            }
            await event.respond(
                f"✅ **تم تجهيز API الخاص (`{acc_api_id}`).**\n\n"
                "أرسل الآن **رقم الهاتف** مع رمز الدولة (مثال: `+201012345678`):",
                buttons=[[Button.inline("❌ إلغاء", b"cancel_action")]]
            )

    elif state == "awaiting_cd_attempts":
        try:
            atts = int((event.text or "").strip())
            if atts < 1 or atts > 10000:
                await event.respond("❌ أدخل رقماً صحيحاً بين `1` و `10000`:")
                return
            ensure_user(user_id)
            uid = str(user_id)
            db["users"][uid]["cooldown_attempts"] = atts
            db["users"][uid]["cooldown_enabled"] = True
            save_data(db)
            user_states.pop(user_id, None)

            text, buttons = get_cooldown_menu(user_id)
            await event.respond(f"✅ **تم ضبط عدد المحاولات على `{atts}` وتفعيل الهدنة!**\n\n{text}", buttons=buttons)
        except ValueError:
            await event.respond("❌ يرجى إرسال رقم صحيح لعدد المحاولات (مثال: `20` أو `50`):")

    elif state == "awaiting_cd_minutes":
        try:
            mins = float((event.text or "").strip().replace("،", "."))
            if mins <= 0 or mins > 1440:
                await event.respond("❌ أدخل رقماً بين `0.5` و `1440` دقيقة:")
                return
            ensure_user(user_id)
            uid = str(user_id)
            db["users"][uid]["cooldown_minutes"] = mins
            db["users"][uid]["cooldown_enabled"] = True
            save_data(db)
            user_states.pop(user_id, None)

            text, buttons = get_cooldown_menu(user_id)
            await event.respond(f"✅ **تم ضبط وقت الراحة على `{mins:g}` دقيقة وتفعيل الهدنة!**\n\n{text}", buttons=buttons)
        except ValueError:
            await event.respond("❌ يرجى إرسال رقم صحيح أو عشري لعدد الدقائق (مثال: `5` أو `10`):")

    elif state == "awaiting_delay_seconds":
        raw_sec = (event.text or "").strip().replace("،", ".")
        try:
            sec = float(raw_sec)
            if sec < 0.2 or sec > 3600:
                await event.respond("❌ أدخل رقماً بين `0.2` و `3600` ثانية:")
                return
            ensure_user(user_id)
            uid = str(user_id)
            db["users"][uid]["delay_mode"] = "fixed"
            db["users"][uid]["fixed_delay"] = sec
            save_data(db)
            user_states.pop(user_id, None)

            await event.respond(
                f"✅ **تم ضبط الفاصل الزمني إلى `{sec:g}` ثانية بين كل تجربة وأخرى!**",
                buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
            )
        except ValueError:
            await event.respond("❌ يرجى إرسال رقم صحيح أو عشري لعدد الثواني (مثال: `3` أو `1.5`):")

    elif state == "collecting_patterns":
        raw_input = (event.text or "").strip()
        done_keywords = {"تم", "خلاص", "انتهيت", "done", "finish"}

        if raw_input.lower() in done_keywords:
            ensure_user(user_id)
            uid = str(user_id)
            patterns_list = db["users"][uid].get("patterns") or [DEFAULT_PATTERN]
            db["users"][uid]["patterns"] = patterns_list
            db["users"][uid]["pattern"] = patterns_list[0]
            save_data(db)
            user_states.pop(user_id, None)

            samples = [
                f"`{pat}` ⬅️ @{generate_from_pattern(pat)}"
                for pat in patterns_list[:5]
            ]
            await event.respond(
                f"✅ **تم حفظ قائمة الأنماط ({len(patterns_list)} نمط) وسيجرب البوت عليها عشوائياً!**\n\n"
                f"🎲 **أمثلة عشوائية من أنماطك:**\n" + "\n".join(samples),
                buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
            )
            return

        new_items = parse_patterns_input(raw_input)
        if not new_items:
            await event.respond(
                "❌ لم أتعرف على نمط صحيح. ابعت النمط الآن أو ابعت **`تم`** للإنهاء:",
                buttons=[[Button.inline("✅ تم (حفظ وإنهاء)", b"finish_patterns")]]
            )
            return

        ensure_user(user_id)
        uid = str(user_id)
        updated_list = list(db["users"][uid].get("patterns") or [])
        added_now = []
        for item in new_items:
            if item not in updated_list:
                updated_list.append(item)
                added_now.append(item)

        db["users"][uid]["patterns"] = updated_list
        db["users"][uid]["pattern"] = updated_list[0]
        save_data(db)

        added_label = " ، ".join(added_now) if added_now else " ، ".join(new_items)
        text, buttons = get_patterns_menu(user_id, session_added=added_label)
        await event.respond(
            f"{text}\n\n➕ **ابعت النمط التالي الآن، أو اكتب `تم` للانتهاء.**",
            buttons=buttons
        )

    elif state == "awaiting_phone":
        raw_phone = (event.text or "").strip()
        phone = re.sub(r"[^\d+]", "", raw_phone)
        if not phone.startswith("+") and phone.isdigit():
            phone = "+" + phone

        if len(re.sub(r"\D", "", phone)) < 7:
            await event.respond("❌ رقم الهاتف غير صحيح. أرسله مع رمز الدولة مثل: `+201012345678`")
            return

        msg = await event.respond("⏳ جاري الاتصال بتليجرام وطلب كود التحقق...")
        state_info["phone"] = phone
        await _send_login_code_for_state(msg, user_id, state_info)

    elif state == "awaiting_code":
        raw_text = (event.text or "").strip()
        if raw_text.lower() in {"تم", "تأكيد", "ok", "confirm"}:
            digits = state_info.get("otp_digits") or []
            await _process_otp_submission(event, user_id, state_info, "".join(digits))
            return

        extracted = re.findall(r"\d", raw_text)
        if extracted:
            state_info["otp_digits"] = extracted
            user_states[user_id] = state_info
            await _process_otp_submission(event, user_id, state_info, "".join(extracted))
        else:
            await event.respond("⚠️ أرسل أرقام الكود أو استخدم الأزرار بالأسفل ثم اضغط **✅ تأكيد الكود**.")

    elif state == "awaiting_2fa":
        password = (event.text or "").strip()
        if not password:
            await event.respond("❌ أرسل كلمة المرور الخاصة بالتحقق بخطوتين:")
            return

        client = state_info.get("client")
        phone = state_info.get("phone")
        acc_api_id = state_info.get("api_id", DEFAULT_API_ID)
        acc_api_hash = state_info.get("api_hash", DEFAULT_API_HASH)
        try:
            if not client or not client.is_connected():
                client = TelegramClient(StringSession(), acc_api_id, acc_api_hash)
                await client.connect()
            await client.sign_in(password=password)
            await _complete_account_login(event, user_id, phone, client, state_info=state_info)
        except PasswordHashInvalidError:
            await event.respond("❌ كلمة المرور غير صحيحة، أعد المحاولة:")
        except Exception as e:
            await _safe_disconnect(client)
            user_states.pop(user_id, None)
            await event.respond(f"❌ حدث خطأ:\n`{e}`", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])

    elif state == "owner_create_key" and user_id == OWNER_ID:
        try:
            hours = float((event.text or "").strip().replace("،", "."))
            if hours <= 0:
                await event.respond("❌ يرجى إدخال عدد ساعات أكبر من الصفر:")
                return
            key_code = "KEY-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
            db["keys"][key_code] = {
                "hours": hours,
                "used_by": None,
                "created_at": time.time()
            }
            save_data(db)
            user_states.pop(user_id, None)
            await event.respond(
                f"✅ **تم إنشاء مفتاح التفعيل بنجاح!**\n\n"
                f"🔑 **المفتاح:** `{key_code}`\n"
                f"⏳ **المدة:** `{hours}` ساعة\n\n"
                f"انسخ المفتاح وأرسله للمستخدم، وبمجرد إرساله للبوت سيتفعل معه فوراً.",
                buttons=[[Button.inline("🔙 لوحة الأونر", b"owner_panel")]]
            )
        except ValueError:
            await event.respond("❌ يرجى إدخال رقم صحيح أو عشري لعدد الساعات (مثال: `24` أو `0.5`):")

    elif state == "owner_revoke_user" and user_id == OWNER_ID:
        target_uid = (event.text or "").strip()
        if target_uid in db["users"] and target_uid != str(OWNER_ID):
            db["users"][target_uid]["expires_at"] = 0
            save_data(db)
            stop_user_tasks(int(target_uid))
            user_states.pop(user_id, None)
            await event.respond(
                f"✅ **تم سحب الاشتراك وإيقاف جميع عمليات الصيد للمستخدم `{target_uid}` بنجاح!**",
                buttons=[[Button.inline("🔙 لوحة الأونر", b"owner_panel")]]
            )
        else:
            await event.respond("❌ هذا الـ ID غير مسجل في البوت أو لا يمكن حظره.")


# ================= معالجة الأزرار (Callback Queries) =================
@bot.on(events.CallbackQuery)
async def callback_handler(event):
    user_id = event.sender_id
    data = event.data.decode("utf-8")

    if data == "noop":
        await event.answer()
        return

    if not is_authorized(user_id):
        await event.answer("❌ انتهى اشتراكك! أرسل مفتاح تفعيل جديد.", alert=True)
        return

    ensure_user(user_id)
    uid = str(user_id)

    try:
        if data == "main_menu":
            st = user_states.pop(user_id, None)
            if st and "client" in st:
                await _safe_disconnect(st["client"])
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "cancel_action":
            st = user_states.pop(user_id, None)
            if st and "client" in st:
                await _safe_disconnect(st["client"])
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        # ---- فلتر Fragment ----
        elif data == "fragment_menu":
            user_states.pop(user_id, None)
            text, buttons = get_fragment_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "toggle_fragment":
            curr = db["users"][uid].get("fragment_enabled", DEFAULT_FRAGMENT_ENABLED)
            db["users"][uid]["fragment_enabled"] = not curr
            save_data(db)
            text, buttons = get_fragment_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "set_fragment_hash":
            user_states[user_id] = {"state": "awaiting_fragment_hash"}
            await event.edit(
                "✏️ **تحديث Fragment Hash**\n\n"
                "أرسل الآن قيمة `hash` الجديدة لـ `fragment.com/api`:",
                buttons=[[Button.inline("❌ إلغاء", b"fragment_menu")]]
            )

        # ---- إدارة القنوات ----
        elif data == "channels_menu":
            user_states.pop(user_id, None)
            text, buttons = get_channels_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "add_channel":
            user_states[user_id] = {"state": "awaiting_channel_input"}
            await event.edit(
                "➕ **إضافة قناة جديدة للصيد**\n\n"
                "أرسل الآن **يوزر القناة** (مثل `@my_channel`) أو **رابطها** (`https://t.me/my_channel`) أو الـ **ID** الخاص بها:\n"
                "*(ملاحظة: يجب أن يكون الحساب المضاف في البوت هو منشئ القناة، وأن تكون القناة عامة)*",
                buttons=[[Button.inline("❌ إلغاء", b"channels_menu")]]
            )

        elif data.startswith("tog_ch:"):
            ch_id = data.split(":", 1)[1]
            channels = db["users"][uid].get("channels", {})
            if ch_id in channels:
                channels[ch_id]["selected"] = not channels[ch_id].get("selected", True)
                save_data(db)
            text, buttons = get_channels_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data.startswith("del_ch:"):
            ch_id = data.split(":", 1)[1]
            channels = db["users"][uid].get("channels", {})
            removed = channels.pop(ch_id, None)
            if removed:
                stop_user_tasks(user_id, specific_key=f"📢 {removed.get('title')}")
                save_data(db)
                await event.answer("🗑️ تم حذف القناة.", alert=True)
            text, buttons = get_channels_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "start_channels_menu":
            accounts = db["users"][uid].get("accounts", {})
            channels = db["users"][uid].get("channels", {})
            if not accounts:
                await event.answer("⚠️ أضف حساباً واحداً على الأقل أولاً لتنفيذ الفحص عبره!", alert=True)
                return
            if not channels:
                await event.answer("⚠️ أضف قناة واحدة على الأقل أولاً من (📢 إدارة القنوات)!", alert=True)
                return

            selected_chs = {cid: cinfo for cid, cinfo in channels.items() if cinfo.get("selected", True)}
            if not selected_chs:
                await event.answer("⚠️ حدد قناة واحدة على الأقل (✅) قبل الضغط على تم!", alert=True)
                return

            buttons = []
            for ch_id, cinfo in channels.items():
                mark = "✅" if cinfo.get("selected", True) else "⬜"
                buttons.append([Button.inline(f"{mark} {cinfo.get('title')}", f"tog_ch_run:{ch_id}".encode())])

            for ph in accounts.keys():
                buttons.append([Button.inline(f"✅ تم — ابدأ الصيد بالحساب: {ph}", f"run_ch_snipe:{ph}".encode())])

            buttons.append([Button.inline("➕ إضافة قناة أخرى", b"add_channel")])
            buttons.append([Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")])

            await event.edit(
                f"📢 **تأكيد القنوات المختارة للصيد ({len(selected_chs)} من {len(channels)}):**\n\n"
                "اضغط على أي قناة لتفعيلها `✅` أو إلغاء تحديدها `⬜`، ثم اضغط **✅ تم** مع الحساب الذي سيفحص القنوات في نفس الوقت:",
                buttons=buttons
            )

        elif data.startswith("tog_ch_run:"):
            ch_id = data.split(":", 1)[1]
            channels = db["users"][uid].get("channels", {})
            if ch_id in channels:
                channels[ch_id]["selected"] = not channels[ch_id].get("selected", True)
                save_data(db)

            accounts = db["users"][uid].get("accounts", {})
            selected_chs = {cid: cinfo for cid, cinfo in channels.items() if cinfo.get("selected", True)}

            buttons = []
            for cid, cinfo in channels.items():
                mark = "✅" if cinfo.get("selected", True) else "⬜"
                buttons.append([Button.inline(f"{mark} {cinfo.get('title')}", f"tog_ch_run:{cid}".encode())])

            for ph in accounts.keys():
                buttons.append([Button.inline(f"✅ تم — ابدأ الصيد بالحساب: {ph}", f"run_ch_snipe:{ph}".encode())])

            buttons.append([Button.inline("➕ إضافة قناة أخرى", b"add_channel")])
            buttons.append([Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")])

            await event.edit(
                f"📢 **تأكيد القنوات المختارة للصيد ({len(selected_chs)} من {len(channels)}):**\n\n"
                "اضغط على أي قناة لتفعيلها `✅` أو إلغاء تحديدها `⬜`، ثم اضغط **✅ تم** مع الحساب الذي سيفحص القنوات في نفس الوقت:",
                buttons=buttons
            )

        elif data.startswith("run_ch_snipe:"):
            phone = data.split(":", 1)[1]
            accounts = db["users"][uid].get("accounts", {})
            channels = db["users"][uid].get("channels", {})
            if phone not in accounts:
                await event.answer("⚠️ الحساب غير موجود!", alert=True)
                return

            selected_chs = {cid: cinfo for cid, cinfo in channels.items() if cinfo.get("selected", True)}
            if not selected_chs:
                await event.answer("⚠️ حدد قناة واحدة على الأقل (✅) أولاً!", alert=True)
                return

            if user_id not in active_tasks:
                active_tasks[user_id] = {}

            acc_info = accounts[phone]
            started = 0
            for ch_id, ch_info in selected_chs.items():
                task_key = f"📢 {ch_info.get('title') or ch_info.get('ref') or ch_id}"
                stop_user_tasks(user_id, specific_key=task_key)
                active_tasks[user_id][task_key] = asyncio.create_task(
                    channel_sniper_worker(user_id, phone, acc_info, ch_id, ch_info)
                )
                started += 1

            await event.answer(f"🚀 بدأ الصيد العشوائي على {started} قناة في نفس الوقت!", alert=True)
            text, buttons = get_live_check_view(user_id)
            await event.edit(text, buttons=buttons)

        # ---- API الحساب ----
        elif data == "account_api_menu":
            user_states.pop(user_id, None)
            text, buttons = get_account_api_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "add_account_custom_api":
            prev_st = user_states.get(user_id)
            if prev_st and "client" in prev_st:
                await _safe_disconnect(prev_st["client"])
            user_states[user_id] = {
                "state": "awaiting_acc_api_id",
                "login_after_api": True
            }
            await event.edit(
                "🔑 **تسجيل حساب جديد بـ API خاص**\n\n"
                "أرسل أولاً **`api_id`** (أرقام فقط) الخاص بهذا الحساب:",
                buttons=[[Button.inline("❌ إلغاء", b"account_api_menu")]]
            )

        elif data.startswith("set_acc_api:"):
            target_ph = data.split(":", 1)[1]
            user_states[user_id] = {
                "state": "awaiting_acc_api_id",
                "target_phone": target_ph
            }
            await event.edit(
                f"🔑 **ضبط API الخاص بالحساب:** `{target_ph}`\n\n"
                "أرسل أولاً **`api_id`** (أرقام فقط) لهذا الحساب:",
                buttons=[[Button.inline("❌ إلغاء", b"account_api_menu")]]
            )

        # ---- لوحة الكود ----
        elif data.startswith("otp_d:"):
            st = user_states.get(user_id)
            if not st or st.get("state") != "awaiting_code":
                await event.answer("انتهت جلسة الكود، ابدأ من جديد.", alert=True)
                return
            digit = data.split(":", 1)[1]
            digits = list(st.get("otp_digits") or [])
            if len(digits) < 10:
                digits.append(digit)
            st["otp_digits"] = digits
            user_states[user_id] = st
            pad_text, pad_btns = build_login_pad_view(st["phone"], digits, st.get("delivery_hint", ""), api_id=st.get("api_id"))
            await event.edit(pad_text, buttons=pad_btns)

        elif data == "otp_back":
            st = user_states.get(user_id)
            if not st or st.get("state") != "awaiting_code":
                await event.answer("انتهت جلسة الكود، ابدأ من جديد.", alert=True)
                return
            digits = list(st.get("otp_digits") or [])
            if digits:
                digits.pop()
            st["otp_digits"] = digits
            user_states[user_id] = st
            pad_text, pad_btns = build_login_pad_view(st["phone"], digits, st.get("delivery_hint", ""), api_id=st.get("api_id"))
            await event.edit(pad_text, buttons=pad_btns)

        elif data == "otp_clear":
            st = user_states.get(user_id)
            if not st or st.get("state") != "awaiting_code":
                await event.answer("انتهت جلسة الكود، ابدأ من جديد.", alert=True)
                return
            st["otp_digits"] = []
            user_states[user_id] = st
            pad_text, pad_btns = build_login_pad_view(st["phone"], [], st.get("delivery_hint", ""), api_id=st.get("api_id"))
            await event.edit(pad_text, buttons=pad_btns)

        elif data == "otp_resend":
            st = user_states.get(user_id)
            if not st or st.get("state") != "awaiting_code":
                await event.answer("انتهت جلسة الكود، ابدأ من جديد.", alert=True)
                return
            client = st.get("client")
            phone = st.get("phone")
            phone_code_hash = st.get("phone_code_hash")
            acc_api_id = st.get("api_id", DEFAULT_API_ID)
            acc_api_hash = st.get("api_hash", DEFAULT_API_HASH)
            try:
                if not client or not client.is_connected():
                    client = TelegramClient(StringSession(), acc_api_id, acc_api_hash)
                    await client.connect()
                    st["client"] = client
                resent = await client(ResendCodeRequest(phone_number=phone, phone_code_hash=phone_code_hash))
                st["phone_code_hash"] = resent.phone_code_hash
                st["delivery_hint"] = _describe_code_delivery(resent)
                user_states[user_id] = st
                await event.answer("🔄 تم طلب إعادة إرسال الكود!", alert=True)
                pad_text, pad_btns = build_login_pad_view(phone, st.get("otp_digits", []), st["delivery_hint"], api_id=acc_api_id)
                await event.edit(pad_text, buttons=pad_btns)
            except Exception as e:
                await event.answer(f"تعذر إعادة الإرسال: {e}", alert=True)

        elif data == "otp_submit":
            st = user_states.get(user_id)
            if not st or st.get("state") != "awaiting_code":
                await event.answer("انتهت جلسة الكود، ابدأ من جديد.", alert=True)
                return
            digits = list(st.get("otp_digits") or [])
            if not digits:
                await event.answer("أدخل أرقام الكود أولاً أو أرسلها في رسالة.", alert=True)
                return
            await event.answer("⏳ جاري التحقق من الكود...")
            await _process_otp_submission(event, user_id, st, "".join(digits))

        elif data == "toggle_claim":
            curr = db["users"][uid].get("auto_claim", True)
            db["users"][uid]["auto_claim"] = not curr
            save_data(db)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "cooldown_menu":
            user_states.pop(user_id, None)
            text, buttons = get_cooldown_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "toggle_cooldown":
            curr = db["users"][uid].get("cooldown_enabled", False)
            db["users"][uid]["cooldown_enabled"] = not curr
            save_data(db)
            text, buttons = get_cooldown_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "set_cd_attempts":
            user_states[user_id] = {"state": "awaiting_cd_attempts"}
            await event.edit(
                "🔢 **تحديد عدد المحاولات قبل الهدنة**\n\n"
                "أرسل الآن عدد المحاولات (مثال: `20` أو `50` محاولة):",
                buttons=[[Button.inline("❌ إلغاء", b"cooldown_menu")]]
            )

        elif data == "set_cd_minutes":
            user_states[user_id] = {"state": "awaiting_cd_minutes"}
            await event.edit(
                "⏳ **تحديد مدة الراحة بالدقائق**\n\n"
                "أرسل الآن عدد الدقائق التي يرتاح فيها الحساب (مثال: `5` أو `10` دقائق):",
                buttons=[[Button.inline("❌ إلغاء", b"cooldown_menu")]]
            )

        elif data == "delay_menu":
            user_states[user_id] = {"state": "awaiting_delay_seconds"}
            text, buttons = get_delay_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "set_delay_random":
            db["users"][uid]["delay_mode"] = "random"
            save_data(db)
            user_states.pop(user_id, None)
            await event.answer("تم الإبقاء على الوضع العشوائي الافتراضي.", alert=True)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data.startswith("set_delay_fixed:"):
            try:
                sec = float(data.split(":", 1)[1])
            except ValueError:
                await event.answer("قيمة غير صالحة", alert=True)
                return
            db["users"][uid]["delay_mode"] = "fixed"
            db["users"][uid]["fixed_delay"] = sec
            save_data(db)
            user_states.pop(user_id, None)
            await event.answer(f"تم ضبط الفاصل على {sec:g} ثانية.", alert=True)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "set_pattern":
            user_states[user_id] = {"state": "collecting_patterns"}
            text, buttons = get_patterns_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "finish_patterns":
            user_states.pop(user_id, None)
            save_data(db)
            await event.answer("✅ تم حفظ الأنماط!", alert=True)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data.startswith("del_pat:"):
            try:
                idx = int(data.split(":", 1)[1])
            except ValueError:
                await event.answer("رقم غير صالح", alert=True)
                return

            patterns_list = list(db["users"][uid].get("patterns") or [])
            if len(patterns_list) <= 1:
                await event.answer("⚠️ يجب أن يبقى نمط واحد على الأقل في القائمة.", alert=True)
                return

            if 0 <= idx < len(patterns_list):
                removed = patterns_list.pop(idx)
                db["users"][uid]["patterns"] = patterns_list
                db["users"][uid]["pattern"] = patterns_list[0]
                save_data(db)
                await event.answer(f"تم حذف النمط: {removed}", alert=True)

            user_states[user_id] = {"state": "collecting_patterns"}
            text, buttons = get_patterns_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "reset_patterns":
            db["users"][uid]["patterns"] = [DEFAULT_PATTERN]
            db["users"][uid]["pattern"] = DEFAULT_PATTERN
            save_data(db)
            await event.answer("تمت إعادة الضبط إلى نمط واحد افتراضي.", alert=True)
            user_states[user_id] = {"state": "collecting_patterns"}
            text, buttons = get_patterns_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "add_account":
            prev_st = user_states.get(user_id)
            if prev_st and "client" in prev_st:
                await _safe_disconnect(prev_st["client"])
            user_states[user_id] = {"state": "awaiting_phone"}
            await event.edit(
                "📲 **لوحة تسجيل حساب جديد للصيد**\n\n"
                "أرسل رقم الهاتف الآن مع رمز الدولة (مثال: `+201012345678`):\n"
                "*(لإضافة حساب بـ API خاص به استخدم زر 🔑 API الحساب)*",
                buttons=[[Button.inline("❌ إلغاء", b"main_menu")]]
            )

        elif data == "manage_accounts":
            accounts = db["users"][uid].get("accounts", {})
            if not accounts:
                await event.answer("⚠️ لم تقم بإضافة أي أرقام بعد!", alert=True)
                return
            buttons = []
            for ph, info in accounts.items():
                api_tag = "🔑" if has_custom_api(info) else "⚙️"
                buttons.append([
                    Button.inline(f"{api_tag} {ph}", b"noop"),
                    Button.inline("🗑️ حذف", f"del_acc:{ph}".encode())
                ])
            buttons.append([Button.inline("🔙 رجوع", b"main_menu")])
            await event.edit("📱 **إدارة الأرقام المضافة:**\nاضغط على حذف لإزالة أي رقم من البوت:", buttons=buttons)

        elif data.startswith("del_acc:"):
            ph = data.split(":", 1)[1]
            stop_user_tasks(user_id, specific_key=f"📱 {ph}")
            db["users"][uid]["accounts"].pop(ph, None)
            save_data(db)
            await event.answer(f"تم حذف الرقم {ph}", alert=True)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "start_snipe_menu":
            accounts = db["users"][uid].get("accounts", {})
            if not accounts:
                await event.answer("⚠️ أضف رقماً واحداً على الأقل أولاً من زر (📲 تسجيل رقم)!", alert=True)
                return
            buttons = [[Button.inline("🔥 اختيار الكل (تشغيل جميع الأرقام معاً)", b"run_snipe:ALL")]]
            for ph, info in accounts.items():
                log_key = f"📱 {ph}"
                is_run = user_id in active_tasks and log_key in active_tasks[user_id] and not active_tasks[user_id][log_key].done()
                status_icon = "🟢 شغال" if is_run else "⚪ متوقف"
                api_icon = "🔑" if has_custom_api(info) else "⚙️"
                buttons.append([Button.inline(f"{api_icon} {ph} ({status_icon})", f"run_snipe:{ph}".encode())])
            buttons.append([Button.inline("🔙 رجوع", b"main_menu")])
            pats_str = " | ".join(db["users"][uid].get("patterns") or [DEFAULT_PATTERN])
            await event.edit(
                f"🚀 **اختر الحساب الذي تريد بدء الصيد عليه:**\n"
                f"الأنماط المحددة: `{pats_str}`\n"
                f"الفاصل الزمني: {format_delay_label(db['users'][uid])}\n"
                f"نظام الهدنة: {format_cooldown_label(db['users'][uid])}",
                buttons=buttons
            )

        elif data.startswith("run_snipe:"):
            choice = data.split(":", 1)[1]
            accounts = db["users"][uid].get("accounts", {})
            if user_id not in active_tasks:
                active_tasks[user_id] = {}

            targets = list(accounts.keys()) if choice == "ALL" else [choice]
            started = 0
            for ph in targets:
                if ph in accounts:
                    log_key = f"📱 {ph}"
                    stop_user_tasks(user_id, specific_key=log_key)
                    acc_info = accounts[ph]
                    active_tasks[user_id][log_key] = asyncio.create_task(sniper_worker(user_id, ph, acc_info))
                    started += 1

            await event.answer(f"🚀 بدأ الصيد على {started} حساب!", alert=True)
            text, buttons = get_live_check_view(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "stop_snipe":
            stopped = stop_user_tasks(user_id)
            await event.answer(f"🛑 تم إيقاف {stopped} عملية صيد بنجاح.", alert=True)
            text, buttons = get_main_menu(user_id)
            await event.edit(text, buttons=buttons)

        elif data == "live_check":
            text, buttons = get_live_check_view(user_id)
            try:
                await event.edit(text, buttons=buttons)
            except Exception:
                await event.answer("✅ الشاشة محدثة لآخر لحظة!")

        elif data == "owner_panel" and user_id == OWNER_ID:
            total_users = len(db["users"])
            unused_keys = [k for k, v in db["keys"].items() if v["used_by"] is None]

            text = (
                "👑 **لوحة تحكم الأونر الشاملة**\n\n"
                f"👥 **إجمالي المستخدمين:** `{total_users}`\n"
                f"🔑 **المفاتيح الجاهزة غير المستخدمة:** `{len(unused_keys)}`\n"
            )
            if unused_keys:
                text += "\n**آخر المفاتيح المتاحة:**\n" + "\n".join(f"• `{k}` ({db['keys'][k]['hours']} ساعة)" for k in unused_keys[:5])

            buttons = [
                [Button.inline("🔑 إنشاء مفتاح تفعيل (بالساعات)", b"owner_new_key")],
                [Button.inline("📊 إحصائيات المستخدمين وصيدهم", b"owner_stats")],
                [Button.inline("🚫 سحب التفعيل من مستخدم", b"owner_revoke")],
                [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
            ]
            await event.edit(text, buttons=buttons)

        elif data == "owner_new_key" and user_id == OWNER_ID:
            user_states[user_id] = {"state": "owner_create_key"}
            await event.edit(
                "⏳ **إنشاء مفتاح تفعيل جديد**\n\n"
                "أرسل الآن **عدد الساعات** لصلاحية المفتاح (مثال: `24` ليوم كامل، أو `1` لساعة واحدة):",
                buttons=[[Button.inline("❌ إلغاء", b"owner_panel")]]
            )

        elif data == "owner_stats" and user_id == OWNER_ID:
            lines = ["📊 **تقرير المستخدمين والصيد:**\n"]
            for u_str, u_info in db["users"].items():
                rem = (u_info.get("expires_at", 0) - time.time()) / 3600
                status = "الأونر 👑" if int(u_str) == OWNER_ID else (f"نشط ({rem:.1f} س) 🟢" if rem > 0 else "منتهي 🔴")
                sniped = u_info.get("sniped_count", 0)
                accs = len(u_info.get("accounts", {}))
                chs = len(u_info.get("channels", {}))
                lines.append(f"👤 **ID:** `{u_str}`\n   • الحالة: {status}\n   • صاد: `{sniped}` | أرقام: `{accs}` | قنوات: `{chs}`")

            buttons = [
                [Button.inline("🚫 سحب التفعيل من مستخدم", b"owner_revoke")],
                [Button.inline("🔙 رجوع للوحة الأونر", b"owner_panel")]
            ]
            await event.edit("\n".join(lines), buttons=buttons)

        elif data == "owner_revoke" and user_id == OWNER_ID:
            user_states[user_id] = {"state": "owner_revoke_user"}
            await event.edit(
                "🚫 **سحب الاشتراك من مستخدم**\n\n"
                "أرسل الآن **ID المستخدم** الذي تريد إيقاف اشتراكه وسحب صلاحيته فوراً:",
                buttons=[[Button.inline("❌ إلغاء", b"owner_panel")]]
            )
    except Exception:
        try:
            await event.answer("⚠️ حدث خطأ بسيط وتمت معالجته دون إيقاف البوت.", alert=False)
        except Exception:
            pass


# ================= تشغيل البوت =================
async def main():
    while True:
        try:
            print("🚀 جاري تشغيل البوت...")
            await bot.start(bot_token=BOT_TOKEN)
            print("✅ البوت يعمل الآن بنجاح!")
            await bot.run_until_disconnected()
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"⚠️ انقطع اتصال البوت مؤقتاً: {e} — جاري إعادة التشغيل بعد 5 ثوانٍ...")
            await _safe_disconnect(bot)
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(main())
