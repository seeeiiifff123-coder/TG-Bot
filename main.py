import os
import re
import json
import time
import random
import string
import asyncio
from datetime import datetime
from collections import deque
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
    RPCError
)
from telethon.tl.functions.account import CheckUsernameRequest, UpdateUsernameRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputUserSelf

# ================= الإعدادات الأساسية =================
OWNER_ID = 8084315215
BOT_TOKEN = "9282702185:AAGZu0RBpf8Qe_-i_NjorzgkP53Z4Xco8sA"

API_ID = int(os.getenv("API_ID", "2040"))
API_HASH = os.getenv("API_HASH", "b18441a1ff607e10a989891a5462e627")

DATA_FILE = "data.json"
BACKUP_FILE = "cloud_backup.json"
DEFAULT_PATTERN = "حرف1_رقم_حرف1"


# ================= دوال مساعدة للأنماط =================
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

    return {
        "expires_at": 9999999999 if int(user_id) == OWNER_ID else user_obj.get("expires_at", 0),
        "sniped_count": user_obj.get("sniped_count", 0),
        "patterns": cleaned,
        "pattern": cleaned[0],
        "auto_claim": bool(user_obj.get("auto_claim", True)),
        "accounts": user_obj.get("accounts", {}) if isinstance(user_obj.get("accounts"), dict) else {}
    }


# ================= إدارة قاعدة البيانات والحفظ السحابي =================
def load_data():
    for path in (DATA_FILE, BACKUP_FILE):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict) and "users" in loaded:
                        normalized_users = {}
                        for uid_key, u_val in loaded.get("users", {}).items():
                            normalized_users[str(uid_key)] = normalize_user_record(u_val, uid_key)
                        return {
                            "keys": loaded.get("keys", {}) if isinstance(loaded.get("keys"), dict) else {},
                            "users": normalized_users
                        }
            except Exception:
                continue

    default_data = {
        "keys": {},
        "users": {
            str(OWNER_ID): normalize_user_record({}, OWNER_ID)
        }
    }
    save_data(default_data)
    return default_data


def save_data(data):
    for path in (DATA_FILE, BACKUP_FILE):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception:
            pass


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


# ================= متغيرات التشغيل بالذاكرة =================
user_states = {}
active_tasks = {}
live_logs = {}
found_cache = set()

bot = TelegramClient("bot_session", API_ID, API_HASH)


# ================= مولد اليوزرات الذكي (يدعم التكرار) =================
def generate_from_pattern(pattern_str):
    clean = pattern_str.strip()
    clean = clean.replace(" _ ", "_").replace(" _", "_").replace("_ ", "_")

    underscore_parts = clean.split("_")
    final_parts = []

    memory = {}
    last_char = ""
    is_first_char = True

    for part in underscore_parts:
        tokens = part.split()
        sub_res = ""
        for token in tokens:
            t = token.strip().lower()

            if t in ["مكرر", "نفسه", "repeat", "rep"]:
                ch = last_char if last_char else random.choice(string.ascii_lowercase)
                sub_res += ch
                is_first_char = False
                continue

            m = re.match(r'^(حرف|رقم|عشوائي|l|d|x)(\d+)?$', t)
            if m:
                base_type = m.group(1)
                group_id = m.group(2)

                if group_id:
                    key = f"{base_type}_{group_id}"
                    if key in memory:
                        ch = memory[key]
                    else:
                        if base_type in ["حرف", "l"]:
                            ch = random.choice(string.ascii_lowercase)
                        elif base_type in ["رقم", "d"]:
                            ch = random.choice(string.digits) if not is_first_char else random.choice(string.ascii_lowercase)
                        else:
                            ch = random.choice(string.ascii_lowercase + string.digits) if not is_first_char else random.choice(string.ascii_lowercase)
                        memory[key] = ch
                else:
                    if base_type in ["حرف", "l"]:
                        ch = random.choice(string.ascii_lowercase)
                    elif base_type in ["رقم", "d"]:
                        ch = random.choice(string.digits)
                    else:
                        ch = random.choice(string.ascii_lowercase + string.digits) if not is_first_char else random.choice(string.ascii_lowercase)

                sub_res += ch
                last_char = ch
                is_first_char = False
            else:
                cleaned_t = "".join(c for c in t if c in string.ascii_lowercase + string.digits)
                if cleaned_t:
                    sub_res += cleaned_t
                    last_char = cleaned_t[-1]
                    is_first_char = False

        final_parts.append(sub_res)

    result = "_".join(final_parts)

    if not result:
        return f"{random.choice(string.ascii_lowercase)}_{random.choice(string.digits)}_{random.choice(string.ascii_lowercase)}"
    if result[0].isdigit() or result[0] == "_":
        result = random.choice(string.ascii_lowercase) + result[1:]

    return result


# ================= فحص حالة اليوزر على الحساب قبل التثبيت =================
async def get_current_account_username(client):
    try:
        users = await client(GetUsersRequest([InputUserSelf()]))
        if users and getattr(users[0], "username", None):
            return users[0].username
    except Exception:
        pass
    return None


# ================= محرك الصيد العشوائي عبر كل الأنماط =================
async def sniper_worker(user_id, phone, session_str):
    uid = str(user_id)
    ensure_user(user_id)

    if user_id not in live_logs:
        live_logs[user_id] = {}

    live_logs[user_id][phone] = {
        "current": "جاري الاتصال...",
        "active_pattern": "-",
        "attempts": 0,
        "status": "يربط الحساب 🔄",
        "history": deque(maxlen=6)
    }

    client = TelegramClient(StringSession(session_str), API_ID, API_HASH)

    try:
        await client.connect()
        if not await client.is_user_authorized():
            live_logs[user_id][phone]["status"] = "الجلسة منتهية ❌"
            await bot.send_message(user_id, f"⚠️ الحساب `{phone}` خرج من الجلسة، يرجى حذفه وإضافته من جديد.")
            return

        existing_username = await get_current_account_username(client)
        if existing_username:
            await bot.send_message(
                user_id,
                f"ℹ️ الحساب `{phone}` عليه يوزر حالي `@{existing_username}`. في حال صيد يوزر جديد مع تفعيل التثبيت التلقائي سيتم استبداله."
            )

        live_logs[user_id][phone]["status"] = "شغال يصيد (عشوائي على كل الأنماط) 🟢"

        while True:
            if not is_authorized(user_id):
                live_logs[user_id][phone]["status"] = "انتهى الاشتراك 🛑"
                await bot.send_message(user_id, "⏰ انتهت مدة مفتاح التفعيل الخاص بك! توقف الصيد تلقائياً.")
                break

            ensure_user(user_id)
            user_patterns = db["users"][uid].get("patterns") or [DEFAULT_PATTERN]
            pattern = random.choice(user_patterns)

            auto_claim = db["users"][uid].get("auto_claim", True)
            username = generate_from_pattern(pattern)

            live_logs[user_id][phone]["current"] = f"@{username}"
            live_logs[user_id][phone]["active_pattern"] = pattern
            live_logs[user_id][phone]["attempts"] += 1
            now_str = datetime.now().strftime("%H:%M:%S")

            try:
                is_avail = await client(CheckUsernameRequest(username))
                if is_avail:
                    if auto_claim:
                        current_user = await get_current_account_username(client)
                        if current_user and current_user.lower() == username.lower():
                            live_logs[user_id][phone]["history"].appendleft(f"ℹ️ @{username} [{pattern}] (مثبت مسبقاً) [{now_str}]")
                            await asyncio.sleep(1.2)
                            continue

                        await client(UpdateUsernameRequest(username))
                        db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1
                        save_data(db)

                        live_logs[user_id][phone]["history"].appendleft(f"✅ @{username} [{pattern}] (تم التثبيت!) [{now_str}]")
                        live_logs[user_id][phone]["status"] = f"صاد @{username} وتوقف لحمايته 🏆"

                        replaced_note = f"\n🔄 **تم استبدال اليوزر السابق:** `@{current_user}`" if current_user else ""
                        msg = (
                            f"🎉 **مبروك! تم صيد وتثبيت يوزر جديد بنجاح!**\n\n"
                            f"🔹 **اليوزر:** @{username}\n"
                            f"🔣 **النمط المطابق:** `{pattern}`\n"
                            f"📱 **تم التثبيت على الحساب:** `{phone}`{replaced_note}\n"
                            f"🎯 **عدد المحاولات:** `{live_logs[user_id][phone]['attempts']}`\n\n"
                            f"ℹ️ *تم إيقاف الصيد على هذا الرقم تلقائياً حتى لا يتم استبدال اليوزر الجديد.*"
                        )
                        await bot.send_message(user_id, msg)
                        if user_id != OWNER_ID:
                            await bot.send_message(OWNER_ID, f"🔔 المستخدم `{user_id}` صاد اليوزر @{username} بالنمط `{pattern}` على الحساب `{phone}`!")
                        break
                    else:
                        if username not in found_cache:
                            found_cache.add(username)
                            db["users"][uid]["sniped_count"] = db["users"][uid].get("sniped_count", 0) + 1
                            save_data(db)
                            live_logs[user_id][phone]["history"].appendleft(f"🟢 @{username} [{pattern}] (متاح!) [{now_str}]")

                            msg = (
                                f"🚨 **لقطة! يوزر متاح للصيد الآن:**\n\n"
                                f"🔹 **اليوزر المتاح:** @{username}\n"
                                f"🔣 **النمط المطابق:** `{pattern}`\n"
                                f"📱 **بواسطة فحص الحساب:** `{phone}`\n"
                                f"⚙️ **وضع التثبيت التلقائي:** معطل (إشعار فقط)"
                            )
                            await bot.send_message(user_id, msg)
                else:
                    live_logs[user_id][phone]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")

            except FloodWaitError as e:
                live_logs[user_id][phone]["status"] = f"استراحة FloodWait ({e.seconds} ث) ⏳"
                live_logs[user_id][phone]["history"].appendleft(f"⏳ حظر مؤقت {e.seconds}ث [{now_str}]")
                await asyncio.sleep(e.seconds + 2)
                live_logs[user_id][phone]["status"] = "شغال يصيد (عشوائي على كل الأنماط) 🟢"
            except UsernamePurchaseAvailableError:
                live_logs[user_id][phone]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
            except UsernameOccupiedError:
                live_logs[user_id][phone]["history"].appendleft(f"❌ @{username} [{pattern}] (مأخوذ) [{now_str}]")
            except UsernameInvalidError:
                live_logs[user_id][phone]["history"].appendleft(f"🚫 @{username} [{pattern}] (محظور من تليجرام) [{now_str}]")
            except RPCError as e:
                err_name = e.__class__.__name__
                if "Purchase" in err_name or "FRAGMENT" in str(e).upper():
                    live_logs[user_id][phone]["history"].appendleft(f"💎 @{username} [{pattern}] (مزاد Fragment) [{now_str}]")
                else:
                    live_logs[user_id][phone]["history"].appendleft(f"❌ @{username} [{pattern}] (مرفوض) [{now_str}]")
            except (ConnectionError, OSError):
                live_logs[user_id][phone]["status"] = "إعادة اتصال بالسيرفر 🔄"
                await asyncio.sleep(3)
                await client.connect()
                live_logs[user_id][phone]["status"] = "شغال يصيد (عشوائي على كل الأنماط) 🟢"
            except Exception:
                await asyncio.sleep(1.5)

            await asyncio.sleep(1.2)

    except asyncio.CancelledError:
        live_logs[user_id][phone]["status"] = "متوقف 🛑"
    finally:
        await client.disconnect()


def stop_user_tasks(user_id, specific_phone=None):
    if user_id not in active_tasks:
        return 0
    stopped = 0
    phones = [specific_phone] if specific_phone else list(active_tasks[user_id].keys())
    for ph in phones:
        task = active_tasks[user_id].pop(ph, None)
        if task and not task.done():
            task.cancel()
            stopped += 1
        if user_id in live_logs and ph in live_logs[user_id]:
            live_logs[user_id][ph]["status"] = "متوقف 🛑"
    return stopped


# ================= القوائم والأزرار =================
def get_main_menu(user_id):
    uid = str(user_id)
    ensure_user(user_id)
    u_data = db["users"][uid]

    auto_status = "مفعل ✅ (يثبت في الحساب)" if u_data.get("auto_claim", True) else "معطل ❌ (يرسل رسالة فقط)"
    patterns_list = u_data.get("patterns") or [DEFAULT_PATTERN]
    patterns_preview = " | ".join(patterns_list[:3]) + (" ..." if len(patterns_list) > 3 else "")
    acc_count = len(u_data.get("accounts", {}))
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
        f"📱 **الأرقام المضافة:** `{acc_count}` (يعمل منها الآن: `{running_count}`)\n"
        f"🔣 **الأنماط ({len(patterns_list)}) [عشوائي]:** `{patterns_preview}`\n"
        f"⚙️ **التثبيت التلقائي:** {auto_status}\n"
    )

    buttons = [
        [Button.inline("🚀 بدء الصيد", b"start_snipe_menu"), Button.inline("🛑 إيقاف الصيد", b"stop_snipe")],
        [Button.inline("📡 Live Check (فحص حي)", b"live_check")],
        [Button.inline("🔣 إضافة / إدارة الأنماط", b"set_pattern"), Button.inline("⚙️ التثبيت التلقائي", b"toggle_claim")],
        [Button.inline("➕ إضافة رقم", b"add_account"), Button.inline("📱 إدارة أرقامي", b"manage_accounts")]
    ]

    if user_id == OWNER_ID:
        buttons.append([Button.inline("👑 لوحة تحكم الأونر (المفاتيح والمستخدمين)", b"owner_panel")])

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
        "\n✍️ **أرسل النمط الأول الآن**، وبعدها ابعت التاني والتالت وأكتر براحتك رسالة ورا رسالة.\n"
        "✅ أول ما تخلص، اكتب **`تم`** عشان يحفظ القائمة ويرجعك للقائمة الرئيسية."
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
            "اضغط على **بدء الصيد** من القائمة الرئيسية لتشغيل الحسابات."
        )
    else:
        lines = ["📡 **شاشة الفحص المباشر (Live Check)**\n"]
        for phone, info in logs.items():
            lines.append(f"📱 **الحساب:** `{phone}`")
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
        [Button.inline("🛑 إيقاف الصيد فوراً", b"stop_snipe")],
        [Button.inline("🔙 رجوع للقائمة الرئيسية", b"main_menu")]
    ]
    return text, buttons


# ================= معالجة الأوامر والرسائل =================
@bot.on(events.NewMessage(pattern="/start"))
async def start_handler(event):
    user_id = event.sender_id
    user_states.pop(user_id, None)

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
            await bot.send_message(OWNER_ID, f"🔑 قام المستخدم `{user_id}` بتفعيل المفتاح `{key_input}` لمدة `{hours}` ساعة.")
        else:
            await event.respond("❌ **مفتاح غير صالح أو مستخدم من قبل!**\nأرسل مفتاح تفعيل صحيح للتشغيل:")
        return

    if not state_info:
        return

    state = state_info.get("state")

    if state == "collecting_patterns":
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
        phone = (event.text or "").strip().replace(" ", "")
        msg = await event.respond("⏳ جاري إرسال كود التحقق إلى حسابك في تليجرام...")
        client = TelegramClient(StringSession(), API_ID, API_HASH)
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
            user_states[user_id] = {
                "state": "awaiting_code",
                "phone": phone,
                "client": client,
                "phone_code_hash": sent.phone_code_hash
            }
            await msg.edit(
                "📩 **تم إرسال الكود إلى حسابك!**\n\n"
                "⚠️ **مهم جداً:** أرسل الكود هنا **مفرقاً بمسافات** (مثال: `1 2 3 4 5`) حتى لا يقوم تليجرام بحظر الكود:",
                buttons=[[Button.inline("❌ إلغاء", b"cancel_action")]]
            )
        except Exception as e:
            await client.disconnect()
            user_states.pop(user_id, None)
            await msg.edit(f"❌ حدث خطأ أثناء إرسال الكود:\n`{e}`", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])

    elif state == "awaiting_code":
        code = (event.text or "").strip().replace(" ", "").replace("-", "")
        client = state_info["client"]
        phone = state_info["phone"]
        phone_code_hash = state_info["phone_code_hash"]

        try:
            await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
            session_str = client.session.save()
            await client.disconnect()

            ensure_user(user_id)
            db["users"][str(user_id)]["accounts"][phone] = {"session": session_str}
            save_data(db)
            user_states.pop(user_id, None)

            await event.respond(
                f"✅ **تم تسجيل الدخول وإضافة الحساب `{phone}` بنجاح!**",
                buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
            )
        except SessionPasswordNeededError:
            user_states[user_id]["state"] = "awaiting_2fa"
            await event.respond(
                "🔐 الحساب محمي **بالتحقق بخطوتين (2FA)**.\nأرسل كلمة المرور الآن:",
                buttons=[[Button.inline("❌ إلغاء", b"cancel_action")]]
            )
        except (PhoneCodeInvalidError, PhoneCodeExpiredError):
            await event.respond("❌ الكود غير صحيح أو انتهت صلاحيته، حاول إرساله مرة أخرى بمسافات:")
        except Exception as e:
            await client.disconnect()
            user_states.pop(user_id, None)
            await event.respond(f"❌ فشل تسجيل الدخول:\n`{e}`", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])

    elif state == "awaiting_2fa":
        password = (event.text or "").strip()
        client = state_info["client"]
        phone = state_info["phone"]
        try:
            await client.sign_in(password=password)
            session_str = client.session.save()
            await client.disconnect()

            ensure_user(user_id)
            db["users"][str(user_id)]["accounts"][phone] = {"session": session_str}
            save_data(db)
            user_states.pop(user_id, None)

            await event.respond(
                f"✅ **تم التحقق وإضافة الحساب `{phone}` بنجاح!**",
                buttons=[[Button.inline("🔙 القائمة الرئيسية", b"main_menu")]]
            )
        except PasswordHashInvalidError:
            await event.respond("❌ كلمة المرور غير صحيحة، أعد المحاولة:")
        except Exception as e:
            await client.disconnect()
            user_states.pop(user_id, None)
            await event.respond(f"❌ حدث خطأ:\n`{e}`", buttons=[[Button.inline("🔙 رجوع", b"main_menu")]])

    elif state == "owner_create_key" and user_id == OWNER_ID:
        try:
            hours = float((event.text or "").strip())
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

    if not is_authorized(user_id):
        await event.answer("❌ انتهى اشتراكك! أرسل مفتاح تفعيل جديد.", alert=True)
        return

    ensure_user(user_id)
    uid = str(user_id)

    if data == "main_menu":
        user_states.pop(user_id, None)
        text, buttons = get_main_menu(user_id)
        await event.edit(text, buttons=buttons)

    elif data == "cancel_action":
        st = user_states.pop(user_id, None)
        if st and "client" in st:
            await st["client"].disconnect()
        text, buttons = get_main_menu(user_id)
        await event.edit(text, buttons=buttons)

    elif data == "toggle_claim":
        curr = db["users"][uid].get("auto_claim", True)
        db["users"][uid]["auto_claim"] = not curr
        save_data(db)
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
        user_states[user_id] = {"state": "awaiting_phone"}
        await event.edit(
            "➕ **إضافة حساب جديد للصيد**\n\n"
            "أرسل رقم الهاتف الآن مع رمز الدولة (مثال: `+201012345678`):",
            buttons=[[Button.inline("❌ إلغاء", b"main_menu")]]
        )

    elif data == "manage_accounts":
        accounts = db["users"][uid].get("accounts", {})
        if not accounts:
            await event.answer("⚠️ لم تقم بإضافة أي أرقام بعد!", alert=True)
            return
        buttons = []
        for ph in accounts.keys():
            buttons.append([
                Button.inline(f"📱 {ph}", b"noop"),
                Button.inline("🗑️ حذف", f"del_acc:{ph}".encode())
            ])
        buttons.append([Button.inline("🔙 رجوع", b"main_menu")])
        await event.edit("📱 **إدارة الأرقام المضافة:**\nاضغط على حذف لإزالة أي رقم من البوت:", buttons=buttons)

    elif data.startswith("del_acc:"):
        ph = data.split(":", 1)[1]
        stop_user_tasks(user_id, specific_phone=ph)
        db["users"][uid]["accounts"].pop(ph, None)
        save_data(db)
        await event.answer(f"تم حذف الرقم {ph}", alert=True)
        text, buttons = get_main_menu(user_id)
        await event.edit(text, buttons=buttons)

    elif data == "start_snipe_menu":
        accounts = db["users"][uid].get("accounts", {})
        if not accounts:
            await event.answer("⚠️ أضف رقماً واحداً على الأقل أولاً من زر (➕ إضافة رقم)!", alert=True)
            return
        buttons = [[Button.inline("🔥 اختيار الكل (تشغيل جميع الأرقام معاً)", b"run_snipe:ALL")]]
        for ph in accounts.keys():
            is_run = user_id in active_tasks and ph in active_tasks[user_id] and not active_tasks[user_id][ph].done()
            status_icon = "🟢 شغال" if is_run else "⚪ متوقف"
            buttons.append([Button.inline(f"📱 {ph} ({status_icon})", f"run_snipe:{ph}".encode())])
        buttons.append([Button.inline("🔙 رجوع", b"main_menu")])
        pats_str = " | ".join(db["users"][uid].get("patterns") or [DEFAULT_PATTERN])
        await event.edit(
            f"🚀 **اختر الحساب الذي تريد بدء الصيد عليه:**\n"
            f"الأنماط المحددة (فحص عشوائي): `{pats_str}`",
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
                stop_user_tasks(user_id, specific_phone=ph)
                session_str = accounts[ph]["session"]
                active_tasks[user_id][ph] = asyncio.create_task(sniper_worker(user_id, ph, session_str))
                started += 1

        await event.answer(f"🚀 بدأ الصيد على {started} حساب!", alert=True)
        text, buttons = get_live_check_view(user_id)
        await event.edit(text, buttons=buttons)

    elif data == "stop_snipe":
        stopped = stop_user_tasks(user_id)
        await event.answer(f"🛑 تم إيقاف {stopped} حساب بنجاح.", alert=True)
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
            lines.append(f"👤 **ID:** `{u_str}`\n   • الحالة: {status}\n   • صاد: `{sniped}` يوزر | الأرقام: `{accs}`")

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


# ================= تشغيل البوت =================
async def main():
    print("🚀 جاري تشغيل البوت...")
    await bot.start(bot_token=BOT_TOKEN)
    print("✅ البوت يعمل الآن بنجاح!")
    await bot.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
