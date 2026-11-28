import asyncio
import os
import re
import time
from urllib.parse import quote_plus, urlsplit, urlunsplit
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated, UserNotParticipant
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from pymongo import MongoClient
from config import ADMIN

# ==================== DARKFLIX BRANDING & CONFIG ====================
BRAND_NAME = "DarkFlix"
MAIN_CHANNEL = "@allhty4ku"
MAIN_CHANNEL_URL = "https://t.me/allhty4ku"
FIXED_COOLDOWN = 30  # Fixed 30 seconds — never increases or decreases

MONGO_URI = os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI") or ""
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "darkflix_contact_bot")
DB_LOCAL_FILE = "db_uri.txt"


def _normalize_admins(raw_admin):
    if isinstance(raw_admin, (list, tuple, set)):
        out = []
        for x in raw_admin:
            try:
                out.append(int(x))
            except (ValueError, TypeError):
                pass
        return out
    try:
        return [int(raw_admin)]
    except (ValueError, TypeError):
        return []


BASE_ADMIN_IDS = _normalize_admins(ADMIN)
PRIMARY_ADMIN = BASE_ADMIN_IDS[0] if BASE_ADMIN_IDS else int(ADMIN)

# Runtime memory dictionaries
user_cooldowns = {}
message_memory = {}
admin_states = {}
known_users_set = set()
MAX_MEMORY_LIMIT = 200

DEFAULT_WELCOME_PHOTO = (
    "https://tlnk.top/file/AgACAgUAAxkBAAEN0AJrClcPtZtABzgoQ42NMwuv6Vs0uQACCRVrG9j6UFSGNLoUnFUtegEAAwIAA3kAAz0E"
    "?name=photo.jpg&type=image%2Fjpeg"
)

DEFAULT_WELCOME_MSG = (
    f"<blockquote>🎬 <b><i>WELCOME TO {BRAND_NAME} OFFICIAL DESK</i></b> ✨\n\n"
    "👋 <b>Hello {name}!</b> (<code>{username}</code>)\n"
    f"💎 <i>Aapka swagat hai {BRAND_NAME} ke Official Support Desk par.</i>\n"
    "💬 Apna message, query ya order detail yahan bhejein—team jald reply karegi.\n\n"
    f"🆔 <b>Your ID:</b> <code>{id}</code>\n"
    f"📺 <b>Main Channel:</b> <code>{MAIN_CHANNEL}</code></blockquote>"
)

DEFAULT_WELCOME_BUTTONS = [
    [{"text": f"🎬 Join {BRAND_NAME} Main Channel", "url": MAIN_CHANNEL_URL}]
]

DEFAULT_TRIGGERS = [
    {
        "keywords": ["price", "prize", "rate", "kitne ka", "cost", "kya hai eska", "kya price", "plan"],
        "messages": [
            f"<blockquote>🎬 <b><i>{BRAND_NAME} • Plans &amp; Pricing</i></b>\n\n⚡ Jis plan ya item ki price chahiye uska exact naam likh kar bhejein.\n📺 Main Channel: <code>{MAIN_CHANNEL}</code></blockquote>",
            f"<blockquote>💎 <b><i>{BRAND_NAME} • Instant Support</i></b>\n\n🔥 Aapka message team ko mil jayega, jald hi best update milega.</blockquote>"
        ]
    },
    {
        "keywords": ["hai kya", "available", "stock", "ye chiz hai", "mil jayega", "channel"],
        "messages": [
            f"<blockquote>✨ <b><i>{BRAND_NAME} • Availability &amp; Updates</i></b>\n\n🚀 Jo cheez ya update chahiye uska naam likhein.\n📺 Official Channel: <code>{MAIN_CHANNEL}</code></blockquote>",
            f"<blockquote>👑 <b><i>{BRAND_NAME} • Live Desk</i></b>\n\n💬 Direct message bhejein, owner jald reply karenge.</blockquote>"
        ]
    }
]

bot_cache = {
    "cooldown": FIXED_COOLDOWN,
    "triggers": [dict(t) for t in DEFAULT_TRIGGERS],
    "extra_admins": [],
    "welcome_msg": DEFAULT_WELCOME_MSG,
    "welcome_photo": DEFAULT_WELCOME_PHOTO,
    "welcome_buttons": [list(row) for row in DEFAULT_WELCOME_BUTTONS],
    "fsub_enabled": False,
    "fsub_channels": [],  # list of {"chat_id": int|str, "title": str, "invite_link": str}
    "mongo_ready": False,
    "last_ping_ms": 0
}


def get_all_admin_ids() -> list[int]:
    merged = list(BASE_ADMIN_IDS)
    for uid in bot_cache.get("extra_admins", []):
        if uid not in merged:
            merged.append(uid)
    return merged


def is_admin_user(uid: int) -> bool:
    return bool(uid and uid in get_all_admin_ids())


dynamic_admin_filter = filters.create(
    lambda _, __, m: bool(m.from_user and m.from_user.id in get_all_admin_ids())
)

_mongo_client = None
_config_col = None
_users_col = None


# ==================== DB URI AUTO-FIX & FAST PING ====================
def _auto_fix_mongo_uri(raw_uri: str) -> tuple[str, list[str]]:
    fixes = []
    cleaned = (raw_uri or "").strip()
    uri = re.sub(r"\s+", "", cleaned)
    if cleaned != uri:
        fixes.append("extra spaces/newlines hataye gaye")

    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        if "@cluster" in uri or ".mongodb.net" in uri:
            uri = "mongodb+srv://" + uri.lstrip(":/")
            fixes.append("<code>mongodb+srv://</code> prefix joda gaya")
        else:
            uri = "mongodb://" + uri.lstrip(":/")
            fixes.append("<code>mongodb://</code> prefix joda gaya")

    if "://" in uri and "@" in uri.split("://", 1)[1]:
        scheme, rest = uri.split("://", 1)
        creds_part, host_part = rest.rsplit("@", 1)
        if ":" in creds_part:
            user, pwd = creds_part.split(":", 1)
            safe_pwd = quote_plus(pwd)
            if safe_pwd != pwd:
                uri = f"{scheme}://{user}:{safe_pwd}@{host_part}"
                fixes.append("password ke special characters encode kiye gaye")

    parts = urlsplit(uri)
    if parts.scheme == "mongodb+srv" and "retrywrites" not in parts.query.lower():
        new_query = (
            f"{parts.query}&retryWrites=true&w=majority"
            if parts.query
            else "retryWrites=true&w=majority"
        )
        uri = urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))
        fixes.append("<code>retryWrites=true&amp;w=majority</code> add kiya gaya")

    return uri, fixes


def _test_mongo_connection_sync(uri: str) -> tuple[bool, str, int]:
    start_t = time.perf_counter()
    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=2200,
        connectTimeoutMS=2200,
        socketTimeoutMS=2500
    )
    try:
        client.admin.command("ping")
        ms = int((time.perf_counter() - start_t) * 1000)
        return True, "OK", ms
    except Exception as e:
        ms = int((time.perf_counter() - start_t) * 1000)
        return False, str(e), ms
    finally:
        try:
            client.close()
        except Exception:
            pass


if not MONGO_URI and os.path.exists(DB_LOCAL_FILE):
    try:
        with open(DB_LOCAL_FILE, "r", encoding="utf-8") as f:
            saved_uri = f.read().strip()
            if saved_uri:
                MONGO_URI = saved_uri
                os.environ["MONGO_URI"] = saved_uri
    except Exception:
        pass


def get_collections():
    global _mongo_client, _config_col, _users_col
    if not MONGO_URI:
        return None, None
    if _mongo_client is None:
        _mongo_client = MongoClient(
            MONGO_URI,
            serverSelectionTimeoutMS=2200,
            connectTimeoutMS=2200,
            socketTimeoutMS=2500,
            maxPoolSize=10
        )
        db = _mongo_client[MONGO_DB_NAME]
        _config_col = db["bot_config"]
        _users_col = db["users"]
    return _config_col, _users_col


def _sync_load_from_mongo():
    cfg_col, usr_col = get_collections()
    if cfg_col is None:
        return

    doc = cfg_col.find_one({"_id": "main_settings"})
    if not doc:
        doc = {
            "_id": "main_settings",
            "cooldown": FIXED_COOLDOWN,
            "triggers": DEFAULT_TRIGGERS,
            "extra_admins": [],
            "welcome_msg": DEFAULT_WELCOME_MSG,
            "welcome_photo": DEFAULT_WELCOME_PHOTO,
            "welcome_buttons": DEFAULT_WELCOME_BUTTONS,
            "fsub_enabled": False,
            "fsub_channels": []
        }
        cfg_col.insert_one(doc)

    bot_cache["cooldown"] = FIXED_COOLDOWN
    bot_cache["triggers"] = doc.get("triggers") or [dict(t) for t in DEFAULT_TRIGGERS]
    bot_cache["extra_admins"] = [int(x) for x in doc.get("extra_admins", []) if str(x).isdigit()]
    bot_cache["welcome_msg"] = doc.get("welcome_msg") or DEFAULT_WELCOME_MSG
    bot_cache["welcome_photo"] = doc.get("welcome_photo") if "welcome_photo" in doc else DEFAULT_WELCOME_PHOTO
    bot_cache["welcome_buttons"] = doc.get("welcome_buttons") if "welcome_buttons" in doc else [list(r) for r in DEFAULT_WELCOME_BUTTONS]
    bot_cache["fsub_enabled"] = bool(doc.get("fsub_enabled", False))
    bot_cache["fsub_channels"] = doc.get("fsub_channels", [])
    bot_cache["mongo_ready"] = True

    if usr_col is not None:
        for u in usr_col.find({}, {"_id": 1}).limit(5000):
            if "_id" in u:
                known_users_set.add(u["_id"])


def _sync_save_config():
    cfg_col, _ = get_collections()
    if cfg_col is None:
        return
    cfg_col.update_one(
        {"_id": "main_settings"},
        {
            "$set": {
                "cooldown": FIXED_COOLDOWN,
                "triggers": bot_cache["triggers"],
                "extra_admins": bot_cache["extra_admins"],
                "welcome_msg": bot_cache["welcome_msg"],
                "welcome_photo": bot_cache.get("welcome_photo", DEFAULT_WELCOME_PHOTO),
                "welcome_buttons": bot_cache["welcome_buttons"],
                "fsub_enabled": bot_cache["fsub_enabled"],
                "fsub_channels": bot_cache["fsub_channels"]
            }
        },
        upsert=True
    )
    bot_cache["mongo_ready"] = True


def _sync_register_user(uid: int):
    _, usr_col = get_collections()
    if usr_col is None or not uid or is_admin_user(uid):
        return
    usr_col.update_one(
        {"_id": uid},
        {"$setOnInsert": {"_id": uid, "joined_at": int(time.time())}},
        upsert=True
    )
    bot_cache["mongo_ready"] = True


async def init_mongo_cache():
    try:
        await asyncio.wait_for(asyncio.to_thread(_sync_load_from_mongo), timeout=3.0)
    except Exception:
        pass


async def persist_config():
    bot_cache["cooldown"] = FIXED_COOLDOWN
    try:
        await asyncio.wait_for(asyncio.to_thread(_sync_save_config), timeout=3.0)
    except Exception:
        pass


async def track_user_async(uid: int):
    if not uid or is_admin_user(uid):
        return
    if uid in known_users_set:
        return
    known_users_set.add(uid)
    try:
        await asyncio.wait_for(asyncio.to_thread(_sync_register_user, uid), timeout=2.5)
    except Exception:
        pass


# ==================== BUTTON PARSER & BUILDER HELPERS ====================
def parse_buttons_text(raw_text: str) -> list[list[dict]]:
    rows = []
    for line in (raw_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        row = []
        for part in line.split("|"):
            part = part.strip()
            if " - " in part:
                label, url = part.rsplit(" - ", 1)
            elif "-" in part and ("http://" in part or "https://" in part or "t.me/" in part):
                idx = part.find("http")
                if idx == -1:
                    idx = part.find("t.me/")
                label = part[:idx].rstrip(" -:")
                url = part[idx:]
            else:
                continue

            label = label.strip()
            url = url.strip()
            if url.startswith("t.me/"):
                url = "https://" + url
            elif url.startswith("@"):
                url = "https://t.me/" + url.lstrip("@")

            if label and url.startswith(("http://", "https://", "tg://")):
                row.append({"text": label, "url": url})
        if row:
            rows.append(row)
    return rows


def build_markup_from_rows(rows: list[list[dict]]) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    kb = []
    for row in rows:
        btn_row = [
            InlineKeyboardButton(b["text"], url=b["url"])
            for b in row
            if b.get("text") and b.get("url")
        ]
        if btn_row:
            kb.append(btn_row)
    return InlineKeyboardMarkup(kb) if kb else None


# ==================== FSUB CHECKER ====================
async def check_user_fsub(client: Client, user_id: int) -> list[dict]:
    if not bot_cache.get("fsub_enabled") or not bot_cache.get("fsub_channels"):
        return []
    missing = []
    for ch in bot_cache["fsub_channels"]:
        chat_id = ch.get("chat_id")
        try:
            member = await client.get_chat_member(chat_id, user_id)
            if member.status in (enums.ChatMemberStatus.BANNED, enums.ChatMemberStatus.LEFT):
                missing.append(ch)
        except UserNotParticipant:
            missing.append(ch)
        except Exception:
            continue
    return missing


def build_fsub_keyboard(missing_channels: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for ch in missing_channels:
        title = ch.get("title") or "Join Channel"
        link = ch.get("invite_link") or MAIN_CHANNEL_URL
        rows.append([InlineKeyboardButton(f"📢 Join {title}", url=link)])
    rows.append([InlineKeyboardButton("✅ Check Joined / Verify", callback_data="user_verify_fsub")])
    return InlineKeyboardMarkup(rows)


async def send_welcome_to_user(client: Client, target_msg: Message, user):
    first_name = re.sub(r"[<>]", "", user.first_name or "Friend")
    uname = f"@{user.username}" if user.username else "No Username"
    tpl = bot_cache.get("welcome_msg") or DEFAULT_WELCOME_MSG
    try:
        rendered = tpl.format(
            name=first_name,
            username=uname,
            id=user.id,
            brand=BRAND_NAME,
            channel=MAIN_CHANNEL
        )
    except Exception:
        rendered = tpl

    markup = build_markup_from_rows(bot_cache.get("welcome_buttons", []))
    photo_ref = bot_cache.get("welcome_photo") or ""

    if photo_ref:
        try:
            await client.send_photo(
                chat_id=target_msg.chat.id,
                photo=photo_ref,
                caption=rendered,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup
            )
            return
        except Exception:
            pass

    await target_msg.reply(
        rendered,
        parse_mode=enums.ParseMode.HTML,
        reply_markup=markup,
        disable_web_page_preview=True
    )


# ==================== DARKFLIX SUDO KEYBOARDS ====================
def sudo_keyboard():
    fsub_badge = "ON 🟢" if bot_cache.get("fsub_enabled") else "OFF 🔴"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👋 Welcome Msg", callback_data="sudo_welcome_menu"),
            InlineKeyboardButton("🔘 Welcome Buttons", callback_data="sudo_wbtn_menu")
        ],
        [
            InlineKeyboardButton("📝 Post + Buttons", callback_data="sudo_post_maker"),
            InlineKeyboardButton("📢 Broadcast", callback_data="sudo_broadcast")
        ],
        [
            InlineKeyboardButton("⚡ Auto-Replies", callback_data="sudo_triggers"),
            InlineKeyboardButton("➕ Add Trigger", callback_data="sudo_add_trigger")
        ],
        [
            InlineKeyboardButton(f"🔒 FSub: {fsub_badge}", callback_data="sudo_fsub_menu"),
            InlineKeyboardButton("👮 Manage Admins", callback_data="sudo_admins_menu")
        ],
        [
            InlineKeyboardButton("📊 DarkFlix Stats", callback_data="sudo_stats"),
            InlineKeyboardButton("⏱️ Cooldown: 30s 🔒", callback_data="sudo_cooldown")
        ],
        [
            InlineKeyboardButton("🗄️ Set DB", callback_data="sudo_set_db"),
            InlineKeyboardButton("🔄 Sync DB", callback_data="sudo_sync")
        ],
        [
            InlineKeyboardButton("❌ Close Panel", callback_data="sudo_close")
        ]
    ])


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
    ])


# ==================== ADMIN COMMANDS & SUDO PANEL ====================
@Client.on_message(filters.private & filters.command("start") & dynamic_admin_filter)
async def admin_start_cmd(client: Client, message: Message):
    t0 = time.perf_counter()
    uid = message.from_user.id
    admin_states.pop(uid, None)
    if not bot_cache["mongo_ready"] and MONGO_URI:
        await init_mongo_cache()
    await send_welcome_to_user(client, message, message.from_user)
    ms = int((time.perf_counter() - t0) * 1000)
    await message.reply(
        f"<blockquote>👑 <b><i>{BRAND_NAME} Admin Panel Active</i></b>\n"
        f"📺 Main Channel: <code>{MAIN_CHANNEL}</code>\n"
        f"⚡ Response Speed: <b>{ms} ms</b>\n\n"
        "✨ Niche buttons se poora bot bina code chhede manage karein:</blockquote>",
        parse_mode=enums.ParseMode.HTML,
        reply_markup=sudo_keyboard()
    )


@Client.on_message(filters.private & filters.command("sudo") & dynamic_admin_filter)
async def open_sudo_panel(client: Client, message: Message):
    t0 = time.perf_counter()
    uid = message.from_user.id
    admin_states.pop(uid, None)
    if not bot_cache["mongo_ready"] and MONGO_URI:
        await init_mongo_cache()
    db_status = "🟢 Connected" if bot_cache["mongo_ready"] else "🟡 Memory (Set DB)"
    ms = int((time.perf_counter() - t0) * 1000)
    text = (
        f"<blockquote>👑 <b><i>{BRAND_NAME} MASTER SUDO PANEL</i></b>\n"
        f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n"
        f"🗄️ DB: <b>{db_status}</b> • 👮 Admins: <b>{len(get_all_admin_ids())}</b>\n"
        f"⏱️ Cooldown: <b>{FIXED_COOLDOWN}s</b> • ⚡ <b>{ms} ms</b></blockquote>"
    )
    await message.reply(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())


@Client.on_callback_query(filters.regex("^sudo_") & dynamic_admin_filter)
async def handle_sudo_callbacks(client: Client, query: CallbackQuery):
    t0 = time.perf_counter()
    uid = query.from_user.id
    data = query.data

    if data == "sudo_home":
        admin_states.pop(uid, None)
        ms = int((time.perf_counter() - t0) * 1000)
        text = (
            f"<blockquote>👑 <b><i>{BRAND_NAME} MASTER SUDO PANEL</i></b>\n"
            f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n"
            f"⏱️ Cooldown: <b>{FIXED_COOLDOWN}s</b> • ⚡ <b>{ms} ms</b></blockquote>"
        )
        await query.message.edit_text(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
        await query.answer()

    # ---------- WELCOME MESSAGE & BANNER EDITOR ----------
    elif data == "sudo_welcome_menu":
        cur_w = bot_cache.get("welcome_msg") or DEFAULT_WELCOME_MSG
        has_photo = "✅ Set" if bot_cache.get("welcome_photo") else "❌ None (Text Only)"
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✏️ Edit Welcome Text", callback_data="sudo_welcome_edit"),
                InlineKeyboardButton("🖼️ Set / Change Banner", callback_data="sudo_welcome_photo")
            ],
            [
                InlineKeyboardButton("🚫 Remove Banner", callback_data="sudo_welcome_photo_rm"),
                InlineKeyboardButton("♻️ Reset Default", callback_data="sudo_welcome_reset")
            ],
            [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
        ])
        await query.message.edit_text(
            f"<blockquote>👋 <b><i>{BRAND_NAME} • WELCOME MESSAGE &amp; BANNER</i></b>\n"
            f"🖼️ Banner Status: <b>{has_photo}</b>\n\n"
            f"<b>Current Text Preview:</b>\n{cur_w}\n\n"
            "💡 Variables: <code>{name}</code>, <code>{username}</code>, <code>{id}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=kb
        )
        await query.answer()

    elif data == "sudo_welcome_edit":
        admin_states[uid] = {"step": "await_welcome_text"}
        await query.message.edit_text(
            f"<blockquote>✏️ <b><i>{BRAND_NAME} • SEND NEW WELCOME MESSAGE</i></b>\n\n"
            "✨ Apna naya pyara sa Welcome Message bhejein (HTML bold/italic/blockquote supported).\n"
            "• <code>{name}</code> = User ka naam\n"
            "• <code>{username}</code> = User ka @username\n"
            "• <code>{id}</code> = User ID\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_welcome_photo":
        admin_states[uid] = {"step": "await_welcome_photo"}
        await query.message.edit_text(
            f"<blockquote>🖼️ <b><i>{BRAND_NAME} • SEND NEW WELCOME BANNER</i></b>\n\n"
            "✨ Nayi photo / banner image yahan send/forward karein (ya direct image URL bhejein).\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_welcome_photo_rm":
        bot_cache["welcome_photo"] = ""
        await persist_config()
        await query.answer("Welcome banner hata diya gaya (Text mode active)!", show_alert=True)
        query.data = "sudo_welcome_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_welcome_reset":
        bot_cache["welcome_msg"] = DEFAULT_WELCOME_MSG
        bot_cache["welcome_photo"] = DEFAULT_WELCOME_PHOTO
        await persist_config()
        await query.answer("Welcome message & banner default par reset ho gaye!", show_alert=True)
        query.data = "sudo_welcome_menu"
        await handle_sudo_callbacks(client, query)

    # ---------- WELCOME BUTTONS MANAGER ----------
    elif data == "sudo_wbtn_menu":
        rows = bot_cache.get("welcome_buttons", [])
        lines = [f"<blockquote>🔘 <b><i>{BRAND_NAME} • WELCOME BUTTONS</i></b>\n"]
        if not rows:
            lines.append("📭 Abhi koi custom button set nahi hai.")
        else:
            for i, r in enumerate(rows, start=1):
                row_txt = " | ".join(f"{b['text']} → {b['url']}" for b in r)
                lines.append(f"<b>Row {i}:</b> <code>{row_txt}</code>")
        lines.append("\n✨ Naye buttons set karne ya purane hatane ke liye niche button dabayein:</blockquote>")

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Set / Replace Buttons", callback_data="sudo_wbtn_set")],
            [InlineKeyboardButton("🗑️ Clear All Buttons", callback_data="sudo_wbtn_clear")],
            [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
        ])
        await query.message.edit_text("\n".join(lines), parse_mode=enums.ParseMode.HTML, reply_markup=kb)
        await query.answer()

    elif data == "sudo_wbtn_set":
        admin_states[uid] = {"step": "await_welcome_buttons"}
        await query.message.edit_text(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • CREATE WELCOME BUTTONS</i></b>\n\n"
            "Har line mein ek row likhein:\n"
            "<code>Button Name - https://t.me/allhty4ku</code>\n\n"
            "Ek hi line mein 2 buttons ke liye <code>|</code> lagayein:\n"
            "<code>📢 Channel - https://t.me/allhty4ku | 💬 Support - https://t.me/DarkVIPown</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_wbtn_clear":
        bot_cache["welcome_buttons"] = []
        await persist_config()
        await query.answer("Saare welcome buttons hata diye gaye!", show_alert=True)
        query.data = "sudo_wbtn_menu"
        await handle_sudo_callbacks(client, query)

    # ---------- POST MAKER + BUTTONS ----------
    elif data == "sudo_post_maker":
        admin_states[uid] = {"step": "await_post_content"}
        await query.message.edit_text(
            f"<blockquote>📝 <b><i>{BRAND_NAME} • POST + BUTTONS CREATOR</i></b>\n\n"
            "1️⃣ Pehle woh post (Text, Photo, Video ya Document) yahan bhejein jiske niche buttons lagane hain.\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    # ---------- FORCE SUBSCRIBE (FSUB) MANAGER ----------
    elif data == "sudo_fsub_menu":
        enabled = bot_cache.get("fsub_enabled", False)
        chs = bot_cache.get("fsub_channels", [])
        lines = [
            f"<blockquote>🔒 <b><i>{BRAND_NAME} • FORCE SUBSCRIBE (FSUB)</i></b>\n",
            f"📡 Status: <b>{'ACTIVE 🟢' if enabled else 'DISABLED 🔴'}</b>\n"
        ]
        buttons = [
            [InlineKeyboardButton(
                "🔴 Turn OFF FSub" if enabled else "🟢 Turn ON FSub",
                callback_data="sudo_fsub_toggle"
            )],
            [InlineKeyboardButton("➕ Add FSub Channel", callback_data="sudo_fsub_add")]
        ]
        if chs:
            for idx, ch in enumerate(chs, start=1):
                lines.append(f"<b>{idx}.</b> {ch.get('title')} (<code>{ch.get('chat_id')}</code>)")
                buttons.append([
                    InlineKeyboardButton(f"🗑️ Remove #{idx}: {ch.get('title')[:18]}", callback_data=f"sudo_fsub_del_{idx - 1}")
                ])
        else:
            lines.append("📭 Abhi koi FSub channel add nahi hai.")
        lines.append("\n⚠️ Note: Bot ko FSub channel mein Admin zaroor banayein.</blockquote>")
        buttons.append([InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")])

        await query.message.edit_text(
            "\n".join(lines),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        await query.answer()

    elif data == "sudo_fsub_toggle":
        bot_cache["fsub_enabled"] = not bot_cache.get("fsub_enabled", False)
        await persist_config()
        await query.answer(
            f"FSub {'ON 🟢' if bot_cache['fsub_enabled'] else 'OFF 🔴'} kar diya gaya!",
            show_alert=True
        )
        query.data = "sudo_fsub_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_fsub_add":
        admin_states[uid] = {"step": "await_fsub_channel"}
        await query.message.edit_text(
            f"<blockquote>➕ <b><i>{BRAND_NAME} • ADD FSUB CHANNEL</i></b>\n\n"
            "Channel ka <code>@username</code> ya numeric ID (jaise <code>-1001234567890</code>) bhejein.\n"
            "<i>Private channel ho toh:</i> <code>-1001234567890 | https://t.me/+InviteLink</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data.startswith("sudo_fsub_del_"):
        idx = int(data.replace("sudo_fsub_del_", ""))
        chs = bot_cache.get("fsub_channels", [])
        if 0 <= idx < len(chs):
            removed = chs.pop(idx)
            await persist_config()
            await query.answer(f"Removed: {removed.get('title')}", show_alert=True)
        query.data = "sudo_fsub_menu"
        await handle_sudo_callbacks(client, query)

    # ---------- MANAGE ADMINS ----------
    elif data == "sudo_admins_menu":
        extra = bot_cache.get("extra_admins", [])
        lines = [
            f"<blockquote>👮 <b><i>{BRAND_NAME} • ADMIN MANAGER</i></b>\n",
            f"👑 Owner ID(s): <code>{', '.join(map(str, BASE_ADMIN_IDS))}</code>"
        ]
        buttons = [
            [InlineKeyboardButton("➕ Add New Admin", callback_data="sudo_admin_add")]
        ]
        if extra:
            for idx, aid in enumerate(extra, start=1):
                lines.append(f"🛡️ Co-Admin #{idx}: <code>{aid}</code>")
                buttons.append([
                    InlineKeyboardButton(f"🗑️ Remove Admin {aid}", callback_data=f"sudo_admin_del_{aid}")
                ])
        else:
            lines.append("📭 Abhi koi extra Co-Admin add nahi hai.")
        lines.append("</blockquote>")
        buttons.append([InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")])

        await query.message.edit_text(
            "\n".join(lines),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        await query.answer()

    elif data == "sudo_admin_add":
        admin_states[uid] = {"step": "await_new_admin_id"}
        await query.message.edit_text(
            f"<blockquote>➕ <b><i>{BRAND_NAME} • ADD CO-ADMIN</i></b>\n\n"
            "Naye admin ki numeric Telegram User ID bhejein (ya unka koi message forward karein).\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data.startswith("sudo_admin_del_"):
        target_id = int(data.replace("sudo_admin_del_", ""))
        if target_id in bot_cache["extra_admins"]:
            bot_cache["extra_admins"].remove(target_id)
            await persist_config()
            await query.answer(f"Admin {target_id} removed!", show_alert=True)
        query.data = "sudo_admins_menu"
        await handle_sudo_callbacks(client, query)

    # ---------- SET DB ----------
    elif data == "sudo_set_db":
        admin_states[uid] = {"step": "await_db_uri"}
        await query.message.edit_text(
            f"<blockquote>🗄️ <b><i>{BRAND_NAME} • SET &amp; CHECK DB URL</i></b>\n\n"
            "✨ Apna MongoDB URL bhejein—agar format mein koi chhoti kami hogi toh bot khud fix karke check karega.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_sync":
        await init_mongo_cache()
        ms = int((time.perf_counter() - t0) * 1000)
        await query.answer(f"{BRAND_NAME} DB Synced in {ms} ms!", show_alert=True)
        query.data = "sudo_stats"
        await handle_sudo_callbacks(client, query)

    # ---------- AUTO-REPLY TRIGGERS ----------
    elif data == "sudo_triggers":
        triggers = bot_cache["triggers"]
        if not triggers:
            await query.message.edit_text(
                f"<blockquote>📭 <b><i>{BRAND_NAME} • Koi Trigger Saved Nahi Hai</i></b>\n\n➕ Naya trigger add karne ke liye 'Add Trigger' dabayein.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=back_keyboard()
            )
            await query.answer()
            return

        lines = [f"<blockquote>⚡ <b><i>{BRAND_NAME} • AUTO-REPLY TRIGGERS</i></b>\n"]
        buttons = []
        for idx, item in enumerate(triggers, start=1):
            kw_preview = ", ".join(item["keywords"][:4])
            msg_count = len(item["messages"])
            lines.append(f"<b>{idx}.</b> <code>{kw_preview}</code> — <i>{msg_count} msg(s)</i>")
            buttons.append([
                InlineKeyboardButton(f"🗑️ Delete #{idx}", callback_data=f"sudo_del_{idx - 1}")
            ])
        lines.append("\n👇 Kisi trigger ko hatane ke liye button dabayein:</blockquote>")
        buttons.append([InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")])

        await query.message.edit_text(
            "\n".join(lines),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        await query.answer()

    elif data.startswith("sudo_del_"):
        idx = int(data.replace("sudo_del_", ""))
        if 0 <= idx < len(bot_cache["triggers"]):
            removed = bot_cache["triggers"].pop(idx)
            await persist_config()
            await query.answer(f"Deleted: {removed['keywords'][0]}", show_alert=True)
        else:
            await query.answer("Invalid trigger", show_alert=True)
        query.data = "sudo_triggers"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_add_trigger":
        admin_states[uid] = {"step": "await_keywords"}
        guide = (
            f"<blockquote>➕ <b><i>{BRAND_NAME} • ADD AUTO-REPLY TRIGGER</i></b>\n\n"
            "1️⃣ Pehle trigger keywords comma (<code>,</code>) se alag karke bhejein.\n"
            "<i>Example:</i> <code>price, rate, plan</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>"
        )
        await query.message.edit_text(guide, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    # ---------- BROADCAST ----------
    elif data == "sudo_broadcast":
        admin_states[uid] = {"step": "await_broadcast_msg"}
        b_text = (
            f"<blockquote>📢 <b><i>{BRAND_NAME} • BROADCAST</i></b>\n\n"
            "1️⃣ Jo message (Text, Photo, Video, File) sabhi users ko bhejna hai, woh abhi send ya forward karein.\n"
            f"👥 Total Users: <b>{len(known_users_set)}</b>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>"
        )
        await query.message.edit_text(b_text, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    # ---------- STATS & COOLDOWN ----------
    elif data == "sudo_stats":
        db_label = "Connected ✅" if bot_cache["mongo_ready"] else "Not Connected ⚠️"
        ms = int((time.perf_counter() - t0) * 1000)
        stats_text = (
            f"<blockquote>📊 <b><i>{BRAND_NAME} LIVE STATISTICS</i></b>\n"
            f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n\n"
            f"🗄️ MongoDB: <b>{db_label}</b>\n"
            f"👥 Total Users: <b>{len(known_users_set)}</b>\n"
            f"👮 Total Admins: <b>{len(get_all_admin_ids())}</b>\n"
            f"🔒 FSub Status: <b>{'ON 🟢' if bot_cache.get('fsub_enabled') else 'OFF 🔴'}</b> ({len(bot_cache.get('fsub_channels', []))} ch)\n"
            f"⚡ Active Triggers: <b>{len(bot_cache['triggers'])}</b>\n"
            f"⏱️ Cooldown Time: <b>{FIXED_COOLDOWN}s</b> (Fixed)\n"
            f"🚀 Panel Speed: <b>{ms} ms</b></blockquote>"
        )
        await query.message.edit_text(stats_text, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    elif data == "sudo_cooldown":
        bot_cache["cooldown"] = FIXED_COOLDOWN
        await query.answer(f"Cooldown fixed at {FIXED_COOLDOWN}s (locked)", show_alert=True)
        query.data = "sudo_stats"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_close":
        admin_states.pop(uid, None)
        await query.message.edit_text(
            f"<blockquote>🔒 <b><i>{BRAND_NAME} Sudo Panel Closed.</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        await query.answer()


@Client.on_message(filters.private & filters.command("cancel") & dynamic_admin_filter)
async def cancel_admin_state(client: Client, message: Message):
    uid = message.from_user.id
    if admin_states.pop(uid, None):
        await message.reply(
            f"<blockquote>🛑 <b><i>{BRAND_NAME} • Action Cancelled.</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )


# ==================== ADMIN WIZARD INPUT HANDLER ====================
@Client.on_message(filters.private & dynamic_admin_filter & ~filters.reply)
async def handle_admin_wizard_inputs(client: Client, message: Message):
    global MONGO_URI, _mongo_client, _config_col, _users_col
    uid = message.from_user.id
    state = admin_states.get(uid)
    if not state:
        return

    step = state.get("step")

    # 1. SET DB URI
    if step == "await_db_uri" and message.text:
        t0 = time.perf_counter()
        raw_input = message.text.strip()
        admin_states.pop(uid, None)
        asyncio.create_task(message.delete())

        checking_msg = await message.reply(
            f"<blockquote>🔍 <b><i>{BRAND_NAME} • DB URL Check Ho Raha Hai...</i></b>\n\n"
            "⚡ Fast ping &amp; format auto-fix chal raha hai...</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

        fixed_uri, fixes = _auto_fix_mongo_uri(raw_input)
        ok, err_detail, ping_ms = await asyncio.to_thread(_test_mongo_connection_sync, fixed_uri)
        total_ms = int((time.perf_counter() - t0) * 1000)
        bot_cache["last_ping_ms"] = ping_ms

        if ok:
            MONGO_URI = fixed_uri
            os.environ["MONGO_URI"] = fixed_uri
            _mongo_client = None
            _config_col = None
            _users_col = None
            try:
                with open(DB_LOCAL_FILE, "w", encoding="utf-8") as f:
                    f.write(fixed_uri)
            except Exception:
                pass

            await init_mongo_cache()
            fix_line = (
                "\n🛠️ <b>Khud Sahi Kiya Gaya:</b> " + ", ".join(fixes)
                if fixes
                else "\n💎 <b>URL Format:</b> Ekdum Shandaar!"
            )
            await checking_msg.edit_text(
                f"<blockquote>💖 <b><i>{BRAND_NAME} • DB Bilkul Sahi &amp; Connected Hai!</i></b>\n\n"
                f"🌸 Aapka database live sync ke saath ready hai!\n"
                f"⚡ Ping: <b>{ping_ms} ms</b> • Total: <b>{total_ms} ms</b>{fix_line}</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )
        else:
            fix_line = (
                "\n🛠️ <b>Auto-Fix Try Kiya:</b> " + ", ".join(fixes)
                if fixes
                else ""
            )
            short_err = re.sub(r"[<>]", "", str(err_detail).splitlines()[0])[:140]
            await checking_msg.edit_text(
                f"<blockquote>💔 <b><i>{BRAND_NAME} • DB URL Sahi Nahi Hai!</i></b>\n\n"
                f"⚠️ Connection fail ho gaya—URL, password, ya Atlas Network Access (<code>0.0.0.0/0</code>) check karein.\n"
                f"⏱️ Check Time: <b>{total_ms} ms</b>{fix_line}\n"
                f"🧾 <b>Wajah:</b> <code>{short_err}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

    # 2. EDIT WELCOME TEXT
    elif step == "await_welcome_text" and message.text:
        raw_html = message.text.html or message.text
        bot_cache["welcome_msg"] = raw_html
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>💖 <b><i>{BRAND_NAME} • Welcome Message Updated!</i></b>\n\n"
            "✨ Ab har naye user ko yahi pyara sa welcome message jayega.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 2b. EDIT WELCOME BANNER PHOTO
    elif step == "await_welcome_photo":
        photo_val = ""
        if message.photo:
            photo_val = message.photo.file_id
        elif message.text and message.text.strip().startswith(("http://", "https://")):
            photo_val = message.text.strip()
        else:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Photo Ya Image URL Bhejein</i></b></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )

        bot_cache["welcome_photo"] = photo_val
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>🖼️ <b><i>{BRAND_NAME} • Welcome Banner Updated!</i></b>\n\n"
            "✨ Ab har <code>/start</code> par aapka naya banner aur welcome text dikhega.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 3. CREATE WELCOME BUTTONS
    elif step == "await_welcome_buttons" and message.text:
        parsed_rows = parse_buttons_text(message.text)
        if not parsed_rows:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Button Format Bhejein</i></b>\n\n"
                "Example: <code>🎬 Join DarkFlix - https://t.me/allhty4ku</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        bot_cache["welcome_buttons"] = parsed_rows
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Welcome Buttons Saved!</i></b>\n\n"
            f"✅ Total Button Rows: <b>{len(parsed_rows)}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 4. POST MAKER STEP 1 -> CONTENT
    elif step == "await_post_content":
        admin_states[uid] = {
            "step": "await_post_buttons",
            "chat_id": message.chat.id,
            "msg_id": message.id
        }
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Ab Is Post Ke Niche Lagane Wale Buttons Bhejein</i></b>\n\n"
            "Format:\n"
            "<code>🎬 Watch / Join - https://t.me/allhty4ku</code>\n"
            "<i>(Ek hi line mein 2 buttons ke liye <code>|</code> use karein)</i>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    # 5. POST MAKER STEP 2 -> BUTTONS & OUTPUT READY POST
    elif step == "await_post_buttons" and message.text:
        parsed_rows = parse_buttons_text(message.text)
        markup = build_markup_from_rows(parsed_rows)
        if not markup:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Button Bhejein</i></b>\n\n"
                "Format: <code>Text - https://link</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        src_chat = state["chat_id"]
        src_msg = state["msg_id"]
        admin_states.pop(uid, None)

        await client.copy_message(
            chat_id=uid,
            from_chat_id=src_chat,
            message_id=src_msg,
            reply_markup=markup
        )
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Post + Buttons Ready!</i></b>\n\n"
            "👆 Upar wali post ko seedha apne channel ya group mein forward kar sakte hain.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 6. ADD FSUB CHANNEL
    elif step == "await_fsub_channel" and message.text:
        raw = message.text.strip()
        custom_link = ""
        if "|" in raw:
            ch_part, custom_link = [p.strip() for p in raw.split("|", 1)]
        else:
            ch_part = raw

        chat_target = int(ch_part) if ch_part.lstrip("-").isdigit() else ch_part
        try:
            chat_info = await client.get_chat(chat_target)
            invite = custom_link or chat_info.invite_link
            if not invite:
                if chat_info.username:
                    invite = f"https://t.me/{chat_info.username}"
                else:
                    invite = await client.export_chat_invite_link(chat_info.id)

            bot_cache["fsub_channels"] = [
                c for c in bot_cache.get("fsub_channels", [])
                if str(c.get("chat_id")) != str(chat_info.id)
            ]
            bot_cache["fsub_channels"].append({
                "chat_id": chat_info.id,
                "title": chat_info.title or str(chat_info.id),
                "invite_link": invite
            })
            bot_cache["fsub_enabled"] = True
            await persist_config()
            admin_states.pop(uid, None)
            safe_title = re.sub(r"[<>]", "", chat_info.title or str(chat_info.id))
            await message.reply(
                f"<blockquote>🔒 <b><i>{BRAND_NAME} • FSub Channel Added &amp; Activated!</i></b>\n\n"
                f"📢 Channel: <b>{safe_title}</b>\n"
                f"🆔 ID: <code>{chat_info.id}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )
        except Exception as e:
            safe_err = re.sub(r"[<>]", "", str(e))
            await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Channel Add Nahi Ho Paya</i></b>\n\n"
                f"Bot ko channel mein Admin banakar dobara try karein.\n"
                f"🧾 <code>{safe_err}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )

    # 7. ADD NEW ADMIN
    elif step == "await_new_admin_id":
        new_id = None
        if message.forward_from:
            new_id = message.forward_from.id
        elif message.text and message.text.strip().isdigit():
            new_id = int(message.text.strip())

        if not new_id:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Admin ID Bhejein</i></b>\n\n"
                "Numeric Telegram User ID bhejein ya user ka message forward karein.</blockquote>",
                parse_mode=enums.ParseMode.HTML
            )

        if new_id in get_all_admin_ids():
            admin_states.pop(uid, None)
            return await message.reply(
                f"<blockquote>ℹ️ <b><i>{BRAND_NAME} • Already Admin</i></b>\n\n"
                f"ID <code>{new_id}</code> pehle se Admin list mein hai.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

        bot_cache["extra_admins"].append(new_id)
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>👮 <b><i>{BRAND_NAME} • New Co-Admin Added!</i></b>\n\n"
            f"🆔 Admin ID: <code>{new_id}</code>\n"
            "✨ Ab yeh bhi <code>/sudo</code> aur user replies manage kar sakte hain.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 8. TRIGGER KEYWORDS
    elif step == "await_keywords" and message.text:
        kws = [k.strip().lower() for k in message.text.split(",") if k.strip()]
        if not kws:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Keyword Bhejein</i></b>\n\n"
                "Kam se kam ek keyword comma (<code>,</code>) ke saath bhejein.</blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        admin_states[uid] = {"step": "await_messages", "keywords": kws}
        await message.reply(
            f"<blockquote>✍️ <b><i>{BRAND_NAME} • Auto-Reply Messages Bhejein</i></b>\n\n"
            "• Ek message ke liye seedha text likhein.\n"
            "• Multiple messages ke liye <code>||</code> se alag karein.\n\n"
            "<i>Example:</i>\n"
            "<code>🎬 Pehla message || 🔥 Doosra message</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    # 9. TRIGGER MESSAGES
    elif step == "await_messages" and message.text:
        raw_msgs = [m.strip() for m in message.text.split("||") if m.strip()]
        if not raw_msgs:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Message Text Bhejein</i></b>\n\n"
                "Kam se kam ek auto-reply message likhein.</blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        formatted_msgs = [
            f"<blockquote>✨ <b><i>{BRAND_NAME} • Auto Reply</i></b>\n\n{m}</blockquote>" if "<blockquote" not in m.lower() else m
            for m in raw_msgs
        ]
        kws = state["keywords"]
        bot_cache["triggers"].append({
            "keywords": kws,
            "messages": formatted_msgs
        })
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Trigger Saved!</i></b>\n\n"
            f"🔑 Keywords: <code>{', '.join(kws)}</code>\n"
            f"💬 Messages Added: <b>{len(formatted_msgs)}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    # 10. BROADCAST STEP 1 -> MESSAGE
    elif step == "await_broadcast_msg":
        admin_states[uid] = {
            "step": "await_broadcast_buttons",
            "chat_id": message.chat.id,
            "msg_id": message.id
        }
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Broadcast Buttons (Optional)</i></b>\n\n"
            "Agar broadcast ke niche buttons lagane hain toh bhejein:\n"
            "<code>🎬 Join DarkFlix - https://t.me/allhty4ku</code>\n\n"
            "⚡ Bina button ke bhejne ke liye <code>skip</code> likh kar bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    # 11. BROADCAST STEP 2 -> SEND WITH/WITHOUT BUTTONS
    elif step == "await_broadcast_buttons" and message.text:
        t0 = time.perf_counter()
        raw_btn = message.text.strip()
        markup = None if raw_btn.lower() == "skip" else build_markup_from_rows(parse_buttons_text(raw_btn))
        src_chat = state["chat_id"]
        src_msg = state["msg_id"]
        admin_states.pop(uid, None)

        users = list(known_users_set)
        if not users:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Koi User Saved Nahi Hai</i></b>\n\n"
                "Abhi broadcast ke liye database/memory mein koi user nahi hai.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

        status_msg = await message.reply(
            f"<blockquote>🚀 <b><i>{BRAND_NAME} • Broadcasting to {len(users)} users...</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        sent_count = 0
        failed_count = 0

        for target_uid in users:
            try:
                await client.copy_message(
                    chat_id=target_uid,
                    from_chat_id=src_chat,
                    message_id=src_msg,
                    reply_markup=markup
                )
                sent_count += 1
                await asyncio.sleep(0.1)
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)
                try:
                    await client.copy_message(
                        chat_id=target_uid,
                        from_chat_id=src_chat,
                        message_id=src_msg,
                        reply_markup=markup
                    )
                    sent_count += 1
                except Exception:
                    failed_count += 1
            except (UserIsBlocked, InputUserDeactivated):
                failed_count += 1
            except Exception:
                failed_count += 1

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        await status_msg.edit_text(
            f"<blockquote>📢 <b><i>{BRAND_NAME} • Broadcast Complete!</i></b>\n\n"
            f"✅ Delivered: <b>{sent_count}</b>\n"
            f"⚠️ Failed/Blocked: <b>{failed_count}</b>\n"
            f"⚡ Time: <b>{elapsed_ms} ms</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )


# ==================== USER FSUB VERIFY CALLBACK ====================
@Client.on_callback_query(filters.regex("^user_verify_fsub$"))
async def verify_user_fsub_cb(client: Client, query: CallbackQuery):
    uid = query.from_user.id
    missing = await check_user_fsub(client, uid)
    if missing:
        await query.answer("❌ Pehle upar diye gaye saare channels join karein!", show_alert=True)
        return
    await query.answer("✅ Verified! Welcome to DarkFlix!", show_alert=False)
    try:
        await query.message.delete()
    except Exception:
        pass
    await send_welcome_to_user(client, query.message, query.from_user)


# ==================== USER MESSAGES, /START, FSUB & TRIGGERS ====================
@Client.on_message(filters.private & ~dynamic_admin_filter & ~filters.command(["sudo", "cancel"]))
async def forward_to_admin(client: Client, message: Message):
    t0 = time.perf_counter()
    if not bot_cache["mongo_ready"] and MONGO_URI:
        asyncio.create_task(init_mongo_cache())

    user_id = message.from_user.id
    user_name = re.sub(r"[<>]", "", message.from_user.first_name or "User")
    username = f"@{message.from_user.username}" if message.from_user.username else "No Username"
    asyncio.create_task(track_user_async(user_id))

    missing_fsub = await check_user_fsub(client, user_id)
    if missing_fsub:
        await message.reply(
            f"<blockquote>🔒 <b><i>{BRAND_NAME} • Channel Join Required</i></b>\n\n"
            f"👋 Hello <b>{user_name}</b>, bot use karne ke liye pehle hamare official channel(s) join karein aur niche <b>Verify</b> dabayein:</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=build_fsub_keyboard(missing_fsub)
        )
        return

    if message.text and message.text.strip().startswith("/start"):
        await send_welcome_to_user(client, message, message.from_user)
        for adm_id in get_all_admin_ids():
            try:
                start_alert = await client.send_message(
                    adm_id,
                    f"<blockquote>🚀 <b><i>{BRAND_NAME} • User Started Bot</i></b>\n"
                    f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n\n"
                    f"👤 Name: <b>{user_name}</b>\n"
                    f"🔗 Username: <code>{username}</code>\n"
                    f"🆔 User ID: <code>{user_id}</code></blockquote>",
                    parse_mode=enums.ParseMode.HTML
                )
                message_memory[start_alert.id] = user_id
            except Exception:
                pass
        return

    if message.text and not message.text.startswith("/"):
        text_lower = message.text.lower().strip()
        for item in bot_cache["triggers"]:
            if any(kw in text_lower for kw in item["keywords"]):
                for msg_text in item["messages"]:
                    await message.reply(msg_text, parse_mode=enums.ParseMode.HTML)
                return

    try:
        for adm_id in get_all_admin_ids():
            try:
                fwd = await message.forward(adm_id)
                message_memory[fwd.id] = user_id
            except Exception:
                pass

        current_time = time.time()
        if current_time - user_cooldowns.get(user_id, 0) >= FIXED_COOLDOWN:
            ms = int((time.perf_counter() - t0) * 1000)
            await message.reply(
                f"<blockquote>✨ <b><i>{BRAND_NAME} • Owner Will Reply Soon</i></b>.. 💎\n"
                f"📺 <code>{MAIN_CHANNEL}</code> • ⚡ <b>{ms} ms</b></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
            user_cooldowns[user_id] = current_time

        if len(message_memory) > MAX_MEMORY_LIMIT:
            for key in list(message_memory.keys())[:60]:
                del message_memory[key]
        if len(user_cooldowns) > MAX_MEMORY_LIMIT:
            for key in list(user_cooldowns.keys())[:60]:
                del user_cooldowns[key]

    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} Error</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )


@Client.on_message(filters.private & dynamic_admin_filter & filters.reply)
async def reply_to_user(client: Client, message: Message):
    t0 = time.perf_counter()
    replied_msg = message.reply_to_message
    if not replied_msg:
        return await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Reply Required</i></b>\n\n"
            "Kisi user ke message par reply karke message bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    user_id = message_memory.get(replied_msg.id)
    if not user_id and replied_msg.forward_from:
        user_id = replied_msg.forward_from.id
    if not user_id:
        return await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} • User ID Not Detected</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    try:
        await message.copy(user_id)
        ms = int((time.perf_counter() - t0) * 1000)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Delivered in {ms} ms</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Error Sending to User</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
