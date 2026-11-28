import asyncio
import os
import re
import time
from urllib.parse import quote_plus, urlsplit, urlunsplit
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated, UserNotParticipant
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup
from pyrogram.types import InlineKeyboardButton as _PyroButton
from pymongo import MongoClient
from config import ADMIN, API_ID, API_HASH

# ==================== BUTTON COLORS (Bot API 9.4+) ====================
# Telegram sirf 3 colors deta hai: "danger" (red), "success" (green), "primary" (blue).
# Style na ho ya None ho to default (normal/transparent look) dikhta hai.
# Normal Pyrogram 'style' support nahi karta -> tab button bina color ke chalega (error nahi aayega).
BUTTON_COLORS_ENABLED = True

_DANGER_WORDS = ("delete", "remove", "clear", "stop", "turn off", "reset", "close", "🗑", "⏹")
_SUCCESS_WORDS = ("start clone", "turn on", "verify", "add", "save", "set", "▶️")


def _auto_button_style(text: str, callback_data, url) -> str | None:
    t = (text or "").lower()
    if "back" in t:
        return None  # transparent / default
    if any(w in t for w in _DANGER_WORDS):
        return "danger"  # red
    if any(w in t for w in _SUCCESS_WORDS):
        return "success"  # green
    if url or str(callback_data or "").startswith("sudo_"):
        return "primary"  # blue
    return None


def InlineKeyboardButton(text, *args, style="auto", **kwargs):
    """Drop-in button: style="auto" (default) | "primary" | "success" | "danger" | None (transparent)."""
    if style == "auto":
        style = _auto_button_style(text, kwargs.get("callback_data"), kwargs.get("url"))
    if BUTTON_COLORS_ENABLED and style:
        try:
            return _PyroButton(text, *args, style=style, **kwargs)
        except TypeError:
            pass  # library 'style' support nahi karti -> plain button
    return _PyroButton(text, *args, **kwargs)

# ==================== DARKFLIX BRANDING & CONFIG ====================
BRAND_NAME = "DarkFlix"
MAIN_CHANNEL = "@allhty4ku"
MAIN_CHANNEL_URL = "https://t.me/allhty4ku"
FIXED_COOLDOWN = 5  # Fixed 5 seconds cooldown

MONGO_URI = os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI") or ""
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "darkflix_contact_bot")
DB_LOCAL_FILE = "db_uri.txt"

# Plugins config (main bot ka config yaad rakhta hai, clones wahi use karte hain)
PLUGINS_CFG = dict(root="Plugins")
_clones_boot_done = False


def _remember_plugins(client: Client):
    global PLUGINS_CFG
    cfg = getattr(client, "plugins", None)
    if cfg:
        PLUGINS_CFG = cfg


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

# Runtime memory dictionaries & clone registry
user_cooldowns = {}
message_memory = {}
admin_states = {}
known_users_set = set()
active_clone_clients: dict[str, Client] = {}
clone_owners_by_bot_id: dict[int, int] = {}
MAX_MEMORY_LIMIT = 300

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
    "fsub_channels": [],
    "clones": [],
    "log_channel": None,
    "mongo_ready": False
}


def get_all_admin_ids(client: Client | None = None) -> list[int]:
    merged = list(BASE_ADMIN_IDS)
    for uid in bot_cache.get("extra_admins", []):
        if uid not in merged:
            merged.append(uid)
    if client is not None:
        me = getattr(client, "me", None)
        if me and me.id in clone_owners_by_bot_id:
            owner_id = clone_owners_by_bot_id[me.id]
            if owner_id and owner_id not in merged:
                merged.append(owner_id)
        else:
            for item in bot_cache.get("clones", []):
                tok = (item.get("bot_token") or "").strip()
                if tok and active_clone_clients.get(tok) is client and item.get("owner_id"):
                    oid = int(item["owner_id"])
                    if oid not in merged:
                        merged.append(oid)
                    break
    return merged


def is_admin_user(uid: int, client: Client | None = None) -> bool:
    return bool(uid and uid in get_all_admin_ids(client))


# FIX: pyrogram filter signature = (filter, client, message)
dynamic_admin_filter = filters.create(
    lambda _, c, m: bool(m.from_user and m.from_user.id in get_all_admin_ids(c))
)

_mongo_client = None
_config_col = None
_users_col = None


def _user_link_html(user) -> str:
    if not user:
        return "<b>Unknown User</b>"
    safe_name = re.sub(r"[<>]", "", user.first_name or "User")
    uname = f" (@{user.username})" if user.username else ""
    return f'<a href="tg://user?id={user.id}"><b>{safe_name}</b></a>{uname}'


def _bot_source_label(client: Client) -> str:
    me = getattr(client, "me", None)
    if me and me.id in clone_owners_by_bot_id:
        uname = f"@{me.username}" if me.username else (me.first_name or "Clone")
        return f"Clone ({uname} • Owner: <code>{clone_owners_by_bot_id[me.id]}</code>)"
    for item in bot_cache.get("clones", []):
        tok = (item.get("bot_token") or "").strip()
        if tok and active_clone_clients.get(tok) is client:
            uname = item.get("bot_username") or item.get("bot_name") or "Clone"
            return f"Clone ({uname} • Owner: <code>{item.get('owner_id')}</code>)"
    return "Main Bot"


def _resolve_log_target():
    log_ch = bot_cache.get("log_channel")
    if not log_ch:
        return None
    s = str(log_ch).strip()
    if not s:
        return None
    return int(s) if s.lstrip("-").isdigit() else s


async def send_to_log_channel(client: Client, html_text: str):
    target = _resolve_log_target()
    if not target:
        return
    try:
        await client.send_message(
            chat_id=target,
            text=html_text,
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True
        )
    except Exception as e:
        print(f"[Log Channel Error]: {e}")


async def log_outgoing_to_user(
    client: Client,
    target_user_id: int,
    event_name: str,
    detail_text: str,
    source_msg: Message | None = None
):
    target = _resolve_log_target()
    if not target:
        return
    try:
        safe_event = re.sub(r"[<>]", "", event_name)
        safe_detail = re.sub(r"[<>]", "", detail_text)[:600]
        src_bot = _bot_source_label(client)
        await client.send_message(
            chat_id=target,
            text=(
                f"<blockquote>📤 <b><i>{BRAND_NAME} • OUTGOING USER LOG</i></b>\n"
                f"🤖 Via: <b>{src_bot}</b>\n"
                f"📌 Action: <b>{safe_event}</b>\n"
                f"👤 User ID: <code>{target_user_id}</code>\n"
                f"💬 Sent Info: <code>{safe_detail}</code></blockquote>"
            ),
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True
        )
        if source_msg is not None:
            await source_msg.copy(target)
    except Exception as e:
        print(f"[Outgoing Log Error]: {e}")


# ==================== DB URI AUTO-FIX & CONNECTION CHECK ====================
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


def _test_mongo_connection_sync(uri: str) -> tuple[bool, str]:
    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=2200,
        connectTimeoutMS=2200,
        socketTimeoutMS=2500
    )
    try:
        client.admin.command("ping")
        return True, "OK"
    except Exception as e:
        return False, str(e)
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
            "fsub_channels": [],
            "clones": [],
            "log_channel": None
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
    bot_cache["clones"] = doc.get("clones") or []
    bot_cache["log_channel"] = doc.get("log_channel")
    bot_cache["mongo_ready"] = True

    for c in bot_cache["clones"]:
        bid = c.get("bot_id")
        oid = c.get("owner_id")
        if bid and oid:
            clone_owners_by_bot_id[int(bid)] = int(oid)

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
                "fsub_channels": bot_cache["fsub_channels"],
                "clones": bot_cache.get("clones", []),
                "log_channel": bot_cache.get("log_channel")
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
            await log_outgoing_to_user(client, user.id, "Welcome Banner + Msg", rendered)
            return
        except Exception:
            pass

    await target_msg.reply(
        rendered,
        parse_mode=enums.ParseMode.HTML,
        reply_markup=markup,
        disable_web_page_preview=True
    )
    await log_outgoing_to_user(client, user.id, "Welcome Msg", rendered)


# ==================== DARKFLIX SUDO KEYBOARDS ====================
def sudo_keyboard():
    fsub_badge = "ON 🟢" if bot_cache.get("fsub_enabled") else "OFF 🔴"
    clone_cnt = len(bot_cache.get("clones", []))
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
            InlineKeyboardButton(f"🤖 Manage Clones ({clone_cnt})", callback_data="sudo_clones_menu"),
            InlineKeyboardButton("🧾 Log Channel", callback_data="sudo_log_menu")
        ],
        [
            InlineKeyboardButton("📊 DarkFlix Stats", callback_data="sudo_stats"),
            InlineKeyboardButton(f"⏱️ Cooldown: {FIXED_COOLDOWN}s 🔒", callback_data="sudo_cooldown")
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


# ==================== STRICT COMMANDS & SUDO PANEL ====================
@Client.on_message(filters.private & filters.command("start"), group=-1)
async def strict_start_cmd(client: Client, message: Message):
    global _clones_boot_done
    user = message.from_user
    if not user:
        return
    _remember_plugins(client)
    if not _clones_boot_done:
        _clones_boot_done = True
        asyncio.create_task(auto_start_saved_clones())
    admin_states.pop(user.id, None)
    if not bot_cache["mongo_ready"] and MONGO_URI:
        asyncio.create_task(init_mongo_cache())
    if not is_admin_user(user.id, client):
        asyncio.create_task(track_user_async(user.id))
        missing_fsub = await check_user_fsub(client, user.id)
        if missing_fsub:
            safe_name = re.sub(r"[<>]", "", user.first_name or "User")
            fsub_txt = f"Hello {safe_name}, channel join required before using bot."
            await message.reply(
                f"<blockquote>🔒 <b><i>{BRAND_NAME} • Channel Join Required</i></b>\n\n"
                f"👋 Hello <b>{safe_name}</b>, bot use karne ke liye pehle hamare official channel(s) join karein aur niche <b>Verify</b> dabayein:</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=build_fsub_keyboard(missing_fsub)
            )
            await log_outgoing_to_user(client, user.id, "FSub Prompt", fsub_txt)
            message.stop_propagation()
            return
    await send_welcome_to_user(client, message, user)
    message.stop_propagation()


@Client.on_message(filters.private & filters.command("sudo") & dynamic_admin_filter, group=-1)
async def strict_sudo_cmd(client: Client, message: Message):
    uid = message.from_user.id
    admin_states.pop(uid, None)
    if not bot_cache["mongo_ready"] and MONGO_URI:
        await init_mongo_cache()
    db_status = "🟢 Connected" if bot_cache["mongo_ready"] else "🟡 Memory (Set DB)"
    text = (
        f"<blockquote>👑 <b><i>{BRAND_NAME} MASTER SUDO PANEL</i></b>\n"
        f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n"
        f"🗄️ DB: <b>{db_status}</b> • 👮 Admins: <b>{len(get_all_admin_ids(client))}</b>\n"
        f"🤖 Clones: <b>{len(active_clone_clients)}/{len(bot_cache.get('clones', []))}</b> • ⏱️ Cooldown: <b>{FIXED_COOLDOWN}s</b></blockquote>"
    )
    await message.reply(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
    message.stop_propagation()


@Client.on_message(filters.private & filters.command("clone"), group=-1)
async def user_clone_cmd(client: Client, message: Message):
    global _clones_boot_done
    user = message.from_user
    if not user:
        return
    _remember_plugins(client)
    if not _clones_boot_done:
        _clones_boot_done = True
        asyncio.create_task(auto_start_saved_clones())
    admin_states[user.id] = {"step": "await_clone_token"}
    await message.reply(
        f"<blockquote>🤖 <b><i>{BRAND_NAME} • BOT CLONING</i></b>\n\n"
        "✨ Apna naya Bot Token (@BotFather se mila hua) yahan bhejein.\n"
        "• Clone start hote hi aapko bhi <code>/sudo</code> ka access mil jayega.\n"
        "• Saari clone &amp; user activity Log Channel mein record hogi.\n\n"
        "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
        parse_mode=enums.ParseMode.HTML
    )
    await send_to_log_channel(
        client,
        f"<blockquote>🤖 <b><i>{BRAND_NAME} • CLONE REQUEST STARTED</i></b>\n"
        f"👤 User: {_user_link_html(user)} (<code>{user.id}</code>)\n"
        f"📌 Waiting for Bot Token...</blockquote>"
    )
    message.stop_propagation()


@Client.on_callback_query(filters.regex("^sudo_") & dynamic_admin_filter)
async def handle_sudo_callbacks(client: Client, query: CallbackQuery):
    uid = query.from_user.id
    data = query.data

    if data == "sudo_home":
        admin_states.pop(uid, None)
        text = (
            f"<blockquote>👑 <b><i>{BRAND_NAME} MASTER SUDO PANEL</i></b>\n"
            f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n"
            f"⏱️ Cooldown: <b>{FIXED_COOLDOWN}s</b> (Locked)</blockquote>"
        )
        await query.message.edit_text(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
        await query.answer()

    elif data == "sudo_clones_menu":
        clones = bot_cache.get("clones", [])
        if not clones:
            await query.message.edit_text(
                f"<blockquote>🤖 <b><i>{BRAND_NAME} • CLONE BOT MANAGER</i></b>\n\n"
                "📭 Abhi kisi user ka clone bot saved nahi hai.\n"
                "Users <code>/clone</code> bhej kar apna clone bot start kar sakte hain.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=back_keyboard()
            )
            await query.answer()
            return

        lines = [f"<blockquote>🤖 <b><i>{BRAND_NAME} • ALL USER CLONE BOTS ({len(clones)})</i></b>\n"]
        buttons = []
        for idx, c in enumerate(clones):
            tok = (c.get("bot_token") or "").strip()
            is_run = tok in active_clone_clients
            status_ico = "🟢 Running" if is_run else "🔴 Stopped"
            b_name = re.sub(r"[<>]", "", c.get("bot_name") or "Clone")
            b_uname = c.get("bot_username") or "No Username"
            owner_id = c.get("owner_id") or "Unknown"
            lines.append(
                f"<b>{idx + 1}.</b> <b>{b_name}</b> ({b_uname}) — <b>{status_ico}</b>\n"
                f"   🆔 Bot: <code>{c.get('bot_id')}</code> • 👤 Owner: <code>{owner_id}</code>"
            )
            buttons.append([
                InlineKeyboardButton(
                    "⏹️ Stop Clone" if is_run else "▶️ Start Clone",
                    callback_data=f"sudo_clone_toggle_{idx}"
                ),
                InlineKeyboardButton(
                    "🗑️ Delete",
                    callback_data=f"sudo_clone_del_{idx}"
                )
            ])
        lines.append("</blockquote>")
        buttons.append([InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")])

        await query.message.edit_text(
            "\n".join(lines),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        await query.answer()

    elif data.startswith("sudo_clone_toggle_"):
        idx = int(data.replace("sudo_clone_toggle_", ""))
        clones = bot_cache.get("clones", [])
        if 0 <= idx < len(clones):
            item = clones[idx]
            tok = (item.get("bot_token") or "").strip()
            bot_label = item.get("bot_username") or item.get("bot_name") or "Clone"
            if tok in active_clone_clients:
                await stop_single_clone(tok)
                await send_to_log_channel(
                    client,
                    f"<blockquote>⏹️ <b><i>{BRAND_NAME} • CLONE STOPPED BY SUDO</i></b>\n"
                    f"🤖 Clone: <b>{re.sub(r'[<>]', '', bot_label)}</b> (<code>{item.get('bot_id')}</code>)\n"
                    f"👤 Owner: <code>{item.get('owner_id')}</code>\n"
                    f"👮 Stopped By: <code>{uid}</code></blockquote>"
                )
                await query.answer("Clone stopped!", show_alert=True)
            else:
                ok, _, st = await start_single_clone(tok)
                await send_to_log_channel(
                    client,
                    f"<blockquote>▶️ <b><i>{BRAND_NAME} • CLONE STARTED BY SUDO</i></b>\n"
                    f"🤖 Clone: <b>{re.sub(r'[<>]', '', bot_label)}</b> ({st})\n"
                    f"👤 Owner: <code>{item.get('owner_id')}</code>\n"
                    f"👮 Started By: <code>{uid}</code></blockquote>"
                )
                await query.answer("Clone started!" if ok else f"Failed: {st}", show_alert=True)
        query.data = "sudo_clones_menu"
        await handle_sudo_callbacks(client, query)

    elif data.startswith("sudo_clone_del_"):
        idx = int(data.replace("sudo_clone_del_", ""))
        clones = bot_cache.get("clones", [])
        if 0 <= idx < len(clones):
            removed = clones.pop(idx)
            tok = (removed.get("bot_token") or "").strip()
            await stop_single_clone(tok)
            if removed.get("bot_id"):
                clone_owners_by_bot_id.pop(int(removed["bot_id"]), None)
            await persist_config()
            await send_to_log_channel(
                client,
                f"<blockquote>🗑️ <b><i>{BRAND_NAME} • CLONE DELETED BY SUDO</i></b>\n"
                f"🤖 Clone: <b>{re.sub(r'[<>]', '', removed.get('bot_name') or 'Clone')}</b> ({removed.get('bot_username')})\n"
                f"👤 Owner: <code>{removed.get('owner_id')}</code>\n"
                f"👮 Deleted By: <code>{uid}</code></blockquote>"
            )
            await query.answer("Clone deleted!", show_alert=True)
        query.data = "sudo_clones_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_log_menu":
        cur_log = bot_cache.get("log_channel") or "Not Set"
        admin_states[uid] = {"step": "await_log_channel"}
        await query.message.edit_text(
            f"<blockquote>🧾 <b><i>{BRAND_NAME} • LOG CHANNEL SETTINGS</i></b>\n\n"
            f"📌 Current Log Channel: <code>{cur_log}</code>\n\n"
            "Naye Log Channel ki numeric ID (jaise <code>-1001234567890</code>) ya <code>@username</code> bhejein.\n"
            "Hataane ke liye <code>off</code> bhejein.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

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
        await query.answer(f"{BRAND_NAME} DB Synced!", show_alert=True)
        query.data = "sudo_stats"
        await handle_sudo_callbacks(client, query)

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

    elif data == "sudo_stats":
        db_label = "Connected ✅" if bot_cache["mongo_ready"] else "Not Connected ⚠️"
        log_label = str(bot_cache.get("log_channel") or "Not Set")
        stats_text = (
            f"<blockquote>📊 <b><i>{BRAND_NAME} LIVE STATISTICS</i></b>\n"
            f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n\n"
            f"🗄️ MongoDB: <b>{db_label}</b>\n"
            f"🧾 Log Channel: <code>{log_label}</code>\n"
            f"👥 Total Users: <b>{len(known_users_set)}</b>\n"
            f"👮 Total Admins: <b>{len(get_all_admin_ids(client))}</b>\n"
            f"🤖 Active Clones: <b>{len(active_clone_clients)}/{len(bot_cache.get('clones', []))}</b>\n"
            f"🔒 FSub Status: <b>{'ON 🟢' if bot_cache.get('fsub_enabled') else 'OFF 🔴'}</b> ({len(bot_cache.get('fsub_channels', []))} ch)\n"
            f"⚡ Active Triggers: <b>{len(bot_cache['triggers'])}</b>\n"
            f"⏱️ Cooldown Time: <b>{FIXED_COOLDOWN}s</b> (Fixed)</blockquote>"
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


@Client.on_message(filters.private & filters.command("cancel"), group=-1)
async def cancel_admin_state(client: Client, message: Message):
    uid = message.from_user.id
    if admin_states.pop(uid, None):
        await message.reply(
            f"<blockquote>🛑 <b><i>{BRAND_NAME} • Action Cancelled.</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard() if is_admin_user(uid, client) else None
        )
        message.stop_propagation()


# ==================== CLONE TOKEN INPUT HANDLER ====================
@Client.on_message(
    filters.private
    & ~filters.reply
    & filters.create(lambda _, __, m: bool(m.from_user and admin_states.get(m.from_user.id, {}).get("step") == "await_clone_token")),
    group=-1
)
async def handle_clone_token_input(client: Client, message: Message):
    user = message.from_user
    uid = user.id
    admin_states.pop(uid, None)
    token = (message.text or "").strip()
    try:
        await message.delete()
    except Exception:
        pass

    if not token or ":" not in token:
        await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Invalid Bot Token</i></b>\n\n"
            "Sahi Bot Token bhejein (jaise <code>123456789:AAH...</code>).</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard() if is_admin_user(uid, client) else None
        )
        message.stop_propagation()
        return

    ok, info, status_txt = await start_single_clone(token)
    if not ok:
        safe_err = re.sub(r"[<>]", "", status_txt)[:160]
        await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} • Clone Start Nahi Hua</i></b>\n\n"
            f"🧾 <code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard() if is_admin_user(uid, client) else None
        )
        await send_to_log_channel(
            client,
            f"<blockquote>❌ <b><i>{BRAND_NAME} • CLONE START FAILED</i></b>\n"
            f"👤 User: {_user_link_html(user)} (<code>{uid}</code>)\n"
            f"🧾 Reason: <code>{safe_err}</code></blockquote>"
        )
        message.stop_propagation()
        return

    if info.get("bot_id"):
        clone_owners_by_bot_id[int(info["bot_id"])] = uid

    clones = bot_cache.get("clones", [])
    existing_idx = next((i for i, c in enumerate(clones) if c.get("bot_token") == token), None)
    record = {
        "bot_token": token,
        "bot_id": info["bot_id"],
        "bot_username": info["bot_username"],
        "bot_name": info["bot_name"],
        "owner_id": uid,
        "created_at": int(time.time())
    }
    if existing_idx is not None:
        clones[existing_idx] = record
    else:
        clones.append(record)
    bot_cache["clones"] = clones
    await persist_config()

    safe_bot_name = re.sub(r"[<>]", "", info["bot_name"])
    await send_to_log_channel(
        client,
        f"<blockquote>🤖 <b><i>{BRAND_NAME} • NEW CLONE BOT A-TO-Z LOG</i></b>\n"
        f"📌 Status: <b>{status_txt}</b>\n"
        f"🤖 Bot Name: <b>{safe_bot_name}</b>\n"
        f"🔗 Bot Username: <code>{info['bot_username']}</code>\n"
        f"🆔 Bot ID: <code>{info['bot_id']}</code>\n"
        f"🔑 Bot Token: <code>{token}</code>\n"
        f"👤 Clone Creator: {_user_link_html(user)}\n"
        f"🆔 Creator ID: <code>{uid}</code>\n"
        f"👮 Sudo Access: <b>Enabled for Creator &amp; Admins</b></blockquote>"
    )

    await message.reply(
        f"<blockquote>✅ <b><i>{BRAND_NAME} • Clone Bot Ready!</i></b>\n\n"
        f"🤖 Bot: <b>{safe_bot_name}</b> ({info['bot_username']})\n"
        f"🆔 Bot ID: <code>{info['bot_id']}</code>\n"
        f"👑 Ab aapke clone bot mein <code>/sudo</code> active hai!</blockquote>",
        parse_mode=enums.ParseMode.HTML,
        reply_markup=sudo_keyboard() if is_admin_user(uid, client) else None
    )
    message.stop_propagation()


# ==================== ADMIN WIZARD INPUT HANDLER ====================
@Client.on_message(filters.private & dynamic_admin_filter & ~filters.reply)
async def handle_admin_wizard_inputs(client: Client, message: Message):
    global MONGO_URI, _mongo_client, _config_col, _users_col
    uid = message.from_user.id
    state = admin_states.get(uid)
    if not state:
        return

    step = state.get("step")
    if step == "await_clone_token":
        return

    if step == "await_log_channel" and message.text:
        raw_log = message.text.strip()
        admin_states.pop(uid, None)
        if raw_log.lower() in ("off", "none", "disable", "remove"):
            bot_cache["log_channel"] = None
            await persist_config()
            return await message.reply(
                f"<blockquote>🔕 <b><i>{BRAND_NAME} • Log Channel Disabled</i></b></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )
        target = int(raw_log) if raw_log.lstrip("-").isdigit() else raw_log
        try:
            chat_info = await client.get_chat(target)
            bot_cache["log_channel"] = chat_info.id
            await persist_config()
            safe_title = re.sub(r"[<>]", "", chat_info.title or str(chat_info.id))
            await message.reply(
                f"<blockquote>✅ <b><i>{BRAND_NAME} • Log Channel Set!</i></b>\n\n"
                f"📢 Channel: <b>{safe_title}</b>\n"
                f"🆔 ID: <code>{chat_info.id}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )
            await send_to_log_channel(
                client,
                f"<blockquote>🧾 <b><i>{BRAND_NAME} • Log Channel Connected</i></b>\n"
                f"📢 Channel: <b>{safe_title}</b> (<code>{chat_info.id}</code>)</blockquote>"
            )
        except Exception as e:
            safe_err = re.sub(r"[<>]", "", str(e))
            await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Log Channel Set Nahi Hua</i></b>\n"
                "Bot ko channel mein Admin banayein.\n"
                f"🧾 <code>{safe_err}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

    elif step == "await_db_uri" and message.text:
        raw_input = message.text.strip()
        admin_states.pop(uid, None)
        asyncio.create_task(message.delete())

        checking_msg = await message.reply(
            f"<blockquote>🔍 <b><i>{BRAND_NAME} • DB URL Check Ho Raha Hai...</i></b>\n\n"
            "✨ Format check &amp; connection verify ho raha hai...</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

        fixed_uri, fixes = _auto_fix_mongo_uri(raw_input)
        ok, err_detail = await asyncio.to_thread(_test_mongo_connection_sync, fixed_uri)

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
                f"🌸 Aapka database live sync ke saath ready hai!{fix_line}</blockquote>",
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
                f"⚠️ Connection fail ho gaya—URL, password, ya Atlas Network Access (<code>0.0.0.0/0</code>) check karein.{fix_line}\n"
                f"🧾 <b>Wajah:</b> <code>{short_err}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

    elif step == "await_welcome_text" and message.text:
        raw_html = message.text.html or message.text
        bot_cache["welcome_msg"] = raw_html
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>💖 <b><i>{BRAND_NAME} • Welcome Message Updated!</i></b>\n\n"
            "✨ Ab har <code>/start</code> par yahi pyara sa welcome message jayega.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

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

        if new_id in get_all_admin_ids(client):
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

    elif step == "await_broadcast_buttons" and message.text:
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

        await status_msg.edit_text(
            f"<blockquote>📢 <b><i>{BRAND_NAME} • Broadcast Complete!</i></b>\n\n"
            f"✅ Delivered: <b>{sent_count}</b>\n"
            f"⚠️ Failed/Blocked: <b>{failed_count}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )
        await send_to_log_channel(
            client,
            f"<blockquote>📢 <b><i>{BRAND_NAME} • BROADCAST SUMMARY</i></b>\n"
            f"🤖 Via: <b>{_bot_source_label(client)}</b>\n"
            f"✅ Delivered: <b>{sent_count}</b> • ⚠️ Failed: <b>{failed_count}</b></blockquote>"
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


# ==================== TRIGGER & USER FORWARDING HELPER ====================
async def forward_message_to_admins(client: Client, message: Message, user_id: int, matched_kw: str | None = None):
    user = message.from_user
    safe_name = re.sub(r"[<>]", "", (user.first_name if user else "User") or "User")
    uname_html = f'<a href="https://t.me/{user.username}">@{user.username}</a>' if (user and user.username) else "No Username"
    preview_txt = re.sub(r"[<>]", "", (message.text or message.caption or "[Media/File]"))[:500]
    src_bot = _bot_source_label(client)
    bot_id = getattr(getattr(client, "me", None), "id", 0)

    for adm_id in get_all_admin_ids(client):
        try:
            header_txt = (
                f"<blockquote>⚡ <b><i>{BRAND_NAME} • Trigger Matched</i></b>\n"
                f"🤖 Bot: <b>{src_bot}</b>\n"
                f"🔑 Keyword: <code>{re.sub(r'[<>]', '', matched_kw)}</code>\n"
                f"👤 User: <a href=\"tg://user?id={user_id}\"><b>{safe_name}</b></a> • {uname_html}\n"
                f"🆔 User ID: <code>{user_id}</code>\n"
                f"💬 Message: <code>{preview_txt}</code></blockquote>"
                if matched_kw
                else (
                    f"<blockquote>💬 <b><i>{BRAND_NAME} • User Message</i></b>\n"
                    f"🤖 Bot: <b>{src_bot}</b>\n"
                    f"👤 User: <a href=\"tg://user?id={user_id}\"><b>{safe_name}</b></a> • {uname_html}\n"
                    f"🆔 User ID: <code>{user_id}</code></blockquote>"
                )
            )
            info_msg = await client.send_message(
                adm_id,
                header_txt,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True
            )
            message_memory[(bot_id, adm_id, info_msg.id)] = user_id

            try:
                fwd = await message.forward(adm_id)
                message_memory[(bot_id, adm_id, fwd.id)] = user_id
            except Exception:
                copied = await message.copy(adm_id)
                message_memory[(bot_id, adm_id, copied.id)] = user_id
        except Exception as e:
            print(f"[Trigger Forward Error -> {adm_id}]: {e}")

    if matched_kw:
        await send_to_log_channel(
            client,
            f"<blockquote>⚡ <b><i>{BRAND_NAME} • TRIGGER EVENT LOG</i></b>\n"
            f"🤖 Bot: <b>{src_bot}</b>\n"
            f"🔑 Keyword: <code>{re.sub(r'[<>]', '', matched_kw)}</code>\n"
            f"👤 User: {_user_link_html(user)} (<code>{user_id}</code>)\n"
            f"💬 Incoming: <code>{preview_txt}</code></blockquote>"
        )


# ==================== STRICT USER MESSAGES, FSUB & TRIGGERS ====================
@Client.on_message(filters.private & ~dynamic_admin_filter & ~filters.command(["start", "sudo", "cancel", "clone"]))
async def strict_user_message_handler(client: Client, message: Message):
    if not bot_cache["mongo_ready"] and MONGO_URI:
        asyncio.create_task(init_mongo_cache())

    user_id = message.from_user.id
    asyncio.create_task(track_user_async(user_id))

    missing_fsub = await check_user_fsub(client, user_id)
    if missing_fsub:
        safe_name = re.sub(r"[<>]", "", message.from_user.first_name or "User")
        await message.reply(
            f"<blockquote>🔒 <b><i>{BRAND_NAME} • Channel Join Required</i></b>\n\n"
            f"👋 Hello <b>{safe_name}</b>, bot use karne ke liye pehle hamare official channel(s) join karein aur niche <b>Verify</b> dabayein:</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=build_fsub_keyboard(missing_fsub)
        )
        await log_outgoing_to_user(client, user_id, "FSub Blocked User Msg", message.text or "[Media]")
        return

    matched_kw = None
    if message.text and not message.text.startswith("/"):
        text_lower = message.text.lower().strip()
        for item in bot_cache["triggers"]:
            hit = next((kw for kw in item["keywords"] if kw in text_lower), None)
            if hit:
                matched_kw = hit
                for msg_text in item["messages"]:
                    await message.reply(msg_text, parse_mode=enums.ParseMode.HTML)
                    await log_outgoing_to_user(client, user_id, f"Auto-Reply ({hit})", msg_text)
                break

    try:
        if matched_kw:
            await forward_message_to_admins(client, message, user_id, matched_kw=matched_kw)
        else:
            await forward_message_to_admins(client, message, user_id, matched_kw=None)

        current_time = time.time()
        if current_time - user_cooldowns.get(user_id, 0) >= FIXED_COOLDOWN:
            wait_txt = f"{BRAND_NAME} • Owner Will Reply Soon.. ({MAIN_CHANNEL})"
            await message.reply(
                f"<blockquote>✨ <b><i>{BRAND_NAME} • Owner Will Reply Soon</i></b>.. 💎\n"
                f"📺 <code>{MAIN_CHANNEL}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
            user_cooldowns[user_id] = current_time
            await log_outgoing_to_user(client, user_id, "Cooldown Notice Sent", wait_txt)
        else:
            await log_outgoing_to_user(
                client,
                user_id,
                "Cooldown Active (Notice Skipped)",
                f"User msg: {(message.text or message.caption or '[Media]')[:160]}"
            )

        if len(message_memory) > MAX_MEMORY_LIMIT:
            for key in list(message_memory.keys())[:80]:
                del message_memory[key]
        if len(user_cooldowns) > MAX_MEMORY_LIMIT:
            for key in list(user_cooldowns.keys())[:80]:
                del user_cooldowns[key]

    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} Error</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )


@Client.on_message(filters.private & dynamic_admin_filter & filters.reply)
async def reply_to_user(client: Client, message: Message):
    replied_msg = message.reply_to_message
    if not replied_msg:
        return await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Reply Required</i></b>\n\n"
            "Kisi user ke message par reply karke message bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    bot_id = getattr(getattr(client, "me", None), "id", 0)
    user_id = message_memory.get((bot_id, message.chat.id, replied_msg.id))
    if not user_id and replied_msg.forward_from:
        user_id = replied_msg.forward_from.id
    if not user_id:
        return await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} • User ID Not Detected</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    try:
        await message.copy(user_id)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Delivered</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        await log_outgoing_to_user(
            client,
            user_id,
            f"Admin Reply (From {message.from_user.id})",
            message.text or message.caption or "[Media Reply]",
            source_msg=message
        )
    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Error Sending to User</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )


# ==================== MULTI-BOT CLONING ENGINE ====================
async def start_single_clone(bot_token: str) -> tuple[bool, dict, str]:
    clean_token = (bot_token or "").strip()
    if not clean_token or ":" not in clean_token:
        return False, {}, "Invalid bot token format"

    if clean_token in active_clone_clients:
        existing = active_clone_clients[clean_token]
        me = getattr(existing, "me", None)
        if me:
            return True, {
                "bot_id": me.id,
                "bot_username": f"@{me.username}" if me.username else "No Username",
                "bot_name": me.first_name or "Clone Bot"
            }, "Already Running"

    session_tag = f"clone_{clean_token.split(':', 1)[0]}"
    clone_client = Client(
        name=session_tag,
        api_id=API_ID,
        api_hash=API_HASH,
        bot_token=clean_token,
        plugins=dict(PLUGINS_CFG),
        in_memory=True,
        workers=50,
        sleep_threshold=15
    )

    try:
        await clone_client.start()
        me = await clone_client.get_me()
        clone_client.me = me
        active_clone_clients[clean_token] = clone_client

        for item in bot_cache.get("clones", []):
            if item.get("bot_token") == clean_token and item.get("owner_id"):
                clone_owners_by_bot_id[me.id] = int(item["owner_id"])
                break

        return True, {
            "bot_id": me.id,
            "bot_username": f"@{me.username}" if me.username else "No Username",
            "bot_name": me.first_name or "Clone Bot"
        }, "Started"
    except Exception as e:
        try:
            await clone_client.stop()
        except Exception:
            pass
        return False, {}, str(e)


async def stop_single_clone(bot_token: str):
    client_obj = active_clone_clients.pop(bot_token, None)
    if client_obj:
        try:
            await client_obj.stop()
        except Exception:
            pass


async def auto_start_saved_clones():
    await asyncio.sleep(2)
    if not bot_cache.get("mongo_ready") and MONGO_URI:
        await init_mongo_cache()
    saved_clones = list(bot_cache.get("clones", []))
    for item in saved_clones:
        token = (item.get("bot_token") or "").strip()
        if item.get("bot_id") and item.get("owner_id"):
            clone_owners_by_bot_id[int(item["bot_id"])] = int(item["owner_id"])
        if token and token not in active_clone_clients:
            ok, info, st = await start_single_clone(token)
            if ok and info.get("bot_id"):
                await send_to_log_channel(
                    active_clone_clients[token],
                    f"<blockquote>🔄 <b><i>{BRAND_NAME} • AUTO-RESTARTED CLONE</i></b>\n"
                    f"🤖 Clone: <b>{re.sub(r'[<>]', '', info.get('bot_name') or 'Clone')}</b> ({info.get('bot_username')})\n"
                    f"📌 Status: <b>{st}</b> • 👤 Owner: <code>{item.get('owner_id')}</code></blockquote>"
                )
            await asyncio.sleep(0.5)
