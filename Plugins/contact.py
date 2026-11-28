import asyncio
import os
import re
import time
from urllib.parse import quote_plus, urlsplit, urlunsplit
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, InputUserDeactivated
from pyrogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from pymongo import MongoClient
from config import ADMIN

MONGO_URI = os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI") or ""
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "tg_contact_bot")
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


ADMIN_IDS = _normalize_admins(ADMIN)
PRIMARY_ADMIN = ADMIN_IDS[0] if ADMIN_IDS else ADMIN
admin_filter = filters.user(ADMIN_IDS) if ADMIN_IDS else filters.user(ADMIN)

# RAM memory dictionaries
user_cooldowns = {}
message_memory = {}
admin_states = {}  # tracks active wizard steps for ADMIN
known_users_set = set()

# Constants
DEFAULT_COOLDOWN = 300  # 5 minutes in seconds
MAX_MEMORY_LIMIT = 100

DEFAULT_TRIGGERS = [
    {
        "keywords": ["price", "prize", "rate", "kitne ka", "cost", "kya hai eska", "kya price"],
        "messages": [
            "<blockquote>💎 <b><i>Pricing &amp; Plans Info</i></b>\n\n⚡ Har item/plan ki detail ke liye exact naam likh kar bhejein.</blockquote>",
            "<blockquote>💳 <b><i>Quick Guide</i></b>\n\n🔥 Apna sawal yahan bhej dein, owner jald hi best rate ke saath reply karenge.</blockquote>"
        ]
    },
    {
        "keywords": ["hai kya", "available", "stock", "ye chiz hai", "mil jayega"],
        "messages": [
            "<blockquote>✨ <b><i>Availability Check</i></b>\n\n🚀 Jo item aapko chahiye uska poora naam likh kar bhejein.</blockquote>",
            "<blockquote>👑 <b><i>Live Support</i></b>\n\n💬 Aapka message owner ko mil jayega aur jald update diya jayega.</blockquote>"
        ]
    }
]

# In-memory cache (synced with MongoDB so message handling stays lightweight)
bot_cache = {
    "cooldown": DEFAULT_COOLDOWN,
    "triggers": [dict(t) for t in DEFAULT_TRIGGERS],
    "mongo_ready": False
}

# Lazy MongoDB connection (low overhead)
_mongo_client = None
_config_col = None
_users_col = None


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
    client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    try:
        client.admin.command("ping")
        return True, "OK"
    except Exception as e:
        return False, str(e)
    finally:
        client.close()


# Startup par agar pehle kabhi /sudo se DB URL save kiya ho toh load karein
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
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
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
            "cooldown": DEFAULT_COOLDOWN,
            "triggers": DEFAULT_TRIGGERS
        }
        cfg_col.insert_one(doc)

    bot_cache["cooldown"] = doc.get("cooldown", DEFAULT_COOLDOWN)
    bot_cache["triggers"] = doc.get("triggers", [dict(t) for t in DEFAULT_TRIGGERS])
    bot_cache["mongo_ready"] = True

    if usr_col is not None:
        for u in usr_col.find({}, {"_id": 1}):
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
                "cooldown": bot_cache["cooldown"],
                "triggers": bot_cache["triggers"]
            }
        },
        upsert=True
    )
    bot_cache["mongo_ready"] = True


def _sync_register_user(uid: int):
    _, usr_col = get_collections()
    if usr_col is None or not uid or uid in ADMIN_IDS:
        return
    usr_col.update_one(
        {"_id": uid},
        {"$setOnInsert": {"_id": uid, "joined_at": int(time.time())}},
        upsert=True
    )
    bot_cache["mongo_ready"] = True


async def init_mongo_cache():
    try:
        await asyncio.to_thread(_sync_load_from_mongo)
    except Exception:
        pass


async def persist_config():
    try:
        await asyncio.to_thread(_sync_save_config)
    except Exception:
        pass


async def track_user_async(uid: int):
    if not uid or uid in ADMIN_IDS:
        return
    if uid in known_users_set:
        return
    known_users_set.add(uid)
    try:
        await asyncio.to_thread(_sync_register_user, uid)
    except Exception:
        pass


def sudo_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ Auto-Replies", callback_data="sudo_triggers"),
            InlineKeyboardButton("➕ Add Trigger", callback_data="sudo_add_trigger")
        ],
        [
            InlineKeyboardButton("📢 Broadcast", callback_data="sudo_broadcast"),
            InlineKeyboardButton("📊 Bot Stats", callback_data="sudo_stats")
        ],
        [
            InlineKeyboardButton("⏱️ Cooldown Toggle", callback_data="sudo_cooldown"),
            InlineKeyboardButton("🔄 Sync DB", callback_data="sudo_sync")
        ],
        [
            InlineKeyboardButton("🗄️ Set DB", callback_data="sudo_set_db"),
            InlineKeyboardButton("❌ Close Panel", callback_data="sudo_close")
        ]
    ])


def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 Back to Sudo Panel", callback_data="sudo_home")]
    ])


@Client.on_message(filters.private & filters.command("start") & admin_filter)
async def admin_start_cmd(client: Client, message: Message):
    admin_states.pop(PRIMARY_ADMIN, None)
    await message.reply(
        "<blockquote>👑 <b><i>Admin Panel Ready</i></b>\n\n"
        "🎛️ Sudo options ke liye <code>/sudo</code> bhejein.</blockquote>",
        parse_mode=enums.ParseMode.HTML,
        reply_markup=sudo_keyboard()
    )


@Client.on_message(filters.private & filters.command("sudo") & admin_filter)
async def open_sudo_panel(client: Client, message: Message):
    admin_states.pop(PRIMARY_ADMIN, None)
    if not bot_cache["mongo_ready"]:
        await init_mongo_cache()
    db_status = "🟢 MongoDB Connected" if bot_cache["mongo_ready"] else "🟡 Memory Fallback (Check MONGO_URI)"
    text = (
        "<blockquote>👑 <b><i>ADVANCE SUDO CONTROL PANEL</i></b>\n"
        f"🗄️ Status: <b>{db_status}</b>\n\n"
        "✨ Render sirf live runtime ke liye, data MongoDB mein safe.</blockquote>"
    )
    await message.reply(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())


@Client.on_callback_query(filters.regex("^sudo_") & admin_filter)
async def handle_sudo_callbacks(client: Client, query: CallbackQuery):
    data = query.data

    if data == "sudo_home":
        admin_states.pop(PRIMARY_ADMIN, None)
        text = (
            "<blockquote>👑 <b><i>ADVANCE SUDO CONTROL PANEL</i></b>\n\n"
            "✨ Apna action niche buttons se chunein:</blockquote>"
        )
        await query.message.edit_text(text, parse_mode=enums.ParseMode.HTML, reply_markup=sudo_keyboard())
        await query.answer()

    elif data == "sudo_set_db":
        admin_states[PRIMARY_ADMIN] = {"step": "await_db_uri"}
        await query.message.edit_text(
            "<blockquote>🗄️ <b><i>SET &amp; CHECK DATABASE URL</i></b>\n\n"
            "✨ Apna MongoDB URL bhejein—agar format mein koi chhoti kami hogi toh bot khud fix karke check karega.\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=back_keyboard()
        )
        await query.answer()

    elif data == "sudo_sync":
        await init_mongo_cache()
        await query.answer("MongoDB cache synced!", show_alert=True)
        query.data = "sudo_stats"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_triggers":
        triggers = bot_cache["triggers"]
        if not triggers:
            await query.message.edit_text(
                "<blockquote>📭 <b><i>Koi Trigger Saved Nahi Hai</i></b>\n\n➕ Naya trigger add karne ke liye 'Add Trigger' dabayein.</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=back_keyboard()
            )
            await query.answer()
            return

        lines = ["<blockquote>⚡ <b><i>SAVED AUTO-REPLY TRIGGERS</i></b>\n"]
        buttons = []
        for idx, item in enumerate(triggers, start=1):
            kw_preview = ", ".join(item["keywords"][:4])
            msg_count = len(item["messages"])
            lines.append(f"<b>{idx}.</b> <code>{kw_preview}</code> — <i>{msg_count} msg(s)</i>")
            buttons.append([
                InlineKeyboardButton(f"🗑️ Delete #{idx}", callback_data=f"sudo_del_{idx - 1}")
            ])
        lines.append("\n👇 Kisi trigger ko hatane ke liye button dabayein:</blockquote>")
        buttons.append([InlineKeyboardButton("🔙 Back to Sudo Panel", callback_data="sudo_home")])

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
        admin_states[PRIMARY_ADMIN] = {"step": "await_keywords"}
        guide = (
            "<blockquote>➕ <b><i>ADD NEW AUTO-REPLY TRIGGER</i></b>\n\n"
            "1️⃣ Pehle trigger keywords comma (<code>,</code>) se alag karke bhejein.\n"
            "<i>Example:</i> <code>price, rate, kitne ka</code>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>"
        )
        await query.message.edit_text(guide, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    elif data == "sudo_broadcast":
        admin_states[PRIMARY_ADMIN] = {"step": "await_broadcast"}
        b_text = (
            "<blockquote>📢 <b><i>BROADCAST MESSAGE</i></b>\n\n"
            "✍️ Jo message sabhi users ko bhejna hai, woh abhi send ya forward karein.\n"
            f"👥 Total Users: <b>{len(known_users_set)}</b>\n\n"
            "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>"
        )
        await query.message.edit_text(b_text, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    elif data == "sudo_stats":
        db_label = "Connected ✅" if bot_cache["mongo_ready"] else "Not Connected ⚠️"
        stats_text = (
            "<blockquote>📊 <b><i>BOT LIVE STATISTICS</i></b>\n\n"
            f"🗄️ MongoDB: <b>{db_label}</b>\n"
            f"👥 Total Users: <b>{len(known_users_set)}</b>\n"
            f"⚡ Active Triggers: <b>{len(bot_cache['triggers'])}</b>\n"
            f"⏱️ Cooldown Time: <b>{bot_cache['cooldown']}s</b>\n"
            f"💾 Active Replies Map: <b>{len(message_memory)}</b></blockquote>"
        )
        await query.message.edit_text(stats_text, parse_mode=enums.ParseMode.HTML, reply_markup=back_keyboard())
        await query.answer()

    elif data == "sudo_cooldown":
        current_cd = bot_cache["cooldown"]
        bot_cache["cooldown"] = 60 if current_cd == 300 else (0 if current_cd == 60 else 300)
        await persist_config()
        await query.answer(f"Cooldown set to {bot_cache['cooldown']}s", show_alert=True)
        query.data = "sudo_stats"
        await handle_sudo_callbacks(client, query)

    elif data == "sudo_close":
        admin_states.pop(PRIMARY_ADMIN, None)
        await query.message.edit_text("<blockquote>🔒 <b><i>Sudo Panel Closed.</i></b></blockquote>", parse_mode=enums.ParseMode.HTML)
        await query.answer()


@Client.on_message(filters.command("cancel") & admin_filter)
async def cancel_admin_state(client: Client, message: Message):
    if admin_states.pop(PRIMARY_ADMIN, None):
        await message.reply(
            "<blockquote>🛑 <b><i>Action Cancelled.</i></b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )


@Client.on_message(filters.private & admin_filter & ~filters.reply)
async def handle_admin_wizard_inputs(client: Client, message: Message):
    global MONGO_URI, _mongo_client, _config_col, _users_col
    state = admin_states.get(PRIMARY_ADMIN)
    if not state:
        return

    step = state.get("step")

    if step == "await_db_uri" and message.text:
        raw_input = message.text.strip()
        admin_states.pop(PRIMARY_ADMIN, None)

        try:
            await message.delete()
        except Exception:
            pass

        checking_msg = await message.reply(
            "<blockquote>🔍 <b><i>DB URL Check Ho Raha Hai...</i></b>\n\n"
            "✨ Format aur MongoDB connection verify kiya ja raha hai, kripya thoda rukhein...</blockquote>",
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
                f"<blockquote>💖 <b><i>DB Bilkul Sahi &amp; Connected Hai!</i></b>\n\n"
                f"🌸 Aapka MongoDB database safaltapoorvak jud gaya hai aur bot ab live sync ke saath ready hai!{fix_line}</blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )
        else:
            fix_line = (
                "\n🛠️ <b>Auto-Fix Try Kiya:</b> " + ", ".join(fixes)
                if fixes
                else ""
            )
            short_err = str(err_detail).splitlines()[0][:140]
            await checking_msg.edit_text(
                f"<blockquote>💔 <b><i>DB URL Sahi Nahi Hai!</i></b>\n\n"
                f"⚠️ Connection nahi ho paya—kripya URL, username/password, ya MongoDB Atlas Network Access (<code>0.0.0.0/0</code>) check karein.{fix_line}\n"
                f"🧾 <b>Wajah:</b> <code>{short_err}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML,
                reply_markup=sudo_keyboard()
            )

    elif step == "await_keywords" and message.text:
        kws = [k.strip().lower() for k in message.text.split(",") if k.strip()]
        if not kws:
            return await message.reply("⚠️ Kam se kam ek valid keyword bhejein.")
        admin_states[PRIMARY_ADMIN] = {"step": "await_messages", "keywords": kws}
        await message.reply(
            "<blockquote>✍️ <b><i>Ab Auto-Reply Messages Bhejein</i></b>\n\n"
            "• Ek hi message bhejna ho toh seedha likh dein.\n"
            "• Multiple messages bhejne ho toh <code>||</code> se alag karke likhein.\n\n"
            "<i>Example:</i>\n"
            "<code>💎 Pehla message yahan || 🔥 Doosra message yahan</code></blockquote>",
            parse_mode=enums.ParseMode.HTML
        )

    elif step == "await_messages" and message.text:
        raw_msgs = [m.strip() for m in message.text.split("||") if m.strip()]
        if not raw_msgs:
            return await message.reply("⚠️ Kam se kam ek message text bhejein.")
        formatted_msgs = [
            f"<blockquote>✨ <b><i>Auto Reply</i></b>\n\n{m}</blockquote>" if "<blockquote" not in m.lower() else m
            for m in raw_msgs
        ]
        kws = state["keywords"]
        bot_cache["triggers"].append({
            "keywords": kws,
            "messages": formatted_msgs
        })
        await persist_config()
        admin_states.pop(PRIMARY_ADMIN, None)
        await message.reply(
            f"<blockquote>✅ <b><i>Trigger Saved to MongoDB!</i></b>\n\n"
            f"🔑 Keywords: <code>{', '.join(kws)}</code>\n"
            f"💬 Messages Added: <b>{len(formatted_msgs)}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )

    elif step == "await_broadcast":
        admin_states.pop(PRIMARY_ADMIN, None)
        users = list(known_users_set)
        if not users:
            return await message.reply("⚠️ Abhi broadcast ke liye koi user saved nahi hai.")

        status_msg = await message.reply(f"<blockquote>🚀 <b><i>Broadcasting to {len(users)} users...</i></b></blockquote>", parse_mode=enums.ParseMode.HTML)
        sent_count = 0
        failed_count = 0

        for uid in users:
            try:
                await message.copy(uid)
                sent_count += 1
                await asyncio.sleep(0.2)
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)
                try:
                    await message.copy(uid)
                    sent_count += 1
                except Exception:
                    failed_count += 1
            except (UserIsBlocked, InputUserDeactivated):
                failed_count += 1
            except Exception:
                failed_count += 1

        await status_msg.edit_text(
            f"<blockquote>📢 <b><i>Broadcast Complete!</i></b>\n\n"
            f"✅ Delivered: <b>{sent_count}</b>\n"
            f"⚠️ Failed/Blocked: <b>{failed_count}</b></blockquote>",
            parse_mode=enums.ParseMode.HTML,
            reply_markup=sudo_keyboard()
        )


@Client.on_message(filters.private & ~admin_filter & ~filters.command(["sudo", "cancel"]))
async def forward_to_admin(client: Client, message: Message):
    if not bot_cache["mongo_ready"]:
        await init_mongo_cache()

    user_id = message.from_user.id
    user_name = message.from_user.first_name or "User"
    username = f"@{message.from_user.username}" if message.from_user.username else "No Username"
    # Non-blocking background user registration so message speed stays fast
    asyncio.create_task(track_user_async(user_id))

    # User /start bheje toh admin ko start notification bhejein
    if message.text and message.text.strip().startswith("/start"):
        try:
            start_alert = await client.send_message(
                PRIMARY_ADMIN,
                f"<blockquote>🚀 <b><i>User Started Bot</i></b>\n\n"
                f"👤 Name: <b>{user_name}</b>\n"
                f"🔗 Username: <code>{username}</code>\n"
                f"🆔 User ID: <code>{user_id}</code></blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
            message_memory[start_alert.id] = user_id
        except Exception as e:
            print(f"[START ALERT ERROR] user={user_id}: {e}")

    # Check cached triggers first (zero DB hit per incoming message)
    if message.text and not message.text.startswith("/"):
        text_lower = message.text.lower().strip()
        for item in bot_cache["triggers"]:
            if any(kw in text_lower for kw in item["keywords"]):
                for msg_text in item["messages"]:
                    await message.reply(msg_text, parse_mode=enums.ParseMode.HTML)
                    await asyncio.sleep(0.4)
                return

    try:
        fwd = await message.forward(PRIMARY_ADMIN)
        message_memory[fwd.id] = user_id
        current_time = time.time()
        cooldown_sec = bot_cache.get("cooldown", DEFAULT_COOLDOWN)
        if cooldown_sec > 0 and (current_time - user_cooldowns.get(user_id, 0) >= cooldown_sec):
            await message.reply(
                "<blockquote>✨ <b><i>Owner Will Be Reply Soon</i></b>.. 💎</blockquote>",
                parse_mode=enums.ParseMode.HTML
            )
            user_cooldowns[user_id] = current_time

        if len(message_memory) > MAX_MEMORY_LIMIT:
            oldest_msg_keys = list(message_memory.keys())[:50]
            for key in oldest_msg_keys:
                del message_memory[key]
        if len(user_cooldowns) > MAX_MEMORY_LIMIT:
            oldest_user_keys = list(user_cooldowns.keys())[:50]
            for key in oldest_user_keys:
                del user_cooldowns[key]

    except Exception as e:
        await message.reply(f"❌ **Error:** Message could not be sent.\n`{e}`")


@Client.on_message(filters.private & admin_filter & filters.reply)
async def reply_to_user(client: Client, message: Message):
    replied_msg = message.reply_to_message
    user_id = message_memory.get(replied_msg.id)
    if not user_id and replied_msg.forward_from:
        user_id = replied_msg.forward_from.id
    if not user_id:
        return await message.reply("❌ **User ID not detected.**")
    try:
        await message.copy(user_id)
    except Exception as e:
        await message.reply(f"⚠️ **Error sending to user:**\n`{e}`")
