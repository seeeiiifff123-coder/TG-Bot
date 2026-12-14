import asyncio
import json
import os
import random
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import aiohttp
from telethon import Button, TelegramClient, events
from telethon.errors import FloodWaitError, SessionPasswordNeededError

# ==================== الإعدادات الأساسية ====================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9282702185:AAGZu0RBpf8Qe_-i_NjorzgkP53Z4Xco8sA")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8084315215"))

# يفضل وضع API_ID و API_HASH في Environment Variables على Railway، أو تعديلهما هنا
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")

DATA_FILE = "bot_state.json"
USER_SESSION_NAME = "monitor_user_session"
BOT_SESSION_NAME = "controller_bot_session"


@dataclass
class State:
    mode: str = "BOTH"  # "TON", "STARS", "BOTH"
    max_diff_pct: float = 15.0
    interval_sec: float = 5.0  # فاصل آمن لحساب واحد
    floor_refresh_sec: float = 35.0
    running: bool = False
    codes: dict[str, dict[str, Any]] = field(default_factory=dict)
    authorized_users: list[int] = field(default_factory=lambda: [ADMIN_ID])
    # تخزين الفلور: مفتاح "gift::backdrop" وأيضاً "gift::__ALL__"
    floors: dict[str, float] = field(default_factory=dict)
    seen_deals: list[str] = field(default_factory=list)
    last_floor_update: float = 0.0
    login_phone: Optional[str] = None
    phone_code_hash: Optional[str] = None


state = State()

# حالات المحادثة المؤقتة للأدمن والمستخدمين (في الذاكرة)
# user_id -> {"step": ..., "keypad": str, "prompt_msg_id": int, "target_user": Optional[int]}
user_sessions_ui: dict[int, dict[str, Any]] = {}

user_client: Optional[TelegramClient] = None
bot_client: TelegramClient = TelegramClient(BOT_SESSION_NAME, API_ID or 1, API_HASH or "placeholder")


# ==================== حفظ واسترجاع الحالة ====================
def load_state() -> None:
    if not os.path.exists(DATA_FILE):
        save_state()
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        state.mode = raw.get("mode", "BOTH")
        state.max_diff_pct = float(raw.get("max_diff_pct", 15.0))
        state.interval_sec = float(raw.get("interval_sec", 5.0))
        state.floor_refresh_sec = float(raw.get("floor_refresh_sec", 35.0))
        state.running = bool(raw.get("running", False))
        state.codes = raw.get("codes", {})
        auth = set(raw.get("authorized_users", []))
        auth.add(ADMIN_ID)
        state.authorized_users = list(auth)
        state.floors = raw.get("floors", {})
        state.seen_deals = raw.get("seen_deals", [])[-3000:]
    except Exception as e:
        print(f"[State Load Warning] {e}")


def save_state() -> None:
    tmp_file = f"{DATA_FILE}.tmp"
    payload = {
        "mode": state.mode,
        "max_diff_pct": state.max_diff_pct,
        "interval_sec": state.interval_sec,
        "floor_refresh_sec": state.floor_refresh_sec,
        "running": state.running,
        "codes": state.codes,
        "authorized_users": state.authorized_users,
        "floors": state.floors,
        "seen_deals": state.seen_deals[-3000:],
    }
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, DATA_FILE)


def is_authorized(user_id: int) -> bool:
    return user_id == ADMIN_ID or user_id in state.authorized_users


# ==================== لوحات الأزرار (Inline Keyboards) ====================
def activation_keyboard():
    return [
        [Button.inline("🔑 إدخال كود التفعيل", b"act_enter_code")],
    ]


def main_panel_keyboard(user_id: int):
    run_label = "إيقاف المراقبة ⏸️" if state.running else "تشغيل المراقبة ▶️"
    rows = [
        [
            Button.inline(f"العملة: {state.mode}", b"btn_mode"),
            Button.inline(f"الحد: +{state.max_diff_pct:.1f}%", b"btn_diff"),
        ],
        [
            Button.inline(f"الفحص: {state.interval_sec:.1f}s", b"btn_interval"),
            Button.inline(run_label, b"btn_toggle_run"),
        ],
    ]
    if user_id == ADMIN_ID:
        rows.append([
            Button.inline("📱 ربط حساب المراقبة", b"admin_login_start"),
            Button.inline("🎟️ إدارة الأكواد", b"admin_codes_menu"),
        ])
        rows.append([
            Button.inline("🔄 تحديث الفلور الآن", b"admin_refresh_floor"),
            Button.inline("📊 الحالة", b"btn_status"),
        ])
    else:
        rows.append([Button.inline("📊 الحالة", b"btn_status")])
    return rows


def admin_codes_keyboard():
    return [
        [
            Button.inline("➕ كود يوم واحد", b"gen_code:1"),
            Button.inline("➕ كود 7 أيام", b"gen_code:7"),
        ],
        [
            Button.inline("➕ كود 30 يوم", b"gen_code:30"),
            Button.inline("📋 عرض الأكواد", b"list_codes"),
        ],
        [Button.inline("⬅️ رجوع للوحة", b"back_panel")],
    ]


def keypad_keyboard(current_digits: str, confirm_data: bytes, cancel_data: bytes):
    digits_display = current_digits if current_digits else "—"
    return [
        [Button.inline(f"المدخل: {digits_display}", b"noop")],
        [
            Button.inline("1", b"kp:1"),
            Button.inline("2", b"kp:2"),
            Button.inline("3", b"kp:3"),
        ],
        [
            Button.inline("4", b"kp:4"),
            Button.inline("5", b"kp:5"),
            Button.inline("6", b"kp:6"),
        ],
        [
            Button.inline("7", b"kp:7"),
            Button.inline("8", b"kp:8"),
            Button.inline("9", b"kp:9"),
        ],
        [
            Button.inline("⌫ مسح آخر رقم", b"kp:back"),
            Button.inline("0", b"kp:0"),
            Button.inline("🧹 تفريغ", b"kp:clear"),
        ],
        [
            Button.inline("✅ تأكيد", confirm_data),
            Button.inline("❌ إلغاء", cancel_data),
        ],
    ]


# ==================== حساب الفلور والفلترة ====================
def get_floor_for_item(gift_name: str, backdrop: str, currency: str) -> Optional[float]:
    g = (gift_name or "").strip().lower()
    b = (backdrop or "").strip().lower()
    c = currency.upper()

    if b:
        exact_key = f"{c}::{g}::{b}"
        if exact_key in state.floors and state.floors[exact_key] > 0:
            return float(state.floors[exact_key])

    all_key = f"{c}::{g}::__ALL__"
    if all_key in state.floors and state.floors[all_key] > 0:
        return float(state.floors[all_key])

    return None


def update_floor_from_deal(gift_name: str, backdrop: str, currency: str, price: float) -> None:
    if price <= 0:
        return
    g = (gift_name or "").strip().lower()
    b = (backdrop or "").strip().lower()
    c = currency.upper()
    changed = False

    if b:
        exact_key = f"{c}::{g}::{b}"
        cur_exact = state.floors.get(exact_key)
        if cur_exact is None or price < cur_exact:
            state.floors[exact_key] = price
            changed = True

    all_key = f"{c}::{g}::__ALL__"
    cur_all = state.floors.get(all_key)
    if cur_all is None or price < cur_all:
        state.floors[all_key] = price
        changed = True

    if changed:
        save_state()


def evaluate_deal(item: dict[str, Any]) -> tuple[bool, float, Optional[float]]:
    currency = str(item.get("currency", "")).upper()
    if state.mode != "BOTH" and state.mode != currency:
        return False, 0.0, None

    try:
        price = float(item["price"])
    except (KeyError, TypeError, ValueError):
        return False, 0.0, None

    if price <= 0:
        return False, 0.0, None

    gift_name = str(item.get("gift_name", item.get("title", "")))
    backdrop = str(item.get("backdrop", ""))

    floor_val = get_floor_for_item(gift_name, backdrop, currency)
    if floor_val is None or floor_val <= 0:
        return False, 0.0, None

    diff_pct = ((price - floor_val) / floor_val) * 100.0
    if diff_pct <= state.max_diff_pct:
        return True, diff_pct, floor_val

    return False, diff_pct, floor_val


# ==================== جلب البيانات (قابل للربط بالماركت أو تليجرام) ====================
async def refresh_floors_catalog() -> None:
    """
    تحديث جدول الفلور (حسب الهدية + الخلفية، والفلور العام).
    يُستدعى كل فترة زمنية متباعدة (مثلاً كل 35 ثانية) لتقليل الضغط.
    """
    state.last_floor_update = time.time()
    # ضع هنا منطق جلب أسعار الفلور من API الماركت أو سوق الهدايا إذا كان متاحاً كقائمة مجمّعة
    await asyncio.sleep(0.1)


async def fetch_recent_listings() -> list[dict[str, Any]]:
    """
    إرجاع أحدث الهدايا المعروضة للبيع.
    الشكل المتوقع لكل عنصر:
    {
        "id": "195267",
        "title": "Myth Mask #195267",
        "gift_name": "Myth Mask",
        "backdrop": "Black",
        "currency": "TON",  # أو "STARS"
        "price": 13.5,
        "url": "https://t.me/..."
    }
    """
    return []


# ==================== حلقة المراقبة الآمنة ====================
async def monitor_loop() -> None:
    while True:
        try:
            if not state.running:
                await asyncio.sleep(2.0)
                continue

            now = time.time()
            if now - state.last_floor_update >= state.floor_refresh_sec:
                await refresh_floors_catalog()

            listings = await fetch_recent_listings()

            for item in listings:
                deal_id = str(item.get("id", ""))
                currency = str(item.get("currency", "")).upper()
                price = float(item.get("price", 0))
                gift_name = str(item.get("gift_name", item.get("title", "Gift")))
                backdrop = str(item.get("backdrop", ""))

                # تحديث الفلور لو ظهر سعر أقل من المسجل
                update_floor_from_deal(gift_name, backdrop, currency, price)

                uid = f"{currency}:{deal_id}:{price}"
                if uid in state.seen_deals:
                    continue

                ok, diff_pct, floor_val = evaluate_deal(item)
                if ok and floor_val is not None:
                    state.seen_deals.append(uid)
                    if len(state.seen_deals) > 3000:
                        state.seen_deals = state.seen_deals[-3000:]
                    save_state()

                    sign = "+" if diff_pct > 0 else ""
                    backdrop_line = f"🎨 الخلفية: `{backdrop}`\n" if backdrop else ""
                    url_line = f"🔗 {item['url']}\n" if item.get("url") else ""

                    msg = (
                        f"🎁 **{item.get('title', gift_name)}**\n"
                        f"{backdrop_line}"
                        f"💎 السعر: `{price} {currency}`\n"
                        f"📉 الفلور: `{floor_val} {currency}`\n"
                        f"📊 الفارق: `{sign}{diff_pct:.2f}%`\n"
                        f"{url_line}"
                    )

                    for target_uid in list(state.authorized_users):
                        try:
                            await bot_client.send_message(target_uid, msg)
                            await asyncio.sleep(0.25)
                        except FloodWaitError as fw:
                            await asyncio.sleep(fw.seconds + 2)
                        except Exception as send_err:
                            print(f"[Notify Error to {target_uid}] {send_err}")

            # فاصل زمني آمن + عشوائية بسيطة لتفادي الأنماط الثابتة
            sleep_for = max(2.0, state.interval_sec) + random.uniform(0.3, 0.9)
            await asyncio.sleep(sleep_for)

        except FloodWaitError as fw:
            print(f"[FloodWait in Monitor] Sleeping {fw.seconds + 3}s")
            state.interval_sec = min(15.0, state.interval_sec + 1.5)
            save_state()
            await asyncio.sleep(fw.seconds + 3)
        except Exception as e:
            print(f"[Monitor Loop Error] {e}")
            await asyncio.sleep(5.0)


# ==================== معالجة أوامر وأزرار البوت ====================
@bot_client.on(events.NewMessage(pattern=r"^/start(?:\s+(.+))?$"))
async def on_start(event):
    sender_id = event.sender_id
    arg_code = (event.pattern_match.group(1) or "").strip().upper()

    if arg_code and not is_authorized(sender_id):
        await try_activate_code(event, sender_id, arg_code)
        return

    if not is_authorized(sender_id):
        await event.respond(
            "🔒 **هذا البوت يعمل بكود تفعيل فقط.**\n"
            "اضغط على الزر بالأسفل لإدخال الكود أو أرسل `/start الكود`.",
            buttons=activation_keyboard(),
        )
        return

    await event.respond(
        "🎛️ **لوحة التحكم الرئيسية**",
        buttons=main_panel_keyboard(sender_id),
    )


async def try_activate_code(event_or_cb, user_id: int, code: str) -> bool:
    code = code.strip().upper()
    info = state.codes.get(code)
    now = time.time()

    if not info:
        await event_or_cb.respond("❌ الكود غير موجود.", buttons=activation_keyboard())
        return False
    if info.get("used_by") is not None:
        await event_or_cb.respond("❌ هذا الكود مستخدم من قبل.", buttons=activation_keyboard())
        return False
    if float(info.get("expires_at", 0)) <= now:
        await event_or_cb.respond("❌ صلاحية هذا الكود منتهية.", buttons=activation_keyboard())
        return False

    info["used_by"] = user_id
    info["used_at"] = now
    if user_id not in state.authorized_users:
        state.authorized_users.append(user_id)
    save_state()

    await event_or_cb.respond(
        "✅ **تم تفعيل الكود بنجاح!**\nمرحباً بك في لوحة التحكم.",
        buttons=main_panel_keyboard(user_id),
    )
    return True


@bot_client.on(events.NewMessage)
async def on_text_message(event):
    if event.text and event.text.startswith("/"):
        return

    sender_id = event.sender_id
    ui = user_sessions_ui.get(sender_id)
    if not ui:
        return

    step = ui.get("step")
    text = (event.text or "").strip()

    # 1. إدخال كود التفعيل نصياً
    if step == "await_activation_code":
        user_sessions_ui.pop(sender_id, None)
        await try_activate_code(event, sender_id, text)
        return

    # 2. خطوات ربط حساب المراقبة للأدمن فقط
    if sender_id != ADMIN_ID:
        return

    global user_client

    if step == "await_phone":
        if not API_ID or not API_HASH:
            user_sessions_ui.pop(sender_id, None)
            await event.respond("⚠️ تأكد من ضبط `API_ID` و `API_HASH` أولاً في إعدادات السيرفر/الكود.")
            return

        phone = text.replace(" ", "")
        await event.respond("⏳ جاري إرسال كود الدخول بهدوء...")
        await asyncio.sleep(1.5)

        try:
            if user_client is None:
                user_client = TelegramClient(USER_SESSION_NAME, API_ID, API_HASH)
            if not user_client.is_connected():
                await user_client.connect()

            sent = await user_client.send_code_request(phone)
            state.login_phone = phone
            state.phone_code_hash = sent.phone_code_hash
            save_state()

            ui["step"] = "keypad_code"
            ui["keypad"] = ""
            await event.respond(
                "🔢 **أدخل كود التحقق من لوحة الأرقام بالأسفل:**",
                buttons=keypad_keyboard("", b"confirm_login_code", b"cancel_flow"),
            )
        except FloodWaitError as fw:
            user_sessions_ui.pop(sender_id, None)
            await event.respond(f"⏳ تليجرام طلب انتظار `{fw.seconds}` ثانية بسبب كثرة المحاولات. جرّب لاحقاً.")
        except Exception as e:
            user_sessions_ui.pop(sender_id, None)
            await event.respond(f"❌ تعذر إرسال الكود: `{e}`")
        return

    if step == "await_2fa":
        await event.respond("🔐 جاري التحقق من رمز التحقق بخطوتين...")
        await asyncio.sleep(1.2)
        try:
            if user_client is None or not user_client.is_connected():
                user_client = TelegramClient(USER_SESSION_NAME, API_ID, API_HASH)
                await user_client.connect()

            await user_client.sign_in(password=text)
            me = await user_client.get_me()
            user_sessions_ui.pop(sender_id, None)
            state.phone_code_hash = None
            save_state()

            await event.respond(
                f"✅ **تم تسجيل الدخول بنجاح!**\n"
                f"الحساب: `{getattr(me, 'first_name', '')}` (`{me.id}`)",
                buttons=main_panel_keyboard(sender_id),
            )
        except FloodWaitError as fw:
            await event.respond(f"⏳ انتظار إجباري `{fw.seconds}` ثانية، أعد المحاولة بعد انتهاء الوقت.")
        except Exception as e:
            await event.respond(f"❌ رمز التحقق بخطوتين غير صحيح أو حدث خطأ: `{e}`\nأعد إرسال الرمز أو اضغط إلغاء.")
        return


@bot_client.on(events.CallbackQuery)
async def on_callback(event):
    uid = event.sender_id
    data = event.data

    if data == b"noop":
        await event.answer()
        return

    # تفعيل كود لمستخدم غير مفعّل
    if data == b"act_enter_code":
        user_sessions_ui[uid] = {"step": "await_activation_code"}
        await event.answer()
        await event.respond("✍️ أرسل كود التفعيل الآن:")
        return

    if not is_authorized(uid):
        await event.answer("🔒 فعّل كوداً أولاً لاستخدام البوت.", alert=True)
        return

    # أزرار لوحة الأرقام (Keypad) للكود
    if data.startswith(b"kp:"):
        ui = user_sessions_ui.get(uid)
        if not ui or ui.get("step") != "keypad_code":
            await event.answer("انتهت جلسة الإدخال.", alert=True)
            return

        action = data.decode().split(":", 1)[1]
        cur = ui.get("keypad", "")

        if action.isdigit():
            if len(cur) < 10:
                cur += action
        elif action == "back":
            cur = cur[:-1]
        elif action == "clear":
            cur = ""

        ui["keypad"] = cur
        await event.answer()
        try:
            await event.edit(
                "🔢 **أدخل كود التحقق من لوحة الأرقام بالأسفل:**",
                buttons=keypad_keyboard(cur, b"confirm_login_code", b"cancel_flow"),
            )
        except Exception:
            pass
        return

    if data == b"confirm_login_code" and uid == ADMIN_ID:
        ui = user_sessions_ui.get(uid) or {}
        code_val = ui.get("keypad", "").strip()
        if not code_val:
            await event.answer("أدخل الكود أولاً من اللوحة.", alert=True)
            return

        await event.answer("جاري تسجيل الدخول...")
        await asyncio.sleep(1.2)

        try:
            if user_client is None or not user_client.is_connected():
                user_client = TelegramClient(USER_SESSION_NAME, API_ID, API_HASH)
                await user_client.connect()

            await user_client.sign_in(
                phone=state.login_phone,
                code=code_val,
                phone_code_hash=state.phone_code_hash,
            )
            me = await user_client.get_me()
            user_sessions_ui.pop(uid, None)
            state.phone_code_hash = None
            save_state()

            await event.edit(
                f"✅ **تم ربط حساب المراقبة بنجاح!**\n"
                f"الحساب: `{getattr(me, 'first_name', '')}` (`{me.id}`)",
                buttons=main_panel_keyboard(uid),
            )
        except SessionPasswordNeededError:
            ui["step"] = "await_2fa"
            await event.edit(
                "🔐 **الحساب محمي بكلمة مرور التحقق بخطوتين (2FA).**\n"
                "أرسل الرمز الثاني الآن في رسالة:"
            )
        except FloodWaitError as fw:
            await event.edit(f"⏳ تليجرام طلب انتظار `{fw.seconds}` ثانية.")
        except Exception as e:
            await event.edit(
                f"❌ فشل تسجيل الدخول بالكود: `{e}`\nأعد إدخال الكود من اللوحة:",
                buttons=keypad_keyboard("", b"confirm_login_code", b"cancel_flow"),
            )
        return

    if data == b"cancel_flow":
        user_sessions_ui.pop(uid, None)
        await event.answer("تم الإلغاء")
        await event.edit("🎛️ **لوحة التحكم الرئيسية**", buttons=main_panel_keyboard(uid))
        return

    # إعدادات اللوحة العامة
    if data == b"btn_mode":
        order = ["TON", "STARS", "BOTH"]
        state.mode = order[(order.index(state.mode) + 1) % len(order)]
        save_state()
        await event.answer(f"الوضع: {state.mode}")

    elif data == b"btn_diff":
        diffs = [0.0, 5.0, 10.0, 15.0]
        cur_idx = diffs.index(state.max_diff_pct) if state.max_diff_pct in diffs else -1
        state.max_diff_pct = diffs[(cur_idx + 1) % len(diffs)]
        save_state()
        await event.answer(f"الحد الأقصى: +{state.max_diff_pct:.0f}%")

    elif data == b"btn_interval":
        intervals = [4.0, 6.0, 10.0]
        cur_idx = intervals.index(state.interval_sec) if state.interval_sec in intervals else -1
        state.interval_sec = intervals[(cur_idx + 1) % len(intervals)]
        save_state()
        await event.answer(f"الفحص كل: {state.interval_sec:.1f}s")

    elif data == b"btn_toggle_run":
        state.running = not state.running
        save_state()
        await event.answer("تم التحديث")

    elif data == b"btn_status":
        status_txt = (
            f"📊 **حالة البوت:**\n"
            f"• التشغيل: `{'يعمل ✅' if state.running else 'متوقف ⏸️'}`\n"
            f"• العملة: `{state.mode}`\n"
            f"• حد الفارق: `+{state.max_diff_pct:.1f}%`\n"
            f"• فاصل الفحص: `{state.interval_sec:.1f}s`\n"
            f"• عدد الفلورات المسجلة: `{len(state.floors)}`"
        )
        await event.answer("تم جلب الحالة")
        await event.respond(status_txt, buttons=main_panel_keyboard(uid))
        return

    elif data == b"back_panel":
        await event.answer()
        await event.edit("🎛️ **لوحة التحكم الرئيسية**", buttons=main_panel_keyboard(uid))
        return

    # أزرار الأدمن فقط
    elif uid == ADMIN_ID:
        if data == b"admin_login_start":
            user_sessions_ui[uid] = {"step": "await_phone"}
            await event.answer()
            await event.respond(
                "📱 **أرسل رقم الهاتف الذي سيراقب منه البوت بالصيغة الدولية** (مثال: `+2010xxxxxxxx`):"
            )
            return

        elif data == b"admin_codes_menu":
            await event.answer()
            await event.edit("🎟️ **إدارة أكواد التفعيل**", buttons=admin_codes_keyboard())
            return

        elif data.startswith(b"gen_code:"):
            days = int(data.decode().split(":", 1)[1])
            new_code = secrets.token_hex(4).upper()
            state.codes[new_code] = {
                "expires_at": time.time() + days * 86400,
                "used_by": None,
                "created_at": time.time(),
            }
            save_state()
            await event.answer("تم إنشاء الكود")
            await event.respond(
                f"🎟️ **تم توليد كود جديد (صالح {days} يوم):**\n"
                f"الكود: `{new_code}`\n"
                f"رابط/أمر التفعيل: `/start {new_code}`",
                buttons=admin_codes_keyboard(),
            )
            return

        elif data == b"list_codes":
            now = time.time()
            if not state.codes:
                await event.answer("لا توجد أكواد بعد.", alert=True)
                return
            lines = ["📋 **الأكواد الحالية:**"]
            for c_str, info in list(state.codes.items())[-15:]:
                used = f"مستخدم ({info['used_by']})" if info.get("used_by") else "غير مستخدم"
                exp = "منتهي" if float(info.get("expires_at", 0)) <= now else "ساري"
                lines.append(f"• `{c_str}` — {exp} — {used}")
            await event.answer()
            await event.respond("\n".join(lines), buttons=admin_codes_keyboard())
            return

        elif data == b"admin_refresh_floor":
            await event.answer("جاري تحديث الفلور...")
            await refresh_floors_catalog()
            await event.respond("✅ تم تحديث الفلور.", buttons=main_panel_keyboard(uid))
            return

    try:
        await event.edit(buttons=main_panel_keyboard(uid))
    except Exception:
        pass


# ==================== التشغيل الرئيسي ====================
async def main() -> None:
    global user_client
    load_state()

    if API_ID and API_HASH:
        user_client = TelegramClient(USER_SESSION_NAME, API_ID, API_HASH)
        await user_client.connect()
        if await user_client.is_user_authorized():
            me = await user_client.get_me()
            print(f"[User Session Ready] {me.id}")
        else:
            print("[User Session] Not logged in yet. Use panel button to login.")

    await bot_client.start(bot_token=BOT_TOKEN)
    print("[Controller Bot Started]")

    asyncio.create_task(monitor_loop())
    await bot_client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
