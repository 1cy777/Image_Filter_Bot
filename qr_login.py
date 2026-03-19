import os
import asyncio
import qrcode
from telethon import TelegramClient
from dotenv import load_dotenv

load_dotenv()

API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "")
SESSION_FILE = os.getenv("TELEGRAM_STATE_DB", "data/tg_session")

async def main():
    if not API_ID or not API_HASH:
        print("Помилка: TELEGRAM_API_ID або TELEGRAM_API_HASH не задано в .env")
        return

    client = TelegramClient(str(SESSION_FILE), API_ID, API_HASH)
    await client.connect()

    if not await client.is_user_authorized():
        print("Отримуємо QR-код від Telegram...")
        
        qr = await client.qr_login()
        print("\n\n=== ВІДКРИЙ TELEGRAM НА ТЕЛЕФОНІ ===")
        print("Налаштування -> Пристрої -> Прив'язати пристрій (Scan QR)")
        print("========================================\n")
        
        # Генеруємо QR код в терміналі
        qr_obj = qrcode.QRCode()
        qr_obj.add_data(qr.url)
        qr_obj.make()
        qr_obj.print_ascii(invert=True)
        
        print("\nОчікую сканування...")
        await qr.wait()
        print("\n✅ УСПІШНО! Файл сесії збережено.")
    else:
        print("\n✅ Вже авторизовано! Бот готовий до роботи.")

if __name__ == "__main__":
    asyncio.run(main())