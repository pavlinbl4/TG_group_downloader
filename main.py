import os
import asyncio
import logging
from datetime import datetime
from pathlib import Path
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument, MessageMediaWebPage
import dotenv

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('downloader.log'),
        logging.StreamHandler()
    ]
)


class TelegramGroupDownloader:
    def __init__(self, api_id, api_hash, phone_number):
        """
        Инициализация загрузчика

        Args:
            api_id: API ID из my.telegram.org
            api_hash: API Hash из my.telegram.org
            phone_number: Номер телефона в формате +71234567890
        """
        self.api_id = api_id
        self.api_hash = api_hash
        self.phone_number = phone_number
        self.client = TelegramClient('session_name', api_id, api_hash)
        self.download_stats = {
            'messages': 0,
            'photos': 0,
            'videos': 0,
            'documents': 0,
            'audio': 0,
            'other': 0,
            'total_size_mb': 0
        }

    async def connect_and_auth(self):
        """Подключение и авторизация"""
        await self.client.start(phone=lambda: self.phone_number)

        if not await self.client.is_user_authorized():
            try:
                await self.client.send_code_request(self.phone_number)
                code = input('Введите код из Telegram: ')
                await self.client.sign_in(self.phone_number, code)
            except SessionPasswordNeededError:
                password = input('Введите пароль двухфакторной аутентификации: ')
                await self.client.sign_in(password=password)

        logging.info("✅ Успешная авторизация")

    async def get_group_entity(self, group_id):
        """
        Получение объекта группы по ID

        Args:
            group_id: ID группы (можно с префиксом -100 или без)
        """
        try:
            # Пробуем разные форматы ID
            if isinstance(group_id, str):
                # Если передана строка, пробуем разные форматы
                if group_id.startswith('-100'):
                    group_id_int = int(group_id)
                elif group_id.startswith('-'):
                    group_id_int = int(group_id)
                else:
                    # Пробуем как username или приглашение
                    try:
                        return await self.client.get_entity(group_id)
                    except ValueError:
                        group_id_int = int(group_id)
            else:
                group_id_int = group_id

            # Получаем сущность по числовому ID
            entity = await self.client.get_entity(group_id_int)
            return entity

        except Exception as e:
            logging.error(f"❌ Ошибка получения группы: {e}")
            return None

    def create_download_folder(self, group_name):
        """Создание папки для загрузки"""
        # Очищаем имя папки от недопустимых символов
        safe_name = "".join(c for c in group_name if c.isalnum() or c in (' ', '-', '_')).rstrip()
        folder_name = f"{safe_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        folder_path = Path.cwd() / 'downloads' / folder_name

        # Создаем подпапки
        subfolders = ['photos', 'videos', 'documents', 'audio', 'other']
        for sub in subfolders:
            (folder_path / sub).mkdir(parents=True, exist_ok=True)

        logging.info(f"📁 Папка для загрузки: {folder_path}")
        return folder_path

    async def download_messages(self, group, folder_path, limit=None, download_media=True):
        """
        Скачивание сообщений и медиа из группы

        Args:
            group: объект группы
            folder_path: путь для сохранения
            limit: максимальное количество сообщений (None = все)
            download_media: скачивать ли медиафайлы
        """
        messages_file = folder_path / 'messages.txt'

        logging.info(f"📥 Начинаем скачивание из группы: {group.title}")

        async with self.client:
            message_count = 0
            media_count = 0

            # Открываем файл для записи сообщений
            with open(messages_file, 'w', encoding='utf-8') as f:
                f.write(f"Группа: {group.title}\n")
                f.write(f"ID: {group.id}\n")
                f.write(f"Дата: {datetime.now()}\n")
                f.write("=" * 50 + "\n\n")

                # Итерируемся по сообщениям
                async for message in self.client.iter_messages(group, limit=limit):
                    message_count += 1
                    self.download_stats['messages'] += 1

                    # Записываем текст сообщения
                    f.write(f"[{message.date}] {message.sender_id}:\n")
                    if message.text:
                        f.write(f"{message.text}\n")

                    # Скачиваем медиа, если есть
                    if download_media and message.media:
                        media_path = await self.download_media_file(message, folder_path)
                        if media_path:
                            f.write(f"[Медиа: {media_path}]\n")
                            media_count += 1

                    f.write("-" * 30 + "\n")

                    if message_count % 100 == 0:
                        logging.info(f"✅ Обработано сообщений: {message_count}")

            logging.info(f"📊 Итого: {message_count} сообщений, {media_count} файлов")

    async def download_media_file(self, message, folder_path):
        """
        Скачивание медиафайла из сообщения

        Args:
            message: объект сообщения
            folder_path: путь для сохранения
        """
        try:
            media = message.media
            file_name = None
            subfolder = 'other'

            # Определяем тип медиа и подпапку
            if isinstance(media, MessageMediaPhoto):
                subfolder = 'photos'
                ext = '.jpg'
                file_name = f"photo_{message.id}_{message.date.strftime('%Y%m%d_%H%M%S')}{ext}"
                self.download_stats['photos'] += 1

            elif isinstance(media, MessageMediaDocument):
                attrs = media.document.attributes
                mime_type = media.document.mime_type

                # Проверяем атрибуты для определения типа
                for attr in attrs:
                    if hasattr(attr, 'file_name') and attr.file_name:
                        file_name = attr.file_name
                        break

                if not file_name:
                    # Генерируем имя по типу
                    if mime_type and mime_type.startswith('video/'):
                        subfolder = 'videos'
                        ext = Path(mime_type).suffix or '.mp4'
                        self.download_stats['videos'] += 1
                    elif mime_type and mime_type.startswith('audio/'):
                        subfolder = 'audio'
                        ext = Path(mime_type).suffix or '.mp3'
                        self.download_stats['audio'] += 1
                    elif mime_type and mime_type.startswith('image/'):
                        subfolder = 'photos'
                        ext = Path(mime_type).suffix or '.jpg'
                        self.download_stats['photos'] += 1
                    else:
                        subfolder = 'documents'
                        ext = Path(mime_type).suffix or '.bin'
                        self.download_stats['documents'] += 1

                    file_name = f"doc_{message.id}_{message.date.strftime('%Y%m%d_%H%M%S')}{ext}"

            if file_name:
                file_path = folder_path / subfolder / file_name

                # Проверяем, не скачан ли уже файл
                if not file_path.exists():
                    downloaded_path = await message.download_media(file=str(file_path))
                    if downloaded_path:
                        # Подсчитываем размер
                        size_mb = os.path.getsize(downloaded_path) / (1024 * 1024)
                        self.download_stats['total_size_mb'] += size_mb
                        logging.info(f"💾 Скачан: {file_name} ({size_mb:.2f} MB)")
                        return str(downloaded_path)
                else:
                    logging.info(f"⏭️ Файл уже существует: {file_name}")
                    return str(file_path)

            return None

        except Exception as e:
            logging.error(f"❌ Ошибка скачивания медиа: {e}")
            return None

    async def download_members(self, group, folder_path):
        """Скачивание списка участников группы"""
        try:
            members_file = folder_path / 'members.txt'
            member_count = 0

            with open(members_file, 'w', encoding='utf-8') as f:
                f.write(f"Участники группы: {group.title}\n")
                f.write("=" * 50 + "\n\n")

                async for user in self.client.iter_participants(group):
                    member_count += 1
                    name = f"{user.first_name or ''} {user.last_name or ''}".strip()
                    f.write(f"ID: {user.id}\n")
                    f.write(f"Имя: {name}\n")
                    f.write(f"Username: @{user.username if user.username else 'отсутствует'}\n")
                    f.write(f"Телефон: {user.phone if user.phone else 'скрыт'}\n")
                    f.write("-" * 30 + "\n")

                    if member_count % 100 == 0:
                        logging.info(f"👥 Обработано участников: {member_count}")

            logging.info(f"✅ Найдено участников: {member_count}")

        except Exception as e:
            logging.error(f"❌ Ошибка скачивания участников: {e}")

    def print_stats(self):
        """Вывод статистики загрузки"""
        print("\n" + "=" * 50)
        print("📊 СТАТИСТИКА ЗАГРУЗКИ")
        print("=" * 50)
        print(f"Сообщений: {self.download_stats['messages']}")
        print(f"Фотографий: {self.download_stats['photos']}")
        print(f"Видео: {self.download_stats['videos']}")
        print(f"Документов: {self.download_stats['documents']}")
        print(f"Аудио: {self.download_stats['audio']}")
        print(f"Другие файлы: {self.download_stats['other']}")
        print(f"Всего скачано: {self.download_stats['total_size_mb']:.2f} MB")
        print("=" * 50)


async def main():
    # Загружаем переменные окружения
    dotenv.load_dotenv()

    # Ваши данные из my.telegram.org
    API_ID = os.getenv('API_ID')  # или вставьте напрямую
    API_HASH = os.getenv('API_HASH')  # или вставьте напрямую
    PHONE_NUMBER = os.getenv('PHONE_NUMBER')  # или вставьте напрямую

    # Проверяем наличие данных
    if not all([API_ID, API_HASH, PHONE_NUMBER]):
        print("❌ Ошибка: Не указаны API_ID, API_HASH или PHONE_NUMBER")
        print("Создайте файл .env с содержимым:")
        print("API_ID=ваш_api_id")
        print("API_HASH=ваш_api_hash")
        print("PHONE_NUMBER=ваш_номер")
        return

    # ID группы для скачивания
    # GROUP_ID = -1003804856384  # ЗАМЕНИТЕ НА ВАШ ID ГРУППЫ
    GROUP_ID = -4059255893  # ЗАМЕНИТЕ НА ВАШ ID ГРУППЫ

    # Создаем загрузчик
    downloader = TelegramGroupDownloader(
        api_id=int(API_ID),
        api_hash=API_HASH,
        phone_number=PHONE_NUMBER
    )

    try:
        # Подключаемся
        await downloader.connect_and_auth()

        # Получаем группу
        group = await downloader.get_group_entity(GROUP_ID)
        if not group:
            print("❌ Группа не найдена. Проверьте ID и права доступа.")
            return

        # Создаем папку для загрузки
        folder_path = downloader.create_download_folder(group.title)

        # Скачиваем участников (опционально)
        download_members = input("Скачать список участников? (y/n): ").lower() == 'y'
        if download_members:
            await downloader.download_members(group, folder_path)

        # Скачиваем сообщения и медиа
        limit = None  # None = все сообщения
        limit_input = input("Ограничить количество сообщений? (введите число или Enter для всех): ")
        if limit_input.strip():
            limit = int(limit_input)

        download_media = input("Скачивать медиафайлы? (y/n): ").lower() == 'y'

        await downloader.download_messages(
            group,
            folder_path,
            limit=limit,
            download_media=download_media
        )

        # Выводим статистику
        downloader.print_stats()

    except Exception as e:
        logging.error(f"❌ Критическая ошибка: {e}")
    finally:
        await downloader.client.disconnect()


if __name__ == '__main__':
    asyncio.run(main())