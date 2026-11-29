import asyncio
import difflib
import functools
import html as _html
import inspect
import os
import random
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urlsplit, urlunsplit
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated, UserNotParticipant
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup
from pyrogram.types import InlineKeyboardButton as _PyroButton
from pymongo import MongoClient
from config import ADMIN

# ==================== BUTTON COLORS (Bot API 9.4+) ====================
BUTTON_COLORS_ENABLED = True

_DANGER_WORDS = ("delete", "remove", "clear", "stop", "turn off", "reset", "close", "🗑", "⏹")
_SUCCESS_WORDS = ("turn on", "verify", "add", "save", "set", "▶️")


def _auto_button_style(text: str, callback_data, url) -> str | None:
    t = (text or "").lower()
    if "back" in t:
        return None
    if any(w in t for w in _DANGER_WORDS):
        return "danger"
    if any(w in t for w in _SUCCESS_WORDS):
        return "success"
    if url or str(callback_data or "").startswith("sudo_"):
        return "primary"
    return None


_BTN_SUPPORTS_STYLE = "style" in inspect.signature(_PyroButton.__init__).parameters
_BTN_STYLE_ENUM = getattr(enums, "ButtonStyle", None)


def _convert_style(style: str):
    if _BTN_STYLE_ENUM is None:
        return style
    try:
        return _BTN_STYLE_ENUM[style.upper()]
    except Exception:
        return style


def InlineKeyboardButton(text, *args, style="auto", **kwargs):
    if style == "auto":
        style = _auto_button_style(text, kwargs.get("callback_data"), kwargs.get("url"))
    if BUTTON_COLORS_ENABLED and _BTN_SUPPORTS_STYLE and style:
        try:
            return _PyroButton(text, *args, style=_convert_style(style), **kwargs)
        except Exception:
            pass
    return _PyroButton(text, *args, **kwargs)


# ==================== DARKFLIX BRANDING & CONFIG ====================
BRAND_NAME = "DarkFlix"
MAIN_CHANNEL = "@allhty4ku"
MAIN_CHANNEL_URL = "https://t.me/allhty4ku"
FIXED_COOLDOWN = 5

MONGO_URI = os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI") or ""
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "darkflix_contact_bot")
DB_LOCAL_FILE = "db_uri.txt"

# ==================== OWNER & ADS SETTINGS ====================
OWNER_USERNAME = "@DarkVIPown"
OWNER_URL = "https://t.me/DarkVIPown"
ADS_INTERVAL_SECONDS = 600

# ==================== POPUP SETTINGS (DISABLED BY DEFAULT) ====================
POPUP_ENABLED = False
POPUP_AS_ALERT = False
POPUP_FOR_ADMINS = False
OWNER_POPUP_LINE = f"👑 Owner: {OWNER_USERNAME}"

# ==================== COMMANDS & LOG SETTINGS ====================
ADMIN_ONLY_COMMANDS = ["sudo", "cancel"]
KNOWN_BOT_COMMANDS = {"start", "sudo", "cancel"}
IST = timezone(timedelta(hours=5, minutes=30))
LOG_LINE = "━━━━━━━━━━━━━━━━"

# ==================== AUTO REACTION / AUTO DELETE SETTINGS ====================
AUTO_DELETE_SECONDS = 10
CMD_DELETE_DELAY = 3
REACTION_EMOJIS = [
    "👍", "❤", "🔥", "🥰", "👏", "😁", "🤩", "🎉", "😍", "💯",
    "⚡", "🏆", "😎", "🤝", "🙏", "👌", "🫡", "💘", "😘", "🤗", "🦄", "👀",
]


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
PRIMARY_ADMIN = BASE_ADMIN_IDS[0] if BASE_ADMIN_IDS else (int(ADMIN) if str(ADMIN).isdigit() else 0)

user_cooldowns = {}
user_ad_last = {}
message_memory = {}
admin_states = {}
known_users_set = set()
known_user_names: dict = {}
user_trigger_last: dict = {}
MAX_MEMORY_LIMIT = 3000

DEFAULT_WELCOME_PHOTO = (
    "https://tlnk.top/file/AgACAgUAAxkBAAEN0AJrClcPtZtABzgoQ42NMwuv6Vs0uQACCRVrG9j6UFSGNLoUnFUtegEAAwIAA3kAAz0E"
    "?name=photo.jpg&type=image%2Fjpeg"
)

DEFAULT_WELCOME_MSG = (
    f"<blockquote>🎬 <b><i>WELCOME TO {BRAND_NAME} OFFICIAL DESK</i></b> ✨\n\n"
    "👋 <b>Hello {name}!</b> ({username})\n"
    f"💎 <i>Aapka swagat hai {BRAND_NAME} ke Official Support Desk par.</i>\n"
    "💬 Apna message, query ya order detail yahan bhejein—team jald reply karegi.\n\n"
    f"🆔 <b>Your ID:</b> <code>{{id}}</code>\n"
    f"📺 <b>Main Channel:</b> <code>{MAIN_CHANNEL}</code>\n"
    f"👑 <b>Owner:</b> {OWNER_USERNAME}</blockquote>"
)

DEFAULT_WELCOME_BUTTONS = [
    [{"text": f"🎬 Join {BRAND_NAME} Main Channel", "url": MAIN_CHANNEL_URL}]
]

DEFAULT_TRIGGERS = [
    {
        "keywords": [
            "price", "prize", "rate", "kitne ka", "cost", "kya hai eska", "kya price", "plan",
            "kimat", "kitna", "kitne", "prc", "charges", "amount", "paisa", "fees", "how much",
            "kitna lagega", "kitne me", "kitne mein", "rate kya", "price kya", "prc kya", "kya rate",
            "db", "vault", "18+", "movie db", "mega db", "indexing", "forwarding"
        ],
        "messages": [
            f"<blockquote>🎬 <b><i>{BRAND_NAME} • Plans &amp; Pricing</i></b>\n\n⚡ Jis plan ya item ki price chahiye uska exact naam likh kar bhejein.\n📺 Main Channel: <code>{MAIN_CHANNEL}</code></blockquote>",
            f"<blockquote>💎 <b><i>{BRAND_NAME} • Instant Support</i></b>\n\n🔥 Aapka message team ko mil jayega, jald hi best update milega.</blockquote>"
        ]
    },
    {
        "keywords": [
            "hai kya", "hai ky", "h kya", "available", "avl", "avail", "stock", "stk", "ye chiz hai",
            "mil jayega", "mil jaega", "milega", "hai bhai", "hai bro", "hai sir", "channel",
            "db hai kya", "db h kya", "hai ky db", "kya hai"
        ],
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
    "log_channel": None,
    "premium_emoji_enabled": True,
    "premium_emojis": {},
    "ad": {"enabled": False, "text": "", "photo": "", "buttons": []},
    "magic_buttons": [],
    "mongo_ready": False
}


def get_all_admin_ids(client: Client | None = None) -> list[int]:
    merged = list(BASE_ADMIN_IDS)
    for uid in bot_cache.get("extra_admins", []):
        if uid not in merged:
            merged.append(uid)
    return merged


def is_admin_user(uid: int, client: Client | None = None) -> bool:
    return bool(uid and uid in get_all_admin_ids(client))


dynamic_admin_filter = filters.create(
    lambda _, c, m: bool(m.from_user and m.from_user.id in get_all_admin_ids(c))
)

_mongo_client = None
_config_col = None
_users_col = None


def get_cooldown() -> int:
    try:
        v = int(bot_cache.get("cooldown", FIXED_COOLDOWN))
    except Exception:
        v = FIXED_COOLDOWN
    return max(1, min(v, 3600))


def _esc(t) -> str:
    return _html.escape(str(t if t is not None else ""), quote=False)


def _display_name(user) -> str:
    fn = getattr(user, "first_name", None) or ""
    ln = getattr(user, "last_name", None) or ""
    name = (str(fn) + (" " + str(ln) if ln else "")).strip()
    return name or "User"


def mention_by_id(uid, name=None) -> str:
    return f'<a href="tg://user?id={uid}">{_esc(name or "User")}</a>'


def mention_html(user) -> str:
    return mention_by_id(getattr(user, "id", 0), _display_name(user))


def username_html(user) -> str:
    un = getattr(user, "username", None)
    return f'<a href="https://t.me/{un}">@{un}</a>' if un else ""


def _user_link_html(user) -> str:
    if not user:
        return "<b>Unknown User</b>"
    extra = username_html(user)
    return mention_html(user) + (f" • {extra}" if extra else "")


def render_user_vars(text, uid, name="Friend", username=None):
    if not text:
        return text
    nm = mention_by_id(uid, name)
    un = f"@{username}" if username else "No Username"
    if "{" in text:
        for k, v in (
            ("{name}", nm), ("{mention}", nm), ("{username}", un), ("{id}", str(uid)),
            ("{brand}", BRAND_NAME), ("{channel}", MAIN_CHANNEL), ("{owner}", OWNER_USERNAME),
        ):
            text = text.replace(k, v)
    plain_name = (name or "").strip()
    if plain_name and len(plain_name) >= 2 and plain_name.lower() not in ("user", "friend"):
        pattern = re.compile(
            r"(?<!</a>)(?<!'>)(?<!\">)\b" + re.escape(plain_name) + r"\b(?![^<]*</a>)",
            re.IGNORECASE
        )
        if not re.search(rf'href=["\']tg://user\?id={uid}["\']', text):
            text = pattern.sub(lambda _: nm, text, count=1)
    return text


def render_vars(text, user):
    return render_user_vars(text, getattr(user, "id", 0), _display_name(user), getattr(user, "username", None))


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


def _now_ist_str() -> str:
    return datetime.now(IST).strftime("%d %b %Y • %I:%M:%S %p")


async def log_event(client, icon, title, user=None, user_id=None, fields=None, body=None, copy_msg=None):
    target = _resolve_log_target()
    if not target:
        return
    try:
        lines = [f"{icon} <b>{_esc(title)}</b>", LOG_LINE]
        if user is not None:
            lines.append(f"👤 <b>User:</b> {_user_link_html(user)}")
            lines.append(f"🆔 <b>ID:</b> <code>{user.id}</code>")
        elif user_id:
            lines.append(f"👤 <b>User:</b> {mention_by_id(user_id, known_user_names.get(user_id))}")
            lines.append(f"🆔 <b>ID:</b> <code>{user_id}</code>")
        for label, value in (fields or []):
            lines.append(f"{label}: {value}")
        if body:
            lines.append(f"💬 <b>Message:</b>\n<code>{_esc(str(body)[:700])}</code>")
        lines.append(f"🕒 {_now_ist_str()}")
        await client.send_message(
            chat_id=target,
            text="<blockquote>" + "\n".join(lines) + "</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            disable_web_page_preview=True
        )
        if copy_msg is not None:
            try:
                await copy_msg.copy(target)
            except Exception:
                pass
    except Exception as e:
        print(f"[Log Event Error]: {e}")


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


def _new_mongo_client(uri: str) -> MongoClient:
    return MongoClient(
        uri,
        serverSelectionTimeoutMS=6000,
        connectTimeoutMS=6000,
        socketTimeoutMS=8000,
        maxPoolSize=10
    )


def _test_mongo_connection_sync(uri: str):
    client = None
    try:
        client = _new_mongo_client(uri)
        client.admin.command("ping")
        return True, "OK", client
    except Exception as e:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        return False, str(e), None


def _adopt_mongo_client(client: MongoClient):
    global _mongo_client, _config_col, _users_col
    old = _mongo_client
    _mongo_client = client
    db = client[MONGO_DB_NAME]
    _config_col = db["bot_config"]
    _users_col = db["users"]
    if old is not None and old is not client:
        try:
            old.close()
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
        _adopt_mongo_client(_new_mongo_client(MONGO_URI))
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
            "log_channel": None,
            "premium_emoji_enabled": True,
            "premium_emojis": [],
            "ad": {"enabled": False, "text": "", "photo": "", "buttons": []}
        }
        cfg_col.insert_one(doc)

    try:
        bot_cache["cooldown"] = max(1, min(int(doc.get("cooldown", FIXED_COOLDOWN)), 3600))
    except Exception:
        bot_cache["cooldown"] = FIXED_COOLDOWN
    bot_cache["triggers"] = doc.get("triggers") or [dict(t) for t in DEFAULT_TRIGGERS]
    bot_cache["extra_admins"] = [int(x) for x in doc.get("extra_admins", []) if str(x).isdigit()]
    _wm = doc.get("welcome_msg") or DEFAULT_WELCOME_MSG
    if "built-in function id" in _wm:
        _wm = DEFAULT_WELCOME_MSG
    bot_cache["welcome_msg"] = _wm
    bot_cache["welcome_photo"] = doc.get("welcome_photo") if "welcome_photo" in doc else DEFAULT_WELCOME_PHOTO
    bot_cache["welcome_buttons"] = doc.get("welcome_buttons") if "welcome_buttons" in doc else [list(r) for r in DEFAULT_WELCOME_BUTTONS]
    bot_cache["fsub_enabled"] = bool(doc.get("fsub_enabled", False))
    bot_cache["fsub_channels"] = doc.get("fsub_channels", [])
    bot_cache["log_channel"] = doc.get("log_channel")
    bot_cache["premium_emoji_enabled"] = bool(doc.get("premium_emoji_enabled", True))
    bot_cache["magic_buttons"] = [
        b for b in (doc.get("magic_buttons") or [])
        if isinstance(b, dict) and b.get("id") and b.get("text")
    ]
    bot_cache["ad"] = {
        "enabled": False, "text": "", "photo": "", "buttons": [],
        **(doc.get("ad") or {})
    }
    bot_cache["premium_emojis"] = {
        str(i.get("e")): str(i.get("id"))
        for i in (doc.get("premium_emojis") or [])
        if isinstance(i, dict) and i.get("e") and i.get("id")
    }
    bot_cache["mongo_ready"] = True

    if usr_col is not None:
        for u in usr_col.find({}, {"_id": 1, "name": 1}).limit(5000):
            if "_id" in u:
                known_users_set.add(u["_id"])
                if u.get("name"):
                    known_user_names[u["_id"]] = u["name"]


def _sync_save_config():
    cfg_col, _ = get_collections()
    if cfg_col is None:
        return
    cfg_col.update_one(
        {"_id": "main_settings"},
        {
            "$set": {
                "cooldown": get_cooldown(),
                "magic_buttons": bot_cache.get("magic_buttons") or [],
                "triggers": bot_cache["triggers"],
                "extra_admins": bot_cache["extra_admins"],
                "welcome_msg": bot_cache["welcome_msg"],
                "welcome_photo": bot_cache.get("welcome_photo", DEFAULT_WELCOME_PHOTO),
                "welcome_buttons": bot_cache["welcome_buttons"],
                "fsub_enabled": bot_cache["fsub_enabled"],
                "fsub_channels": bot_cache["fsub_channels"],
                "log_channel": bot_cache.get("log_channel"),
                "premium_emoji_enabled": bool(bot_cache.get("premium_emoji_enabled", True)),
                "ad": bot_cache.get("ad") or {"enabled": False, "text": "", "photo": "", "buttons": []},
                "premium_emojis": [
                    {"e": k, "id": v} for k, v in (bot_cache.get("premium_emojis") or {}).items()
                ]
            }
        },
        upsert=True
    )
    bot_cache["mongo_ready"] = True


def _sync_register_user(uid: int, name=None, username=None):
    _, usr_col = get_collections()
    if usr_col is None or not uid or is_admin_user(uid):
        return
    upd = {"$setOnInsert": {"joined_at": int(time.time())}}
    if name or username:
        upd["$set"] = {"name": name or "", "username": username or ""}
    usr_col.update_one({"_id": uid}, upd, upsert=True)
    bot_cache["mongo_ready"] = True


async def init_mongo_cache():
    try:
        await asyncio.wait_for(asyncio.to_thread(_sync_load_from_mongo), timeout=8.0)
    except Exception:
        pass


async def persist_config():
    try:
        await asyncio.wait_for(asyncio.to_thread(_sync_save_config), timeout=8.0)
    except Exception:
        pass


async def track_user_async(uid: int, name=None, username=None):
    if not uid or is_admin_user(uid):
        return
    changed = bool(name) and known_user_names.get(uid) != name
    if name:
        known_user_names[uid] = name
    is_new = uid not in known_users_set
    if is_new:
        known_users_set.add(uid)
    if is_new or changed:
        try:
            await asyncio.wait_for(asyncio.to_thread(_sync_register_user, uid, name, username), timeout=6.0)
        except Exception:
            pass


# ==================== 3D (PREMIUM) EMOJI ENGINE ====================
_PE_SPLIT_RE = re.compile(r'(<emoji id="\d+">.*?</emoji>|<code>.*?</code>|<pre>.*?</pre>)', re.DOTALL)


def apply_premium_emojis(text):
    if not isinstance(text, str) or not text:
        return text
    if not bot_cache.get("premium_emoji_enabled"):
        return text
    mapping = bot_cache.get("premium_emojis") or {}
    if not mapping:
        return text
    keys = sorted(mapping.keys(), key=len, reverse=True)
    pattern = re.compile("(" + "|".join(re.escape(k) for k in keys) + ")\ufe0f?")
    parts = _PE_SPLIT_RE.split(text)
    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = pattern.sub(
                lambda m: f'<emoji id="{mapping[m.group(1)]}">{m.group(0)}</emoji>',
                parts[i]
            )
    return "".join(parts)


def _patch_client_for_premium_emojis():
    if getattr(Client, "_darkflix_pe_patched", False) is True:
        return

    def _wrap(method_name: str, text_kw: str, text_pos: int, swallow_not_modified: bool = False):
        orig = getattr(Client, method_name, None)
        if orig is None:
            return

        async def _call(self, args, kwargs):
            try:
                return await orig(self, *args, **kwargs)
            except Exception as e:
                if swallow_not_modified and type(e).__name__ == "MessageNotModified":
                    return None
                raise

        @functools.wraps(orig)
        async def wrapper(self, *args, **kwargs):
            new_args, new_kwargs = args, kwargs
            try:
                if kwargs.get("parse_mode") == enums.ParseMode.HTML:
                    new_kwargs = dict(kwargs)
                    if isinstance(new_kwargs.get(text_kw), str):
                        new_kwargs[text_kw] = apply_premium_emojis(new_kwargs[text_kw])
                    elif len(args) > text_pos and isinstance(args[text_pos], str):
                        new_args = (
                            tuple(args[:text_pos])
                            + (apply_premium_emojis(args[text_pos]),)
                            + tuple(args[text_pos + 1:])
                        )
            except Exception:
                new_args, new_kwargs = args, kwargs

            if new_args == args and new_kwargs == kwargs:
                return await _call(self, args, kwargs)
            try:
                return await _call(self, new_args, new_kwargs)
            except FloodWait:
                raise
            except Exception:
                return await _call(self, args, kwargs)

        setattr(Client, method_name, wrapper)

    _wrap("send_message", "text", 1)
    _wrap("edit_message_text", "text", 2, swallow_not_modified=True)
    _wrap("send_photo", "caption", 2)
    Client._darkflix_pe_patched = True


_patch_client_for_premium_emojis()


def _patch_callback_popup():
    """Double-answer error rokta hai; extra forced popup disabled hai."""
    if getattr(CallbackQuery, "_darkflix_popup_patched", False) is True:
        return
    orig = getattr(CallbackQuery, "answer", None)
    if orig is None:
        return

    @functools.wraps(orig)
    async def answer(self, *args, **kwargs):
        if getattr(self, "_df_answered", False) is True:
            return None
        try:
            self._df_answered = True
        except Exception:
            pass
        try:
            return await orig(self, *args, **kwargs)
        except Exception as e:
            if type(e).__name__ == "QueryIdInvalid":
                return None
            raise

    setattr(CallbackQuery, "answer", answer)
    CallbackQuery._darkflix_popup_patched = True


_patch_callback_popup()


# ==================== AUTO DELETE & AUTO REACTION HELPERS ====================
_bg_tasks: set = set()


def _spawn(coro):
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


async def _delete_after(msg, delay: float):
    try:
        await asyncio.sleep(delay)
        await msg.delete()
    except Exception:
        pass


def delete_later(msg, delay: float = AUTO_DELETE_SECONDS):
    if msg is not None:
        _spawn(_delete_after(msg, delay))


async def react_random(client: Client, message: Message):
    emoji = random.choice(REACTION_EMOJIS)
    try:
        await message.react(emoji=emoji)
        return
    except Exception:
        pass
    try:
        await client.send_reaction(chat_id=message.chat.id, message_id=message.id, emoji=emoji)
    except Exception:
        pass


def _is_self_or_bot_message(message: Message) -> bool:
    try:
        if getattr(message, "outgoing", False) is True:
            return True
        u = getattr(message, "from_user", None)
        if u is not None and (getattr(u, "is_self", False) is True or getattr(u, "is_bot", False) is True):
            return True
    except Exception:
        pass
    return False


# ==================== ADMIN HTML POSTS ====================
_HTML_TAG_RE = re.compile(
    r"</?(?:b|i|u|s|a|em|strong|code|pre|blockquote|tg-spoiler|tg-emoji|emoji|strike|del|ins|span)\b[^>]*>",
    re.IGNORECASE
)


def admin_html_text(obj) -> str:
    if not obj:
        return ""
    raw = str(obj)
    if _HTML_TAG_RE.search(raw):
        return raw
    try:
        return getattr(obj, "html", None) or raw
    except Exception:
        return raw


async def send_post_to_chat(client, chat_id, kind, html, src_chat, src_msg, markup,
                            uid=None, name=None, username=None):
    if html and uid is not None:
        html = render_user_vars(html, uid, name or "Friend", username)
    if kind == "text":
        return await client.send_message(
            chat_id, html or "\u2063", parse_mode=enums.ParseMode.HTML,
            reply_markup=markup, disable_web_page_preview=False
        )
    kwargs = dict(chat_id=chat_id, from_chat_id=src_chat, message_id=src_msg, reply_markup=markup)
    if html is not None:
        kwargs.update(caption=html, parse_mode=enums.ParseMode.HTML)
    return await client.copy_message(**kwargs)


# ==================== SMART TRIGGER ENGINE ====================
_PUNCT_RE = re.compile(r"[^\w\s+]", re.UNICODE)


def _norm_text(t) -> str:
    t = (t or "").lower().replace("_", " ")
    t = _PUNCT_RE.sub(" ", t)
    t = re.sub(r"(.)\1{2,}", r"\1\1", t)
    return re.sub(r"\s+", " ", t).strip()


def _squash(t: str) -> str:
    return re.sub(r"(.)\1+", r"\1", t)


def match_keywords(text, keywords):
    n = _norm_text(text)
    if not n:
        return None
    sq_text = _squash(n)
    sq_tokens = sq_text.split()
    n_tokens = n.split()
    for kw in keywords or []:
        k = _norm_text(kw)
        if not k:
            continue
        sk = _squash(k)
        if k in n_tokens or sk in sq_tokens:
            return kw
        if re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", n):
            return kw
        if re.search(r"(?<!\w)" + re.escape(sk) + r"(?!\w)", sq_text):
            return kw
        if len(k.replace(" ", "")) >= 2 and (k in n or sk in sq_text):
            return kw
        if len(sk.replace(" ", "")) >= 2:
            size = len(sk.split())
            thr = 0.75 if len(sk) <= 5 else 0.72
            for i in range(0, len(sq_tokens) - size + 1):
                win = " ".join(sq_tokens[i:i + size])
                if difflib.SequenceMatcher(None, sk, win).ratio() >= thr:
                    return kw
    return None


SMART_INTENTS = [
    {
        "name": "price",
        "keywords": [
            "price", "prize", "rate", "kitne ka", "cost", "kya hai eska", "kya price", "plan",
            "kimat", "kitna", "kitne", "prc", "charges", "amount", "paisa", "fees", "how much",
            "kitna lagega", "kitne me", "kitne mein", "rate kya", "price kya", "prc kya", "kya rate",
        ],
        "messages": DEFAULT_TRIGGERS[0]["messages"],
    },
    {
        "name": "stock",
        "keywords": [
            "hai kya", "hai ky", "h kya", "available", "avl", "avail", "stock", "stk", "ye chiz hai",
            "mil jayega", "mil jaega", "milega", "hai bhai", "hai bro", "hai sir", "channel",
            "db", "vault", "18+", "kya hai", "ky hai", "h ky", "db hai kya", "db h kya"
        ],
        "messages": DEFAULT_TRIGGERS[1]["messages"],
    },
    {
        "name": "greeting",
        "max_words": 5,
        "keywords": [
            "hi", "hii", "hello", "hlo", "hey", "hy", "hlw", "namaste", "salam", "sir", "bhai",
            "bro", "good morning", "gm", "good evening", "good night", "gn",
        ],
        "messages": [
            f"<blockquote>👋 <b><i>{BRAND_NAME} • Welcome</i></b>\n\n"
            "Hello {name}! Aapka message mil gaya ✅ Owner jald reply karenge.</blockquote>"
        ],
    },
    {
        "name": "thanks",
        "max_words": 6,
        "keywords": ["thanks", "thank you", "thx", "tnx", "shukriya", "dhanyavad", "thanku"],
        "messages": [
            f"<blockquote>💖 <b><i>{BRAND_NAME} • Welcome</i></b>\n\n"
            "Aapka bahut shukriya {name}! Koi aur help chahiye to bata dein.</blockquote>"
        ],
    },
    {
        "name": "help",
        "max_words": 10,
        "keywords": ["help", "support", "problem", "issue", "not working", "error", "kaam nahi", "nahi chal"],
        "messages": [
            f"<blockquote>🛠️ <b><i>{BRAND_NAME} • Support</i></b>\n\n"
            "Apni problem detail mein likh dein {name}, owner jald reply karenge.</blockquote>"
        ],
    },
]


def find_trigger(text):
    for item in bot_cache.get("triggers", []):
        hit = match_keywords(text, item.get("keywords", []))
        if hit:
            return hit, item.get("messages", [])
    nwords = len(_norm_text(text).split())
    for intent in SMART_INTENTS:
        mw = intent.get("max_words")
        if mw and nwords > mw:
            continue
        hit = match_keywords(text, intent["keywords"])
        if hit:
            return f"{intent['name']}: {hit}", intent["messages"]
    return None


async def send_trigger_replies(client, message, messages):
    user = message.from_user
    if not user or not messages:
        return False
    uid = user.id
    chat_id = message.chat.id if message.chat else uid
    now = time.time()
    if now - user_trigger_last.get(uid, 0) < 0.25:
        return False
    user_trigger_last[uid] = now
    if len(user_trigger_last) > 5000:
        for k in list(user_trigger_last.keys())[:2500]:
            user_trigger_last.pop(k, None)

    try:
        last_markup = build_markup_from_rows(magic_rows("triggers"))
    except Exception as e:
        print(f"[Trigger Markup Error]: {e}")
        last_markup = None

    delivered_any = False
    for i, raw_m in enumerate(messages):
        rendered = render_vars(raw_m, user)
        markup = last_markup if i == len(messages) - 1 else None
        sent_ok = False

        try:
            await message.reply(
                rendered,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup,
                disable_web_page_preview=True,
            )
            sent_ok = True
        except FloodWait as fw:
            await asyncio.sleep(int(getattr(fw, "value", 2)) + 1)
            try:
                await client.send_message(
                    chat_id,
                    rendered,
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
                sent_ok = True
            except Exception as e2:
                print(f"[Trigger Retry Failed]: {e2}")
        except Exception as e1:
            print(f"[Trigger Reply Fallback -> send_message]: {e1}")
            try:
                await client.send_message(
                    chat_id,
                    rendered,
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
                sent_ok = True
            except Exception as e2:
                print(f"[Trigger HTML Failed -> plain fallback]: {e2}")
                plain_txt = re.sub(r"<[^>]+>", "", rendered).strip()
                if plain_txt:
                    try:
                        await client.send_message(
                            chat_id,
                            plain_txt,
                            parse_mode=enums.ParseMode.DISABLED,
                            disable_web_page_preview=True,
                        )
                        sent_ok = True
                    except Exception as e3:
                        print(f"[Trigger Plain Failed]: {e3}")

        if sent_ok:
            delivered_any = True

    return delivered_any


# ==================== MAGIC BUTTONS ====================
MAGIC_TARGETS = [
    ("welcome", "🏠 Welcome Message"),
    ("notice", "✅ Seen & Sent Notice"),
    ("triggers", "⚡ Auto-Replies"),
    ("ads", "📣 Ads"),
    ("fsub", "🔒 FSub Prompt"),
    ("sudo", "👑 Sudo Panel"),
    ("all", "🌐 Everywhere (All User Msgs)"),
]


def magic_rows(target: str) -> list[list[dict]]:
    rows: list[list[dict]] = []
    for b in bot_cache.get("magic_buttons", []):
        tgt = b.get("target")
        if tgt != target and not (tgt == "all" and target != "sudo"):
            continue
        item = {"text": b["text"]}
        if b.get("url"):
            item["url"] = b["url"]
        elif b.get("popup"):
            item["popup"] = b["popup"]
        else:
            item["callback_data"] = f"mb_{b['id']}"
        if b.get("new_row", True) or not rows:
            rows.append([item])
        else:
            rows[-1].append(item)
    return rows


def rows_to_buttons(rows: list[list[dict]]) -> list[list]:
    prepared = _register_inline_popups(rows)
    out = []
    for r in prepared:
        btns = []
        for b in r:
            if b.get("url"):
                btns.append(InlineKeyboardButton(b["text"], url=b["url"]))
            elif b.get("callback_data"):
                btns.append(InlineKeyboardButton(b["text"], callback_data=b["callback_data"]))
        if btns:
            out.append(btns)
    return out


def parse_magic_text(raw_text: str) -> list[dict]:
    items: list[dict] = []
    for line in (raw_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        first = True
        for part in line.split("|"):
            part = part.strip()
            if " - " not in part:
                continue
            label, rest = part.split(" - ", 1)
            label, rest = label.strip(), rest.strip()
            if not label or not rest:
                continue
            entry = {"id": uuid.uuid4().hex[:8], "text": label[:40], "new_row": first}
            if rest.lower().startswith("popup:"):
                pop = rest[6:].strip()
                if not pop:
                    continue
                entry["popup"] = pop[:190]
            else:
                url = rest
                if url.startswith("t.me/"):
                    url = "https://" + url
                elif url.startswith("@"):
                    url = "https://t.me/" + url.lstrip("@")
                if not url.startswith(("http://", "https://", "tg://")):
                    continue
                entry["url"] = url
            items.append(entry)
            first = False
    return items


# ==================== ADS ENGINE ====================
async def send_ad_to_user(client: Client, chat_id: int, user_id: int, force: bool = False,
                          name=None, username=None) -> bool:
    ad = bot_cache.get("ad") or {}
    if not (ad.get("text") or ad.get("photo")):
        return False
    if not force:
        if not ad.get("enabled"):
            return False
        now = time.time()
        if now - user_ad_last.get(user_id, 0) < ADS_INTERVAL_SECONDS:
            return False
        user_ad_last[user_id] = now
        if len(user_ad_last) > 5000:
            for k in list(user_ad_last.keys())[:2500]:
                user_ad_last.pop(k, None)
    markup = build_markup_from_rows((ad.get("buttons") or []) + magic_rows("ads"))
    text = render_user_vars(
        ad.get("text") or "", user_id, name or known_user_names.get(user_id) or "Friend", username
    )
    try:
        if ad.get("photo"):
            await client.send_photo(
                chat_id=chat_id,
                photo=ad["photo"],
                caption=text or None,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup
            )
        else:
            await client.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup,
                disable_web_page_preview=True
            )
        return True
    except Exception as e:
        print(f"[Ad Send Error]: {e}")
        return False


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
            if " - " not in part:
                continue
            label, rest = part.rsplit(" - ", 1)
            label, rest = label.strip(), rest.strip()
            if not label or not rest:
                continue
            if rest.lower().startswith("popup:"):
                pop_txt = rest[6:].strip()
                if pop_txt:
                    row.append({"text": label[:40], "popup": pop_txt[:190]})
                continue
            url = rest
            if url.startswith("t.me/"):
                url = "https://" + url
            elif url.startswith("@"):
                url = "https://t.me/" + url.lstrip("@")
            if url.startswith(("http://", "https://", "tg://")):
                row.append({"text": label[:40], "url": url})
        if row:
            rows.append(row)
    return rows


def _register_inline_popups(rows: list[list[dict]]) -> list[list[dict]]:
    out_rows = []
    temp_list = bot_cache.setdefault("_inline_popups", {})
    for row in rows or []:
        new_row = []
        for b in row:
            if not b.get("text"):
                continue
            if b.get("url"):
                new_row.append({"text": b["text"], "url": b["url"]})
            elif b.get("popup"):
                pid = uuid.uuid4().hex[:8]
                temp_list[pid] = b["popup"]
                if len(temp_list) > 2000:
                    for k in list(temp_list.keys())[:1000]:
                        temp_list.pop(k, None)
                new_row.append({"text": b["text"], "callback_data": f"pop_{pid}"})
            elif b.get("callback_data"):
                new_row.append({"text": b["text"], "callback_data": b["callback_data"]})
        if new_row:
            out_rows.append(new_row)
    return out_rows


def build_markup_from_rows(rows: list[list[dict]]) -> InlineKeyboardMarkup | None:
    prepared = _register_inline_popups(rows)
    if not prepared:
        return None
    kb = []
    for row in prepared:
        btn_row = []
        for b in row:
            if not b.get("text"):
                continue
            if b.get("url"):
                btn_row.append(InlineKeyboardButton(b["text"], url=b["url"]))
            elif b.get("callback_data"):
                btn_row.append(InlineKeyboardButton(b["text"], callback_data=b["callback_data"]))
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
    rows.extend(rows_to_buttons(magic_rows("fsub")))
    return InlineKeyboardMarkup(rows)


async def send_welcome_to_user(client: Client, target_msg: Message, user):
    tpl = bot_cache.get("welcome_msg") or DEFAULT_WELCOME_MSG
    if "built-in function id" in tpl:
        tpl = DEFAULT_WELCOME_MSG
    rendered = render_vars(tpl, user)

    rows = [list(r) for r in bot_cache.get("welcome_buttons", [])]
    extra_row = []
    if not any(OWNER_URL.lower() in (b.get("url") or "").lower() for r in rows for b in r):
        extra_row.append({"text": "👑 Contact Owner", "url": OWNER_URL})
    extra_row.append({"text": "ℹ️ Bot Info", "callback_data": "user_info"})
    rows.append(extra_row)
    rows.extend(magic_rows("welcome"))
    markup = build_markup_from_rows(rows)
    if OWNER_USERNAME.lower() not in rendered.lower():
        rendered += f"\n👑 <b>Owner:</b> {OWNER_USERNAME}"
    photo_ref = bot_cache.get("welcome_photo") or ""
    chat_id = target_msg.chat.id

    if photo_ref:
        try:
            await client.send_photo(
                chat_id=chat_id,
                photo=photo_ref,
                caption=rendered,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=markup
            )
            return
        except Exception:
            pass

    try:
        await client.send_message(
            chat_id=chat_id,
            text=rendered,
            parse_mode=enums.ParseMode.HTML,
            reply_markup=markup,
            disable_web_page_preview=True
        )
    except Exception:
        await client.send_message(
            chat_id=chat_id,
            text=re.sub(r"<[^>]+>", "", rendered),
            parse_mode=enums.ParseMode.DISABLED,
            reply_markup=markup,
            disable_web_page_preview=True
        )


# ==================== DARKFLIX SUDO KEYBOARDS ====================
def sudo_keyboard():
    fsub_badge = "ON 🟢" if bot_cache.get("fsub_enabled") else "OFF 🔴"
    pe_badge = "ON 🟢" if bot_cache.get("premium_emoji_enabled") else "OFF 🔴"
    ads_badge = "ON 🟢" if (bot_cache.get("ad") or {}).get("enabled") else "OFF 🔴"
    kb = [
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
            InlineKeyboardButton("🧾 Log Channel", callback_data="sudo_log_menu"),
            InlineKeyboardButton("🪄 Magic Button", callback_data="sudo_magic_menu")
        ],
        [
            InlineKeyboardButton("📊 DarkFlix Stats", callback_data="sudo_stats"),
            InlineKeyboardButton(f"⏱️ Cooldown: {get_cooldown()}s", callback_data="sudo_cooldown")
        ],
        [
            InlineKeyboardButton(f"✨ 3D Emoji: {pe_badge}", callback_data="sudo_pe_menu"),
            InlineKeyboardButton(f"📣 Ads: {ads_badge}", callback_data="sudo_ads_menu")
        ],
        [
            InlineKeyboardButton("🗄️ Set DB", callback_data="sudo_set_db"),
            InlineKeyboardButton("🔄 Sync DB", callback_data="sudo_sync")
        ],
    ]
    kb.extend(rows_to_buttons(magic_rows("sudo")))
    kb.append([InlineKeyboardButton("❌ Close Panel", callback_data="sudo_close")])
    return InlineKeyboardMarkup(kb)


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
    ])


def fsub_prompt_text(user) -> str:
    return (
        f"<blockquote>🔒 <b><i>{BRAND_NAME} • Channel Join Required</i></b>\n\n"
        f"👋 Hello {mention_html(user)}, bot use karne ke liye pehle hamare official channel(s) "
        f"join karein aur niche <b>Verify</b> dabayein:\n\n👑 Owner: {OWNER_USERNAME}</blockquote>"
    )


# ==================== STRICT COMMANDS & SUDO PANEL ====================
@Client.on_message(filters.private & filters.text & filters.regex(r"^/") & ~filters.reply, group=-2)
async def auto_delete_commands(client: Client, message: Message):
    if _is_self_or_bot_message(message):
        return
    delete_later(message, CMD_DELETE_DELAY)


@Client.on_message(filters.private & filters.command("start"), group=-1)
async def strict_start_cmd(client: Client, message: Message):
    user = message.from_user
    if not user or _is_self_or_bot_message(message):
        return
    admin_states.pop(user.id, None)
    if not bot_cache["mongo_ready"] and MONGO_URI:
        _spawn(init_mongo_cache())
    is_admin = is_admin_user(user.id, client)
    if not is_admin:
        is_new = user.id not in known_users_set
        _spawn(track_user_async(user.id, _display_name(user), user.username))
        missing_fsub = await check_user_fsub(client, user.id)
        if missing_fsub:
            await message.reply(
                fsub_prompt_text(user),
                parse_mode=enums.ParseMode.HTML,
                reply_markup=build_fsub_keyboard(missing_fsub)
            )
            _spawn(log_event(client, "🔒", "USER STARTED BOT • FSUB PENDING", user=user))
            message.stop_propagation()
            return
        _spawn(log_event(
            client,
            "🆕" if is_new else "🔁",
            "NEW USER STARTED BOT" if is_new else "USER OPENED BOT (/start)",
            user=user
        ))
    await send_welcome_to_user(client, message, user)
    if not is_admin:
        _spawn(send_ad_to_user(client, message.chat.id, user.id,
                               name=_display_name(user), username=user.username))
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
        f"⏱️ Cooldown: <b>{get_cooldown()}s</b></blockquote>"
    )
    await message.reply(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
    message.stop_propagation()


@Client.on_message(filters.private & ~dynamic_admin_filter & filters.command(ADMIN_ONLY_COMMANDS), group=-1)
async def admin_command_blocked(client: Client, message: Message):
    user = message.from_user
    if not user or _is_self_or_bot_message(message):
        return
    try:
        warn = await message.reply(
            f"<blockquote>🚫 <b><i>{BRAND_NAME} • Access Denied</i></b>\n\n"
            "Ye command sirf <b>Admin / Owner</b> ke liye hai.\n"
            f"👑 Owner: {OWNER_USERNAME}</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        delete_later(warn, AUTO_DELETE_SECONDS)
    except Exception as e:
        print(f"[Blocked Cmd Error]: {e}")
    _spawn(log_event(client, "🚫", "ADMIN COMMAND BLOCKED", user=user, body=message.text))
    message.stop_propagation()


@Client.on_message(filters.private & ~dynamic_admin_filter & filters.text & filters.regex(r"^/([A-Za-z0-9_]+)"))
async def unknown_user_command_warning(client: Client, message: Message):
    user = message.from_user
    if not user or _is_self_or_bot_message(message):
        return
    m = re.match(r"^/([A-Za-z0-9_]+)", (message.text or "").strip())
    cmd_name = (m.group(1) if m else "").lower()
    if cmd_name in KNOWN_BOT_COMMANDS:
        return
    try:
        warn = await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Invalid Command</i></b>\n\n"
            f"<code>/{_esc(cmd_name)}</code> valid command nahi hai.\n"
            "Bot use karne ke liye <code>/start</code> bhejein ya apna message likhein.\n"
            f"👑 Owner: {OWNER_USERNAME}</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        delete_later(warn, AUTO_DELETE_SECONDS)
    except Exception as e:
        print(f"[Unknown Cmd Warn Error]: {e}")
    _spawn(log_event(
        client,
        "⚠️",
        "INVALID USER COMMAND",
        user=user,
        fields=[("⌨️ Command", f"<code>/{_esc(cmd_name)}</code>")],
        body=message.text
    ))


@Client.on_callback_query(filters.regex("^sudo_") & dynamic_admin_filter)
async def handle_sudo_callbacks(client: Client, query: CallbackQuery):
    uid = query.from_user.id
    data = query.data

    if data == "sudo_home":
        admin_states.pop(uid, None)
        text = (
            f"<blockquote>👑 <b><i>{BRAND_NAME} MASTER SUDO PANEL</i></b>\n"
            f"📺 Channel: <code>{MAIN_CHANNEL}</code>\n"
            f"⏱️ Cooldown: <b>{get_cooldown()}s</b></blockquote>"
        )
        await query.message.edit_text(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
        await query.answer()

    elif data == "sudo_pe_menu":
        enabled = bot_cache.get("premium_emoji_enabled", True)
        mapping = bot_cache.get("premium_emojis") or {}
        shown = " ".join(list(mapping.keys())[:40]) if mapping else "—"
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "🔴 Turn OFF 3D Emoji" if enabled else "🟢 Turn ON 3D Emoji",
                callback_data="sudo_pe_toggle"
            )],
            [InlineKeyboardButton("➕ Set 3D Emojis", callback_data="sudo_pe_set")],
            [InlineKeyboardButton("🗑️ Clear 3D Emojis", callback_data="sudo_pe_clear")],
            [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
        ])
        await query.message.edit_text(
            f"<blockquote>✨ <b><i>{BRAND_NAME} • 3D (PREMIUM) EMOJI</i></b>\n\n"
            f"📡 Status: <b>{'ACTIVE 🟢' if enabled else 'DISABLED 🔴'}</b>\n"
            f"🎨 Saved Emojis: <b>{len(mapping)}</b>\n"
            f"🧩 List: {shown}\n\n"
            "💡 <b>Set 3D Emojis</b> dabakar apne premium/3D emoji bhejein, bot unhe "
            "apne saare messages mein normal emoji ki jagah lagayega.\n"
            "⚠️ Bot ke owner ke paas Telegram Premium hona zaroori hai.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=kb
        )
        await query.answer()

    elif data == "sudo_pe_toggle":
        bot_cache["premium_emoji_enabled"] = not bot_cache.get("premium_emoji_enabled", True)
        await persist_config()
        await query.answer(
            f"3D Emoji {'ON 🟢' if bot_cache['premium_emoji_enabled'] else 'OFF 🔴'} kar diya gaya!",
            show_alert=False
        )
        query.data = "sudo_pe_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_pe_set":
        admin_states[uid] = {"step": "await_premium_emojis"}
        await query.message.edit_text(
            f"<blockquote>➕ <b><i>{BRAND_NAME} • SEND 3D EMOJIS</i></b>\n\n"
            "✨ Ek message mein apne premium/3D emoji bhejein (ek saath kitne bhi).\n"
            "Example: 🎬 💎 ✨ 👑 🔥 ⚡ 💬 📺 (sab premium wale)\n\n"
            "Bot jis normal emoji ko replace karega wo wahi hoga jo aapke premium emoji ka original emoji hai.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_pe_clear":
        bot_cache["premium_emojis"] = {}
        await persist_config()
        await query.answer("Saare 3D emoji hata diye gaye!", show_alert=False)
        query.data = "sudo_pe_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_ads_menu":
        ad = bot_cache.get("ad") or {}
        enabled = bool(ad.get("enabled"))
        has_ad = bool(ad.get("text") or ad.get("photo"))
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "🔴 Turn OFF Ads" if enabled else "🟢 Turn ON Ads",
                callback_data="sudo_ads_toggle"
            )],
            [InlineKeyboardButton("➕ Set / Replace Ad", callback_data="sudo_ads_set")],
            [InlineKeyboardButton("👁️ Preview Ad", callback_data="sudo_ads_preview")],
            [InlineKeyboardButton("🗑️ Remove Ad", callback_data="sudo_ads_clear")],
            [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
        ])
        await query.message.edit_text(
            f"<blockquote>📣 <b><i>{BRAND_NAME} • ADS MANAGER</i></b>\n\n"
            f"📡 Status: <b>{'ACTIVE 🟢' if enabled else 'DISABLED 🔴'}</b>\n"
            f"🖼️ Ad Saved: <b>{'✅ Yes' if has_ad else '❌ No'}</b>"
            f"{' (Photo)' if ad.get('photo') else ''}\n"
            f"🔘 Ad Buttons: <b>{sum(len(r) for r in (ad.get('buttons') or []))}</b>\n"
            f"⏱️ Frequency: <b>Har user ko {ADS_INTERVAL_SECONDS // 60} min mein max 1 baar</b>\n\n"
            "💡 Ad users ko <code>/start</code> ke baad aur owner-reply notice ke saath dikhta hai.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=kb
        )
        await query.answer()

    elif data == "sudo_ads_toggle":
        ad = bot_cache.get("ad") or {"enabled": False, "text": "", "photo": "", "buttons": []}
        if not ad.get("enabled") and not (ad.get("text") or ad.get("photo")):
            await query.answer("Pehle 'Set / Replace Ad' se ad banayein!", show_alert=False)
            return
        ad["enabled"] = not ad.get("enabled", False)
        bot_cache["ad"] = ad
        await persist_config()
        await query.answer(f"Ads {'ON 🟢' if ad['enabled'] else 'OFF 🔴'} kar diye gaye!", show_alert=False)
        query.data = "sudo_ads_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_ads_set":
        admin_states[uid] = {"step": "await_ad_content"}
        await query.message.edit_text(
            f"<blockquote>📣 <b><i>{BRAND_NAME} • SET AD</i></b>\n\n"
            "1️⃣ Apna ad (Text ya Photo + caption) yahan bhejein.\n"
            "2️⃣ Phir ad ke niche lagane wale buttons maange jayenge.\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_ads_preview":
        sent = await send_ad_to_user(client, query.message.chat.id, uid, force=True)
        await query.answer("Preview bhej diya!" if sent else "Pehle ad set karein!", show_alert=False)

    elif data == "sudo_ads_clear":
        bot_cache["ad"] = {"enabled": False, "text": "", "photo": "", "buttons": []}
        await persist_config()
        await query.answer("Ad hata diya gaya!", show_alert=False)
        query.data = "sudo_ads_menu"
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
            f"<b>Current Text Preview:</b>\n<code>{_esc(cur_w)[:700]}</code>\n\n"
            "💡 Variables: <code>{name}</code> (clickable naam), <code>{username}</code>, <code>{id}</code>\n"
            "💡 HTML tags bhi chalte hain (jaise &lt;b&gt;bold&lt;/b&gt;)</blockquote>",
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
        await query.answer("Welcome banner hata diya gaya (Text mode active)!", show_alert=False)
        query.data = "sudo_welcome_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_welcome_reset":
        bot_cache["welcome_msg"] = DEFAULT_WELCOME_MSG
        bot_cache["welcome_photo"] = DEFAULT_WELCOME_PHOTO
        await persist_config()
        await query.answer("Welcome message & banner default par reset ho gaye!", show_alert=False)
        query.data = "sudo_welcome_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_wbtn_menu":
        rows = bot_cache.get("welcome_buttons", [])
        lines = [f"<blockquote>🔘 <b><i>{BRAND_NAME} • WELCOME BUTTONS</i></b>\n"]
        if not rows:
            lines.append("📭 Abhi koi custom button set nahi hai.")
        else:
            for i, r in enumerate(rows, start=1):
                row_txt = " | ".join(
                    f"{b['text']} → {b.get('url') or ('popup: ' + b.get('popup', ''))}" for b in r
                )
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
            "<code>Button Name - https://t.me/allhty4ku</code>\n"
            "<code>Popup Name - popup: Yahan popup text</code>\n\n"
            "Ek hi line mein 2 buttons ke liye <code>|</code> lagayein:\n"
            "<code>📢 Channel - https://t.me/allhty4ku | 💬 Info - popup: Hello</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_wbtn_clear":
        bot_cache["welcome_buttons"] = []
        await persist_config()
        await query.answer("Saare welcome buttons hata diye gaye!", show_alert=False)
        query.data = "sudo_wbtn_menu"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_post_maker":
        admin_states[uid] = {"step": "await_post_content"}
        await query.message.edit_text(
            f"<blockquote>📝 <b><i>{BRAND_NAME} • POST + BUTTONS CREATOR</i></b>\n\n"
            "1️⃣ Pehle woh post (Text, Photo, Video ya Document / HTML post) yahan bhejein jiske niche buttons lagane hain.\n"
            "💡 Text/caption mein <code>{name}</code> ya user ka naam clickable aayega.\n\n"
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
            show_alert=False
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
            await query.answer(f"Removed: {removed.get('title')}", show_alert=False)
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
            await query.answer(f"Admin {target_id} removed!", show_alert=False)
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
        await query.answer(f"{BRAND_NAME} DB Synced!", show_alert=False)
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
            await query.answer(f"Deleted: {removed['keywords'][0]}", show_alert=False)
        else:
            await query.answer("Invalid trigger", show_alert=False)
        query.data = "sudo_triggers"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_add_trigger":
        admin_states[uid] = {"step": "await_keywords"}
        guide = (
            f"<blockquote>➕ <b><i>{BRAND_NAME} • ADD AUTO-REPLY TRIGGER</i></b>\n\n"
            "1️⃣ Pehle trigger keywords comma (<code>,</code>) se alag karke bhejein.\n"
            "<i>Example:</i> <code>price, rate, plan, db</code>\n\n"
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
            f"🔒 FSub Status: <b>{'ON 🟢' if bot_cache.get('fsub_enabled') else 'OFF 🔴'}</b> ({len(bot_cache.get('fsub_channels', []))} ch)\n"
            f"⚡ Active Triggers: <b>{len(bot_cache['triggers'])}</b>\n"
            f"📣 Ads: <b>{'ON 🟢' if (bot_cache.get('ad') or {}).get('enabled') else 'OFF 🔴'}</b>\n"
            f"⏱️ Cooldown Time: <b>{get_cooldown()}s</b></blockquote>"
        )
        await query.message.edit_text(stats_text, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    elif data == "sudo_cooldown":
        cur = get_cooldown()
        btn_rows, row = [], []
        for sec in (3, 5, 10, 30, 60, 120):
            row.append(InlineKeyboardButton(f"{'✅ ' if sec == cur else ''}{sec}s", callback_data=f"sudo_cd_{sec}"))
            if len(row) == 3:
                btn_rows.append(row)
                row = []
        if row:
            btn_rows.append(row)
        btn_rows.append([InlineKeyboardButton("✏️ Custom Seconds", callback_data="sudo_cd_custom")])
        btn_rows.append([InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")])
        await query.message.edit_text(
            f"<blockquote>⏱️ <b><i>{BRAND_NAME} • COOLDOWN SETTINGS</i></b>\n\n"
            f"📌 Current: <b>{cur}s</b>\n"
            "💡 Ek user ko \"Message Seen &amp; Sent\" notice itne second ke gap par milta hai.\n\n"
            "👇 Naya time chunein:</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(btn_rows)
        )
        await query.answer()

    elif data == "sudo_cd_custom":
        admin_states[uid] = {"step": "await_cooldown_value"}
        await query.message.edit_text(
            f"<blockquote>✏️ <b><i>{BRAND_NAME} • CUSTOM COOLDOWN</i></b>\n\n"
            "Seconds likhkar bhejein (1 se 3600 ke beech). Example: <code>15</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data.startswith("sudo_cd_"):
        try:
            value = int(data.replace("sudo_cd_", ""))
        except ValueError:
            await query.answer("Invalid value", show_alert=False)
            return
        bot_cache["cooldown"] = max(1, min(value, 3600))
        await persist_config()
        await query.answer(f"Cooldown {bot_cache['cooldown']}s set ho gaya!", show_alert=False)
        query.data = "sudo_cooldown"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_magic_menu":
        n = len(bot_cache.get("magic_buttons", []))
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Magic Button", callback_data="sudo_mb_add")],
            [InlineKeyboardButton(f"📋 Manage Buttons ({n})", callback_data="sudo_mb_list")],
            [InlineKeyboardButton("🔙 Back to DarkFlix Sudo", callback_data="sudo_home")]
        ])
        await query.message.edit_text(
            f"<blockquote>🪄 <b><i>{BRAND_NAME} • MAGIC BUTTON</i></b>\n\n"
            f"🔘 Saved Buttons: <b>{n}</b>\n\n"
            "💡 Yahan se aap bot ke kisi bhi message ya panel mein koi bhi random button "
            "(link ya popup wala) jod sakte hain.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=kb
        )
        await query.answer()

    elif data == "sudo_mb_add":
        kb = [[InlineKeyboardButton(label, callback_data=f"sudo_mbt_{key}")] for key, label in MAGIC_TARGETS]
        kb.append([InlineKeyboardButton("🔙 Back", callback_data="sudo_magic_menu")])
        await query.message.edit_text(
            f"<blockquote>🪄 <b><i>{BRAND_NAME} • BUTTON KAHAN LAGANA HAI?</i></b>\n\n"
            "👇 Jis jagah button chahiye wo chunein:</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(kb)
        )
        await query.answer()

    elif data.startswith("sudo_mbt_"):
        key = data.replace("sudo_mbt_", "")
        labels = dict(MAGIC_TARGETS)
        if key not in labels:
            await query.answer("Invalid target", show_alert=False)
            return
        admin_states[uid] = {"step": "await_magic_button", "target": key}
        await query.message.edit_text(
            f"<blockquote>🪄 <b><i>{BRAND_NAME} • NEW MAGIC BUTTON</i></b>\n\n"
            f"📍 Jagah: <b>{labels[key]}</b>\n\n"
            "Format (har line = nayi row):\n"
            "🔗 Link: <code>Button Name - https://t.me/allhty4ku</code>\n"
            "💬 Popup: <code>Button Name - popup: Yahan popup ka text</code>\n"
            "Ek line mein 2 buttons: <code>A - https://x.com | B - popup: Hello</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_mb_list":
        items = bot_cache.get("magic_buttons", [])
        labels = dict(MAGIC_TARGETS)
        if not items:
            await query.message.edit_text(
                f"<blockquote>🪄 <b><i>{BRAND_NAME} • MAGIC BUTTONS</i></b>\n\n"
                "📭 Abhi koi magic button nahi hai.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("➕ Add Magic Button", callback_data="sudo_mb_add")],
                    [InlineKeyboardButton("🔙 Back", callback_data="sudo_magic_menu")]
                ])
            )
            await query.answer()
            return
        lines = [f"<blockquote>🪄 <b><i>{BRAND_NAME} • MAGIC BUTTONS ({len(items)})</i></b>\n"]
        kb = []
        for i, b in enumerate(items, start=1):
            kind_txt = f"popup: {b['popup']}" if b.get("popup") else b.get("url", "")
            lines.append(
                f"<b>{i}.</b> {_esc(b['text'])} → <code>{_esc(kind_txt)[:60]}</code>\n"
                f"   📍 {labels.get(b.get('target'), b.get('target'))}"
            )
            kb.append([InlineKeyboardButton(f"🗑️ Remove #{i}: {b['text'][:16]}", callback_data=f"sudo_mbd_{b['id']}")])
        lines.append("</blockquote>")
        kb.append([InlineKeyboardButton("🔙 Back", callback_data="sudo_magic_menu")])
        await query.message.edit_text(
            "\n".join(lines),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(kb)
        )
        await query.answer()

    elif data.startswith("sudo_mbd_"):
        bid = data.replace("sudo_mbd_", "")
        before = len(bot_cache.get("magic_buttons", []))
        bot_cache["magic_buttons"] = [b for b in bot_cache.get("magic_buttons", []) if b.get("id") != bid]
        if len(bot_cache["magic_buttons"]) != before:
            await persist_config()
            await query.answer("Magic button hata diya gaya!", show_alert=False)
        else:
            await query.answer("Button pehle hi hata hua hai", show_alert=False)
        query.data = "sudo_mb_list"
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


# ==================== ADMIN WIZARD INPUT HANDLER ====================
@Client.on_message(filters.private & dynamic_admin_filter & ~filters.reply)
async def handle_admin_wizard_inputs(client: Client, message: Message):
    global MONGO_URI, _mongo_client, _config_col, _users_col
    uid = message.from_user.id
    state = admin_states.get(uid)
    if not state:
        return

    step = state.get("step")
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

    elif step == "await_premium_emojis":
        html_src = ""
        if message.text:
            html_src = message.text.html or ""
        elif message.caption:
            html_src = message.caption.html or ""
        found = re.findall(r'<emoji id="(\d+)">(.*?)</emoji>', html_src, flags=re.DOTALL)
        if not found:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Premium Emoji Nahi Mila</i></b>\n\n"
                "Message mein premium/3D emoji hone chahiye (normal emoji nahi). Dobara bhejein.</blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        added = []
        for emoji_id, ch in found:
            key = ch.replace("\ufe0f", "").strip()
            if not key:
                continue
            bot_cache["premium_emojis"][key] = emoji_id
            if key not in added:
                added.append(key)
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • 3D Emojis Saved!</i></b>\n\n"
            f"🎨 Added/Updated: <b>{len(added)}</b>\n"
            f"🧩 {' '.join(added)}\n"
            f"📚 Total Saved: <b>{len(bot_cache['premium_emojis'])}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    elif step == "await_ad_content":
        ad_text = ""
        ad_photo = ""
        if message.photo:
            ad_photo = message.photo.file_id
            ad_text = admin_html_text(message.caption)
        elif message.text:
            ad_text = admin_html_text(message.text)
        else:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Text Ya Photo Bhejein</i></b></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        admin_states[uid] = {"step": "await_ad_buttons", "text": ad_text, "photo": ad_photo}
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Ad Buttons Bhejein</i></b>\n\n"
            "Format:\n"
            "<code>🔥 Visit - https://t.me/allhty4ku</code>\n"
            "<code>💬 Info - popup: Yahan popup text</code>\n"
            "<i>(Ek line mein 2 buttons ke liye <code>|</code> use karein)</i>\n\n"
            "⚡ Bina button ke save karne ke liye <code>skip</code> likhein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    elif step == "await_ad_buttons" and message.text:
        raw_btn = message.text.strip()
        rows = [] if raw_btn.lower() == "skip" else parse_buttons_text(raw_btn)
        if raw_btn.lower() != "skip" and not rows:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Button Bhejein</i></b>\n\n"
                "Format: <code>Text - https://link</code> ya <code>skip</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        bot_cache["ad"] = {
            "enabled": True,
            "text": state.get("text", ""),
            "photo": state.get("photo", ""),
            "buttons": rows
        }
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Ad Saved &amp; Activated!</i></b>\n\n"
            f"🔘 Buttons: <b>{sum(len(r) for r in rows)}</b>\n"
            "👁️ Preview ke liye Ads menu mein <b>Preview Ad</b> dabayein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    elif step == "await_cooldown_value" and message.text:
        raw_val = message.text.strip().lower().replace("s", "").strip()
        if not raw_val.isdigit() or not (1 <= int(raw_val) <= 3600):
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Seconds Bhejein</i></b>\n\n"
                "1 se 3600 ke beech koi number likhein. Example: <code>15</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        bot_cache["cooldown"] = int(raw_val)
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Cooldown Updated!</i></b>\n\n"
            f"⏱️ Naya Cooldown: <b>{get_cooldown()}s</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    elif step == "await_magic_button" and message.text:
        target = state.get("target")
        items = parse_magic_text(message.text)
        if not items:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Format Bhejein</i></b>\n\n"
                "<code>Button Name - https://link</code>\n"
                "ya <code>Button Name - popup: text</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        for it in items:
            it["target"] = target
        bot_cache.setdefault("magic_buttons", []).extend(items)
        await persist_config()
        admin_states.pop(uid, None)
        await message.reply(
            f"<blockquote>🪄 <b><i>{BRAND_NAME} • Magic Button Added!</i></b>\n\n"
            f"✅ Buttons Added: <b>{len(items)}</b>\n"
            f"📍 Jagah: <b>{dict(MAGIC_TARGETS).get(target, target)}</b></blockquote>",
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
        try:
            ok, err_detail, live_client = await asyncio.wait_for(
                asyncio.to_thread(_test_mongo_connection_sync, fixed_uri),
                timeout=12.0
            )
        except asyncio.TimeoutError:
            ok, live_client = False, None
            err_detail = "Timeout - Atlas Network Access mein 0.0.0.0/0 allow karein"

        if ok:
            MONGO_URI = fixed_uri
            os.environ["MONGO_URI"] = fixed_uri
            _adopt_mongo_client(live_client)
            try:
                await checking_msg.edit_text(
                    f"<blockquote>⚡ <b><i>{BRAND_NAME} • Connected! Settings Load Ho Rahi Hain...</i></b></blockquote>",
                    parse_mode=enums.ParseMode.HTML
                )
            except Exception:
                pass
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
        raw_html = admin_html_text(message.text)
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
        if message.text:
            kind, html_src = "text", admin_html_text(message.text)
        else:
            kind = "media"
            html_src = admin_html_text(message.caption) if message.caption else None
        admin_states[uid] = {
            "step": "await_post_buttons",
            "chat_id": message.chat.id,
            "msg_id": message.id,
            "kind": kind,
            "html": html_src
        }
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Ab Is Post Ke Niche Lagane Wale Buttons Bhejein</i></b>\n\n"
            "Format:\n"
            "<code>🎬 Watch / Join - https://t.me/allhty4ku</code>\n"
            "<code>💬 Info - popup: Yahan popup text</code>\n"
            "<i>(Ek hi line mein 2 buttons ke liye <code>|</code> use karein)</i>\n\n"
            "⚡ Bina button ke <code>skip</code> likhein.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    elif step == "await_post_buttons" and message.text:
        raw_btn = message.text.strip()
        is_skip = raw_btn.lower() == "skip"
        parsed_rows = [] if is_skip else parse_buttons_text(raw_btn)
        if not is_skip and not parsed_rows:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Button Bhejein</i></b>\n\n"
                "Format: <code>Text - https://link</code> ya <code>skip</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        markup = build_markup_from_rows(parsed_rows)
        st = dict(state)
        admin_states.pop(uid, None)
        try:
            await send_post_to_chat(
                client, uid, st["kind"], st["html"], st["chat_id"], st["msg_id"], markup,
                uid=uid, name=_display_name(message.from_user), username=message.from_user.username
            )
        except Exception as e:
            return await message.reply(
                f"<blockquote>❌ <b><i>{BRAND_NAME} • Post Nahi Ban Paya</i></b>\n\n"
                "HTML tags check karein (har <code>&lt;b&gt;</code> ka <code>&lt;/b&gt;</code> hona chahiye).\n"
                f"🧾 <code>{_esc(str(e))[:200]}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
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
        _fwd_u = getattr(message, "forward_from", None) or getattr(
            getattr(message, "forward_origin", None), "sender_user", None
        )
        if _fwd_u is not None:
            new_id = getattr(_fwd_u, "id", None)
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
        raw_msgs = [m.strip() for m in admin_html_text(message.text).split("||") if m.strip()]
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
        if message.text:
            kind, html_src = "text", admin_html_text(message.text)
        else:
            kind = "media"
            html_src = admin_html_text(message.caption) if message.caption else None
        admin_states[uid] = {
            "step": "await_broadcast_buttons",
            "chat_id": message.chat.id,
            "msg_id": message.id,
            "kind": kind,
            "html": html_src
        }
        await message.reply(
            f"<blockquote>🔘 <b><i>{BRAND_NAME} • Broadcast Buttons (Optional)</i></b>\n\n"
            "Agar broadcast ke niche buttons lagane hain toh bhejein:\n"
            "<code>🎬 Join DarkFlix - https://t.me/allhty4ku</code>\n"
            "<code>💬 Info - popup: Yahan popup text</code>\n\n"
            "💡 Text mein <code>{name}</code> likhne par har user ka naam clickable aayega.\n"
            "⚡ Bina button ke <code>skip</code> likhein.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    elif step == "await_broadcast_buttons" and message.text:
        raw_btn = message.text.strip()
        is_skip = raw_btn.lower() == "skip"
        parsed_rows = [] if is_skip else parse_buttons_text(raw_btn)
        if not is_skip and not parsed_rows:
            return await message.reply(
                f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Valid Button Bhejein</i></b>\n\n"
                "Format: <code>Text - https://link</code> ya <code>skip</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
        markup = build_markup_from_rows(parsed_rows)
        st = dict(state)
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
                await send_post_to_chat(
                    client, target_uid, st["kind"], st["html"], st["chat_id"], st["msg_id"], markup,
                    uid=target_uid, name=known_user_names.get(target_uid)
                )
                sent_count += 1
                await asyncio.sleep(0.08)
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)
                try:
                    await send_post_to_chat(
                        client, target_uid, st["kind"], st["html"], st["chat_id"], st["msg_id"], markup,
                        uid=target_uid, name=known_user_names.get(target_uid)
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
        _spawn(log_event(
            client,
            "📢",
            "BROADCAST COMPLETED",
            user=message.from_user,
            fields=[
                ("✅ Delivered", f"<b>{sent_count}</b>"),
                ("⚠️ Failed", f"<b>{failed_count}</b>"),
                ("👥 Total Target", f"<b>{len(users)}</b>"),
            ]
        ))


# ==================== USER & MAGIC CALLBACKS ====================
@Client.on_callback_query(filters.regex("^user_verify_fsub$"))
async def verify_user_fsub_cb(client: Client, query: CallbackQuery):
    if not query.from_user or _is_self_or_bot_message(query):
        return
    uid = query.from_user.id
    missing = await check_user_fsub(client, uid)
    if missing:
        await query.answer("❌ Pehle upar diye gaye saare channels join karein!", show_alert=True)
        return
    await query.answer("✅ Verified!", show_alert=False)
    try:
        await query.message.delete()
    except Exception:
        pass
    _spawn(log_event(client, "✅", "USER VERIFIED FSUB", user=query.from_user))
    await send_welcome_to_user(client, query.message, query.from_user)


@Client.on_callback_query(filters.regex("^user_info$"))
async def user_info_cb(client: Client, query: CallbackQuery):
    u = query.from_user
    name = _display_name(u) if u else "User"
    uid = getattr(u, "id", 0)
    await query.answer(f"👤 {name} • 🆔 {uid} • {MAIN_CHANNEL}", show_alert=False)


@Client.on_callback_query(filters.regex("^pop_"))
async def inline_popup_cb(client: Client, query: CallbackQuery):
    pid = query.data.replace("pop_", "", 1)
    pop_text = (bot_cache.get("_inline_popups") or {}).get(pid) or f"{BRAND_NAME} • Info"
    u = query.from_user
    rendered = render_user_vars(pop_text, getattr(u, "id", 0), _display_name(u), getattr(u, "username", None))
    clean_pop = re.sub(r"<[^>]+>", "", rendered)
    await query.answer(clean_pop, show_alert=True)


@Client.on_callback_query(filters.regex("^mb_"))
async def magic_button_cb(client: Client, query: CallbackQuery):
    bid = query.data.replace("mb_", "", 1)
    btn = next((b for b in bot_cache.get("magic_buttons", []) if b.get("id") == bid), None)
    if not btn:
        await query.answer("Button expire ya remove ho chuka hai.", show_alert=False)
        return
    u = query.from_user
    if btn.get("popup"):
        rendered = render_user_vars(btn["popup"], getattr(u, "id", 0), _display_name(u), getattr(u, "username", None))
        await query.answer(re.sub(r"<[^>]+>", "", rendered), show_alert=True)
    elif btn.get("url"):
        await query.answer(url=btn["url"])
    else:
        await query.answer("Done!", show_alert=False)


# ==================== TRIGGER & USER FORWARDING HELPER ====================
async def forward_message_to_admins(client: Client, message: Message, user_id: int, matched_kw: str | None = None):
    user = message.from_user
    uname_html = username_html(user) if (user and user.username) else "No Username"
    preview_txt = _esc((message.text or message.caption or "[Media/File]")[:500])

    for adm_id in get_all_admin_ids(client):
        try:
            header_txt = (
                f"<blockquote>⚡ <b><i>{BRAND_NAME} • Trigger Matched</i></b>\n"
                f"🔑 Keyword: <code>{_esc(matched_kw)}</code>\n"
                f"👤 User: {mention_html(user)} • {uname_html}\n"
                f"🆔 User ID: <code>{user_id}</code>\n"
                f"💬 Message: <code>{preview_txt}</code></blockquote>"
                if matched_kw
                else (
                    f"<blockquote>💬 <b><i>{BRAND_NAME} • User Message</i></b>\n"
                    f"👤 User: {mention_html(user)} • {uname_html}\n"
                    f"🆔 User ID: <code>{user_id}</code></blockquote>"
                )
            )
            info_msg = await client.send_message(
                adm_id,
                header_txt,
                parse_mode=enums.ParseMode.HTML,
                disable_web_page_preview=True
            )
            message_memory[(adm_id, info_msg.id)] = user_id

            try:
                fwd = await message.forward(adm_id)
                message_memory[(adm_id, fwd.id)] = user_id
            except Exception:
                copied = await message.copy(adm_id)
                message_memory[(adm_id, copied.id)] = user_id
        except Exception as e:
            print(f"[Forward Error -> {adm_id}]: {e}")


# ==================== STRICT USER MESSAGES, FSUB & TRIGGERS ====================
@Client.on_message(filters.private & ~dynamic_admin_filter & ~filters.command(["start", "sudo", "cancel"]))
async def strict_user_message_handler(client: Client, message: Message):
    if _is_self_or_bot_message(message):
        return

    user = message.from_user
    if not user:
        return
    user_id = user.id

    if not bot_cache["mongo_ready"] and MONGO_URI:
        _spawn(init_mongo_cache())

    _spawn(track_user_async(user_id, _display_name(user), user.username))
    _spawn(react_random(client, message))

    missing_fsub = await check_user_fsub(client, user_id)
    if missing_fsub:
        await message.reply(
            fsub_prompt_text(user),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=build_fsub_keyboard(missing_fsub)
        )
        _spawn(log_event(client, "🔒", "USER MESSAGE BLOCKED (FSUB)", user=user, body=message.text or message.caption or "[Media]"))
        return

    matched_kw = None
    trigger_msgs = None
    raw_input = message.text or message.caption or ""
    if raw_input and not raw_input.startswith("/"):
        found_trig = find_trigger(raw_input)
        if found_trig:
            matched_kw, trigger_msgs = found_trig

    _spawn(forward_message_to_admins(client, message, user_id, matched_kw=matched_kw))

    if trigger_msgs:
        _spawn(send_trigger_replies(client, message, trigger_msgs))

    _spawn(log_event(
        client,
        "⚡" if matched_kw else "📩",
        "TRIGGER AUTO-REPLY SENT" if matched_kw else "USER MESSAGE RECEIVED",
        user=user,
        fields=[("🔑 Match", f"<code>{_esc(matched_kw)}</code>")] if matched_kw else None,
        body=raw_input or "[Media/File]"
    ))

    try:
        current_time = time.time()
        cd_sec = get_cooldown()
        if current_time - user_cooldowns.get(user_id, 0) >= cd_sec:
            notice_markup = build_markup_from_rows(magic_rows("notice"))
            notice_msg = await message.reply(
                f"<blockquote>✨ <b><i>{BRAND_NAME} • Owner Will Reply Soon</i></b>.. 💎\n"
                f"📺 <code>{MAIN_CHANNEL}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=notice_markup
            )
            user_cooldowns[user_id] = current_time
            delete_later(notice_msg, AUTO_DELETE_SECONDS)
            _spawn(send_ad_to_user(client, message.chat.id, user_id,
                                   name=_display_name(user), username=user.username))

        if len(message_memory) > MAX_MEMORY_LIMIT:
            for key in list(message_memory.keys())[:1000]:
                del message_memory[key]
        if len(user_cooldowns) > MAX_MEMORY_LIMIT:
            for key in list(user_cooldowns.keys())[:1000]:
                del user_cooldowns[key]

    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} Error</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )


@Client.on_message(filters.private & dynamic_admin_filter & filters.reply)
async def reply_to_user(client: Client, message: Message):
    if _is_self_or_bot_message(message):
        return
    replied_msg = message.reply_to_message
    if not replied_msg:
        return await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Reply Required</i></b>\n\n"
            "Kisi user ke message par reply karke message bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    user_id = message_memory.get((message.chat.id, replied_msg.id))
    if not user_id and replied_msg.forward_from:
        user_id = replied_msg.forward_from.id
    if not user_id:
        return await message.reply(
            f"<blockquote>❌ <b><i>{BRAND_NAME} • User ID Not Detected</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    try:
        u_name = known_user_names.get(user_id) or "User"
        if message.text:
            rendered_reply = render_user_vars(admin_html_text(message.text), user_id, u_name)
            await client.send_message(
                user_id, rendered_reply, parse_mode=enums.ParseMode.HTML, disable_web_page_preview=False
            )
        elif message.caption:
            rendered_cap = render_user_vars(admin_html_text(message.caption), user_id, u_name)
            await client.copy_message(
                chat_id=user_id, from_chat_id=message.chat.id, message_id=message.id,
                caption=rendered_cap, parse_mode=enums.ParseMode.HTML
            )
        else:
            await message.copy(user_id)

        await message.reply(
            f"<blockquote>✅ <b><i>{BRAND_NAME} • Delivered</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
        _spawn(log_event(
            client,
            "📤",
            "ADMIN REPLIED TO USER",
            user=message.from_user,
            fields=[("🎯 Target User", f"{mention_by_id(user_id, u_name)} (<code>{user_id}</code>)")],
            body=message.text or message.caption or "[Media Reply]"
        ))
    except Exception as e:
        safe_err = re.sub(r"[<>]", "", str(e))
        await message.reply(
            f"<blockquote>⚠️ <b><i>{BRAND_NAME} • Error Sending to User</i></b>\n\n<code>{safe_err}</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )
