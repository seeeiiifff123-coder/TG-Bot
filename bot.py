import asyncio
import json
import os
import random
import secrets
import time
from typing import Any, Optional

from telethon import Button, TelegramClient, events
from telethon.errors import FloodWaitError, SessionPasswordNeededError
from telethon.tl.functions.payments import GetResaleStarGiftsRequest

# ==================== الإعدادات ====================
BOT_TOKEN = os.getenv("BOT_TOKEN", "9282702185:AAGZu0RBpf8Qe_-i_NjorzgkP53Z4Xco8sA")
OWNER_ID = int(os.getenv("OWNER_ID", os.getenv("ADMIN_ID", "8084315215")))
DEFAULT_API_ID = int(os.getenv("DEFAULT_API_ID", os.getenv("API_ID", "34290289")))
DEFAULT_API_HASH = os.getenv("DEFAULT_API_HASH", os.getenv("API_HASH", "2916ec8617115276ffd9da9391b40805"))

DATA_FILE = "bot_state.json"
USER_SESSION_NAME = "monitor_user_session"
BOT_SESSION_NAME = "panel_bot_session"

DEFAULT_STATE: dict[str, Any] = {
    "mode": "BOTH",          # "TON", "STARS", "BOTH"
    "max_diff_pct": 15.0,    # يساوي الفلور أو أقل أو أعلى لحد +15%
    "interval_sec": 6.0,     # فاصل زمني مريح لحساب واحد لتفادي FloodWait
    "running": False,
    "codes": {},             # code -> {"expires_at": ts, "used_by": int | None}
    "authorized_users": [OWNER_ID],
    "floors": {},            # "CURRENCY::GIFT::BACKDROP" أو "CURRENCY::GIFT::__ALL__"
    "seen_deals": [],
    "login_phone": None,
    "phone_code_hash": None,
}


def load_state() -> dict[str, Any]:
    if not os.path.exists(DATA_FILE):
        save_state(DEFAULT_STATE)
        return json.loads(json.dumps(DEFAULT_STATE))
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in DEFAULT_STATE.items():
            if k not in data:
                data[k] = json.loads(json.dumps(v))
        if OWNER_ID not in data["authorized_users"]:
            data["authorized_users"].append(OWNER_ID)
        return data
    except Exception:
        return json.loads(json.dumps(DEFAULT_STATE))


def save_state(state: dict[str, Any]) -> None:
    tmp = f"{DATA_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


def is_authorized(state: dict[str, Any], uid: int) -> bool:
    return uid == OWNER_ID or uid in state["authorized_users"]


state: dict[str, Any] = load_state()
ui_flows: dict[int, dict[str, Any]] = {}

user_client: Optional[TelegramClient] = None
bot_client: TelegramClient = TelegramClient(
    BOT_SESSION_NAME,
    DEFAULT_API_ID,
    DEFAULT_API_HASH,
)


# ==================== لوحات الأزرار ====================
def lock_keyboard():
    return [[Button.inline("🔑 إدخال كود التفعيل", b"enter_code")]]


def main_keyboard(uid: int):
    run_txt = "إيقاف المراقبة ⏸️" if state["running"] else "تشغيل المراقبة ▶️"
    rows = [
        [
            Button.inline(f"العملة: {state['mode']}", b"toggle_mode"),
            Button.inline(f"الحد: +{state['max_diff_pct']:.0f}%", b"cycle_diff"),
        ],
        [
            Button.inline(f"الفحص: {state['interval_sec']:.0f}s", b"cycle_interval"),
            Button.inline(run_txt, b"toggle_run"),
        ],
    ]
    if uid == OWNER_ID:
        rows.append([
            Button.inline("📱 تسجيل دخول بالرقم", b"start_phone_login"),
            Button.inline("🎟️ كود 7 أيام", b"gen_code:7"),
        ])
        rows.append([
            Button.inline("🎟️ كود 30 يوم", b"gen_code:30"),
            Button.inline("📊 الحالة", b"status"),
        ])
    else:
        rows.append([Button.inline("📊 الحالة", b"status")])
    return rows


def keypad_keyboard(digits: str):
    shown = digits if digits else "—"
    return [
        [Button.inline(f"الكود: {shown}", b"noop")],
        [Button.inline("1", b"kp:1"), Button.inline("2", b"kp:2"), Button.inline("3", b"kp:3")],
        [Button.inline("4", b"kp:4"), Button.inline("5", b"kp:5"), Button.inline("6", b"kp:6")],
        [Button.inline("7", b"kp:7"), Button.inline("8", b"kp:8"), Button.inline("9", b"kp:9")],
        [Button.inline("⌫ مسح", b"kp:back"), Button.inline("0", b"kp:0"), Button.inline("🧹 مسح الكل", b"kp:clear")],
        [Button.inline("✅ تأكيد الدخول", b"kp:confirm"), Button.inline("❌ إلغاء", b"kp:cancel")],
    ]


# ==================== الفلور والفلترة ====================
def get_floor(gift_name: str, backdrop: str, currency: str) -> Optional[float]:
    c = currency.upper()
    g = gift_name.strip().lower()
    b = backdrop.strip().lower()
    floors = state["floors"]

    if b:
        exact_k = f"{c}::{g}::{b}"
        if float(floors.get(exact_k, 0)) > 0:
            return float(floors[exact_k])

    all_k = f"{c}::{g}::__ALL__"
    if float(floors.get(all_k, 0)) > 0:
        return float(floors[all_k])

    return None


def update_floor(gift_name: str, backdrop: str, currency: str, price: float) -> None:
    if price <= 0:
        return
    c = currency.upper()
    g = gift_name.strip().lower()
    b = backdrop.strip().lower()
    changed = False

    if b:
        exact_k = f"{c}::{g}::{b}"
        if exact_k not in state["floors"] or price < float(state["floors"][exact_k]):
            state["floors"][exact_k] = price
            changed = True

    all_k = f"{c}::{g}::__ALL__"
    if all_k not in state["floors"] or price < float(state["floors"][all_k]):
        state["floors"][all_k] = price
        changed = True

    if changed:
        save_state(state)


async def fetch_telegram_resale_items() -> list[dict[str, Any]]:
    """
    مراقبة سوق هدايا تليجرام من الحساب المسجل بالرقم بهدوء.
    """
    global user_client
    if user_client is None or not user_client.is_connected():
        return []
    if not await user_client.is_user_authorized():
        return []

    results: list[dict[str, Any]] = []
    try:
        res = await user_client(
            GetResaleStarGiftsRequest(
                gift_id=0,
                offset="",
                limit=20,
                sort_by_price=False,
            )
        )
        gifts = getattr(res, "gifts", None) or []
        for g in gifts:
            gift_id = str(getattr(g, "id", getattr(g, "slug", "")))
            title = str(getattr(g, "title", getattr(g, "slug", f"Gift {gift_id}")))
            gift_name = str(getattr(g, "title", title)).split("#")[0].strip()
            backdrop = str(getattr(g, "backdrop_name", "") or "")
            stars_price = getattr(g, "resale_stars", None)
            ton_price = getattr(g, "resale_ton_amount", None)

            if stars_price is not None and float(stars_price) > 0:
                results.append({
                    "id": gift_id,
                    "title": title,
                    "gift_name": gift_name,
                    "backdrop": backdrop,
                    "currency": "STARS",
                    "price": float(stars_price),
                    "url": f"https://t.me/nft/{getattr(g, 'slug', '')}" if getattr(g, "slug", "") else "",
                })
            if ton_price is not None and float(ton_price) > 0:
                ton_val = float(ton_price) / 1e9 if float(ton_price) > 100000 else float(ton_price)
                results.append({
                    "id": gift_id,
                    "title": title,
                    "gift_name": gift_name,
                    "backdrop": backdrop,
                    "currency": "TON",
                    "price": ton_val,
                    "url": f"https://t.me/nft/{getattr(g, 'slug', '')}" if getattr(g, "slug", "") else "",
                })
    except FloodWaitError as fw:
        print(f"[FloodWait in resale fetch] {fw.seconds}s")
        await asyncio.sleep(fw.seconds + 3)
    except Exception as e:
        print(f"[Resale Fetch Info] {e}")

    return results


# ==================== حلقة المراقبة ====================
async def monitor_loop() -> None:
    while True:
        try:
            if not state["running"]:
                await asyncio.sleep(2.5)
                continue

            items = await fetch_telegram_resale_items()

            for item in items:
                currency = str(item.get("currency", "")).upper()
                if state["mode"] != "BOTH" and state["mode"] != currency:
                    continue

                price = float(item.get("price", 0) or 0)
                if price <= 0:
                    continue

                gift_name = str(item.get("gift_name") or item.get("title") or "Gift")
                backdrop = str(item.get("backdrop") or "")
                deal_id = str(item.get("id") or "")

                update_floor(state, gift_name, backdrop, currency, price)
                floor_val = get_floor(state, gift_name, backdrop, currency)
                if floor_val is None or floor_val <= 0:
                    continue

                diff_pct = ((price - floor_val) / floor_val) * 100.0
                if diff_pct > float(state["max_diff_pct"]):
                    continue

                uid = f"{currency}:{deal_id}:{price}"
                if uid in state["seen_deals"]:
                    continue

                state["seen_deals"].append(uid)
                state["seen_deals"] = state["seen_deals"][-3000:]
                save_state(state)

                sign = "+" if diff_pct > 0 else ""
                backdrop_line = f"🎨 الخلفية: `{backdrop}`\n" if backdrop else ""
                url_line = f"🔗 {item['url']}\n" if item.get("url") else ""

                msg = (
                    f"🎁 **{item.get('title', gift_name)}**\n"
                    f"{backdrop_line}"
                    f"💎 السعر: `{price} {currency}`\n"
                    f"📉 الفلور: `{floor_val} {currency}`\n"
                    f"📊 الفرق: `{sign}{diff_pct:.2f}%`\n"
                    f"{url_line}"
                )

                for target_uid in list(state["authorized_users"]):
                    try:
                        await bot_client.send_message(target_uid, msg)
                        await asyncio.sleep(0.3)
                    except FloodWaitError as fw:
                        await asyncio.sleep(fw.seconds + 2)
                    except Exception:
                        pass

            delay = max(4.0, float(state["interval_sec"])) + random.uniform(0.5, 1.5)
            await asyncio.sleep(delay)

        except FloodWaitError as fw:
            state["interval_sec"] = min(20.0, float(state["interval_sec"]) + 2.0)
            save_state()
            await asyncio.sleep(fw.seconds + 3)
        except Exception as e:
            print(f"[Monitor Loop Error] {e}")
            await asyncio.sleep(6.0)


# ==================== أوامر وأزرار البوت ====================
@bot_client.on(events.NewMessage(pattern=r"^/start(?:\s+(.+))?$"))
async def on_start(event):
    sender_id = event.sender_id
    code_arg = (event.pattern_match.group(1) or "").strip().upper()

    if code_arg and not is_authorized(state, sender_id):
        info = state["codes"].get(code_arg)
        now = time.time()
        if info and info.get("used_by") is None and float(info.get("expires_at", 0)) > now:
            info["used_by"] = sender_id
            state["authorized_users"].append(sender_id)
            save_state(state)
            await event.respond("✅ تم تفعيل الكود بنجاح!", buttons=main_keyboard(sender_id))
            return
        await event.respond("❌ الكود غير صالح أو منتهي أو مستخدم.", buttons=lock_keyboard())
        return

    if not is_authorized(state, sender_id):
        await event.respond("🔒 البوت يعمل بكود تفعيل فقط.", buttons=lock_keyboard())
        return

    await event.respond("🎛️ **لوحة التحكم**", buttons=main_keyboard(sender_id))


@bot_client.on(events.NewMessage)
async def on_text(event):
    if event.text and event.text.startswith("/"):
        return

    uid = event.sender_id
    flow = ui_flows.get(uid)
    if not flow:
        return

    step = flow.get("step")
    txt = (event.text or "").strip()

    if step == "waiting_activation_code":
        ui_flows.pop(uid, None)
        code = txt.upper()
        info = state["codes"].get(code)
        now = time.time()
        if info and info.get("used_by") is None and float(info.get("expires_at", 0)) > now:
            info["used_by"] = uid
            if uid not in state["authorized_users"]:
                state["authorized_users"].append(uid)
            save_state(state)
            await event.respond("✅ تم التفعيل بنجاح!", buttons=main_keyboard(uid))
        else:
            await event.respond("❌ الكود غير صحيح أو منتهي.", buttons=lock_keyboard())
        return

    if uid != OWNER_ID:
        return

    global user_client

    if step == "waiting_phone":
        phone = txt.replace(" ", "")
        await event.respond("⏳ جاري طلب الكود بالراحة لتفادي أي حظر مؤقت...")
        await asyncio.sleep(2.0)

        try:
            if user_client is None:
                user_client = TelegramClient(USER_SESSION_NAME, DEFAULT_API_ID, DEFAULT_API_HASH)
            if not user_client.is_connected():
                await user_client.connect()

            sent = await user_client.send_code_request(phone)
            state["login_phone"] = phone
            state["phone_code_hash"] = sent.phone_code_hash
            save_state(state)

            flow["step"] = "keypad_code"
            flow["digits"] = ""
            await event.respond(
                "🔢 **اكتب كود الدخول من لوحة الأرقام بالأسفل:**",
                buttons=keypad_keyboard(""),
            )
        except FloodWaitError as fw:
            ui_flows.pop(uid, None)
            await event.respond(f"⏳ تليجرام طلب انتظار `{fw.seconds}` ثانية. انتظر ثم جرّب تاني.")
        except Exception as e:
            ui_flows.pop(uid, None)
            await event.respond(f"❌ خطأ أثناء إرسال الكود: `{e}`")
        return

    if step == "waiting_2fa":
        await event.respond("🔐 جاري التحقق من الرمز الثاني (2FA)...")
        await asyncio.sleep(1.5)
        try:
            if user_client is None or not user_client.is_connected():
                user_client = TelegramClient(USER_SESSION_NAME, DEFAULT_API_ID, DEFAULT_API_HASH)
                await user_client.connect()

            await user_client.sign_in(password=txt)
            me = await user_client.get_me()
            ui_flows.pop(uid, None)
            state["phone_code_hash"] = None
            save_state(state)

            await event.respond(
                f"✅ **تم تسجيل الدخول بنجاح!**\nالحساب: `{getattr(me, 'first_name', '')}` (`{me.id}`)",
                buttons=main_keyboard(uid),
            )
        except FloodWaitError as fw:
            await event.respond(f"⏳ انتظار `{fw.seconds}` ثانية، أعد المحاولة بعدها.")
        except Exception as e:
            await event.respond(f"❌ الرمز الثاني غير صحيح أو حدث خطأ: `{e}`\nأعد إرساله أو اضغط إلغاء.")
        return


@bot_client.on(events.CallbackQuery)
async def on_cb(event):
    uid = event.sender_id
    data = event.data

    if data == b"noop":
        await event.answer()
        return

    if data == b"enter_code":
        ui_flows[uid] = {"step": "waiting_activation_code"}
        await event.answer()
        await event.respond("✍️ أرسل كود التفعيل:")
        return

    if not is_authorized(state, uid):
        await event.answer("🔒 فعّل كوداً أولاً.", alert=True)
        return

    if data.startswith(b"kp:"):
        flow = ui_flows.get(uid)
        if not flow or flow.get("step") != "keypad_code":
            await event.answer("انتهت جلسة الإدخال.", alert=True)
            return

        action = data.decode().split(":", 1)[1]
        digits = flow.get("digits", "")

        if action.isdigit() and len(digits) < 10:
            digits += action
        elif action == "back":
            digits = digits[:-1]
        elif action == "clear":
            digits = ""
        elif action == "cancel":
            ui_flows.pop(uid, None)
            await event.answer("تم الإلغاء")
            await event.edit("🎛️ **لوحة التحكم**", buttons=main_keyboard(uid))
            return
        elif action == "confirm":
            if not digits:
                await event.answer("اكتب الكود من الأزرار أولاً.", alert=True)
                return
            await event.answer("جاري الدخول...")
            await asyncio.sleep(1.5)
            global user_client
            try:
                if user_client is None or not user_client.is_connected():
                    user_client = TelegramClient(USER_SESSION_NAME, DEFAULT_API_ID, DEFAULT_API_HASH)
                    await user_client.connect()

                await user_client.sign_in(
                    phone=state["login_phone"],
                    code=digits,
                    phone_code_hash=state["phone_code_hash"],
                )
                me = await user_client.get_me()
                ui_flows.pop(uid, None)
                state["phone_code_hash"] = None
                save_state(state)

                await event.edit(
                    f"✅ **تم الدخول بنجاح!**\nالحساب: `{getattr(me, 'first_name', '')}` (`{me.id}`)",
                    buttons=main_keyboard(uid),
                )
                return
            except SessionPasswordNeededError:
                flow["step"] = "waiting_2fa"
                await event.edit(
                    "🔐 **الحساب عليه رمز تحقق بخطوتين (2FA).**\nأرسل الرمز الثاني الآن في رسالة:"
                )
                return
            except FloodWaitError as fw:
                await event.edit(f"⏳ تليجرام طلب انتظار `{fw.seconds}` ثانية.")
                return
            except Exception as e:
                flow["digits"] = ""
                await event.edit(
                    f"❌ خطأ في الكود: `{e}`\nأعد إدخاله من اللوحة:",
                    buttons=keypad_keyboard(""),
                )
                return

        flow["digits"] = digits
        await event.answer()
        try:
            await event.edit("🔢 **اكتب كود الدخول من لوحة الأرقام بالأسفل:**", buttons=keypad_keyboard(digits))
        except Exception:
            pass
        return

    if data == b"toggle_mode":
        order = ["TON", "STARS", "BOTH"]
        state["mode"] = order[(order.index(state["mode"]) + 1) % len(order)]
        save_state(state)
        await event.answer(f"الوضع: {state['mode']}")

    elif data == b"cycle_diff":
        diffs = [0.0, 5.0, 10.0, 15.0]
        idx = diffs.index(state["max_diff_pct"]) if state["max_diff_pct"] in diffs else -1
        state["max_diff_pct"] = diffs[(idx + 1) % len(diffs)]
        save_state(state)
        await event.answer(f"الحد: +{state['max_diff_pct']:.0f}%")

    elif data == b"cycle_interval":
        intervals = [5.0, 8.0, 12.0]
        idx = intervals.index(state["interval_sec"]) if state["interval_sec"] in intervals else -1
        state["interval_sec"] = intervals[(idx + 1) % len(intervals)]
        save_state(state)
        await event.answer(f"الفحص: {state['interval_sec']:.0f}s")

    elif data == b"toggle_run":
        state["running"] = not state["running"]
        save_state(state)
        await event.answer("تم التحديث")

    elif data == b"status":
        logged = False
        if user_client is not None and user_client.is_connected():
            try:
                logged = await user_client.is_user_authorized()
            except Exception:
                logged = False
        txt = (
            f"📊 **الحالة:**\n"
            f"• الحساب المراقب: `{'متصل ✅' if logged else 'غير مسجل ❌'}`\n"
            f"• التشغيل: `{'يعمل ✅' if state['running'] else 'متوقف ⏸️'}`\n"
            f"• العملة: `{state['mode']}`\n"
            f"• الحد: `+{state['max_diff_pct']:.0f}%`\n"
            f"• الفحص: `{state['interval_sec']:.0f}s`"
        )
        await event.answer()
        await event.respond(txt, buttons=main_keyboard(uid))
        return

    elif data == b"start_phone_login" and uid == OWNER_ID:
        ui_flows[uid] = {"step": "waiting_phone"}
        await event.answer()
        await event.respond("📱 أرسل رقم الهاتف بالصيغة الدولية (مثال: `+2010xxxxxxxx`):")
        return

    elif data.startswith(b"gen_code:") and uid == OWNER_ID:
        days = int(data.decode().split(":", 1)[1])
        new_code = secrets.token_hex(4).upper()
        state["codes"][new_code] = {
            "expires_at": time.time() + days * 86400,
            "used_by": None,
        }
        save_state(state)
        await event.answer("تم إنشاء الكود")
        await event.respond(
            f"🎟️ كود صالح {days} يوم:\n`{new_code}`\nأمر التفعيل: `/start {new_code}`",
            buttons=main_keyboard(uid),
        )
        return

    try:
        await event.edit(buttons=main_keyboard(uid))
    except Exception:
        pass


async def main() -> None:
    global user_client
    user_client = TelegramClient(USER_SESSION_NAME, DEFAULT_API_ID, DEFAULT_API_HASH)
    await user_client.connect()

    await bot_client.start(bot_token=BOT_TOKEN)
    asyncio.create_task(monitor_loop())
    await bot_client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
