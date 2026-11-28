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
