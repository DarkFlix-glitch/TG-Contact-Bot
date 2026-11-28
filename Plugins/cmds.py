import os
import sys
import asyncio
from pyrogram import Client, filters, enums
from pyrogram.types import Message
from config import ADMIN

# Welcome message disabled in cmds.py so contact.py handles /start & custom welcome cleanly


@Client.on_message(filters.command("restart") & filters.private & filters.user(ADMIN))
async def restart_bot(client: Client, message: Message):
    steve = await message.reply_text(
        "<blockquote>🔄 <b><i>Restarting DarkFlix bot...</i></b></blockquote>",
        parse_mode=enums.ParseMode.HTML
    )
    await asyncio.sleep(2)
    await steve.edit_text(
        "<blockquote>✅ <b><i>Bot restarted successfully</i></b></blockquote>",
        parse_mode=enums.ParseMode.HTML
    )
    os.execl(sys.executable, sys.executable, *sys.argv)
@Client.on_message(filters.private & filters.command("clone"))
async def user_clone_cmd(client: Client, message: Message):
    user = message.from_user
    if not user:
        return
    admin_states[user.id] = {"step": "await_clone_token"}
    await message.reply(
        f"<blockquote>🤖 <b><i>{BRAND_NAME} • BOT CLONING</i></b>\n\n"
        "✨ Apna naya Bot Token (@BotFather se mila hua) yahan bhejein.\n"
        "• Clone start hote hi aapko bhi <code>/sudo</code> ka access mil jayega.\n"
        "• Saari clone &amp; user activity Log Channel mein record hogi.\n\n"
        "❌ Cancel karne ke liye <code>/cancel</code> bhejein.</blockquote>",
        parse_mode=enums.ParseMode.HTML
    )
    
