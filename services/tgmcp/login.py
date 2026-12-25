"""One-time login to Telegram on the server. Asks for everything here, prints no secrets, writes telegram.env (0600)."""

import asyncio
import getpass
import os
import sys

import qrcode
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession


async def main(path: str) -> None:
    api_id = int(input("api_id: ").strip())
    api_hash = getpass.getpass("api_hash (ввод не виден): ").strip()
    client = TelegramClient(StringSession(), api_id, api_hash, device_model="homebox (Claude)", system_version="Linux", app_version="tgmcp")
    await client.connect()
    try:
        qr = await client.qr_login()
        print("\nТелефон: Telegram, Настройки, Устройства, Подключить устройство. Наведи камеру на код.\n")
        for attempt in range(10):  # a code lives about 30 seconds
            if attempt:
                await qr.recreate()
            code = qrcode.QRCode(border=1)
            code.add_data(qr.url)
            code.print_ascii(invert=True)
            try:
                await qr.wait()
                break
            except asyncio.TimeoutError:
                print("Код устарел, вот новый:\n")
            except SessionPasswordNeededError:
                await client.sign_in(password=getpass.getpass("Облачный пароль Telegram (ввод не виден): "))
                break
        else:
            sys.exit("Вход не выполнен, запусти ещё раз.")
        session = client.session.save()
    finally:
        await client.disconnect()
    tmp = path + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(f"TELEGRAM_API_ID={api_id}\nTELEGRAM_API_HASH={api_hash}\nTELEGRAM_SESSION_STRING={session}\n")
    os.replace(tmp, path)
    print("Вход выполнен.")


asyncio.run(main(sys.argv[1]))
