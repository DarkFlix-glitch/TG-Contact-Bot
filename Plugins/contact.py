import asyncio
import time
from pyrogram import Client, filters, enums
from pyrogram.types import Message
from config import ADMIN

# RAM memory dictionaries
user_cooldowns = {}
message_memory = {}

# Constants
COOLDOWN_TIME = 300  # 5 minutes in seconds
MAX_MEMORY_LIMIT = 100  # Max records before auto-cleaning

# Saved Auto-Reply Triggers (har rule ke "messages" list mein multiple messages add kar sakte hain)
AUTO_REPLIES = [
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

@Client.on_message(filters.private & ~filters.user(ADMIN) & ~filters.command("start"))
async def forward_to_admin(client: Client, message: Message):
    user_id = message.from_user.id

    # Check saved keyword triggers first (supports multiple messages per trigger)
    if message.text:
        text_lower = message.text.lower().strip()
        for item in AUTO_REPLIES:
            if any(kw in text_lower for kw in item["keywords"]):
                for msg_text in item["messages"]:
                    await message.reply(msg_text, parse_mode=enums.ParseMode.HTML)
                    await asyncio.sleep(0.4)
                return

    try:
        fwd = await message.forward(ADMIN)
        message_memory[fwd.id] = user_id
        current_time = time.time()
        if current_time - user_cooldowns.get(user_id, 0) >= COOLDOWN_TIME:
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

@Client.on_message(filters.private & filters.user(ADMIN) & filters.reply)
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
        
