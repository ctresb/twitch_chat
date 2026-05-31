from __future__ import annotations

import argparse
import random
import sys
import time
from dataclasses import dataclass
from typing import Any

try:
    import websocket
except ImportError:
    websocket = None


DEFAULT_CHANNEL = "iljuhenson"
TWITCH_IRC_WEBSOCKET_URL = "wss://irc-ws.chat.twitch.tv:443"
PING_PREFIX = "PING"


@dataclass(frozen=True)
class ChatMessage:
    """Простая структура для уже разобранного сообщения из чата."""

    username: str
    text: str
    channel: str


def normalize_channel_name(channel: str) -> str:
    """Приводит имя канала к формату, который ожидает IRC Twitch."""
    clean_channel = channel.strip().lower()

    if clean_channel.startswith("#"):
        clean_channel = clean_channel[1:]

    if not clean_channel:
        raise ValueError("Имя канала не может быть пустым.")

    return clean_channel


def build_guest_nickname() -> str:
    """Создает гостевой ник Twitch формата justinfanXXXX."""
    return f"justinfan{random.randint(10000, 99999)}"


def send_irc_command(ws: Any, command: str) -> None:
    """Отправляет одну IRC-команду и гарантирует правильный перевод строки."""
    ws.send(f"{command}\r\n")


def connect_to_twitch_chat(channel: str) -> Any:
    """Открывает WebSocket, логинится как гость и заходит в нужный канал."""
    ws = websocket.create_connection(TWITCH_IRC_WEBSOCKET_URL)

    # Анонимный вход: OAuth-токен не нужен, но писать в чат такой бот не сможет.
    send_irc_command(ws, "PASS SCHMOOPIIE")
    send_irc_command(ws, f"NICK {build_guest_nickname()}")

    # Команды дают JOIN/PART/NOTICE, теги дают метаданные; парсер ниже умеет их пропускать.
    send_irc_command(ws, "CAP REQ :twitch.tv/commands twitch.tv/tags")

    # В IRC канал всегда начинается с #.
    send_irc_command(ws, f"JOIN #{channel}")

    return ws


def split_websocket_frame(raw_frame: str) -> list[str]:
    """Один WebSocket-frame может содержать несколько IRC-строк."""
    return [line for line in raw_frame.split("\r\n") if line]


def is_ping_message(irc_line: str) -> bool:
    """Twitch периодически отправляет PING, чтобы проверить живо ли соединение."""
    return irc_line.startswith(PING_PREFIX)


def answer_ping(ws: Any) -> None:
    """Отвечает PONG, иначе Twitch закроет соединение через некоторое время."""
    send_irc_command(ws, "PONG :tmi.twitch.tv")


def remove_irc_tags(irc_line: str) -> str:
    """Удаляет IRCv3-теги Twitch, если строка начинается с блока @tags."""
    if not irc_line.startswith("@"):
        return irc_line

    parts = irc_line.split(" ", 1)
    if len(parts) != 2:
        return irc_line

    return parts[1]


def parse_chat_message(irc_line: str) -> ChatMessage | None:
    """Достает пользователя, канал и текст только из строк PRIVMSG."""
    line_without_tags = remove_irc_tags(irc_line)

    if " PRIVMSG " not in line_without_tags:
        return None

    prefix, message_part = line_without_tags.split(" PRIVMSG ", 1)

    if "!" not in prefix or " :" not in message_part:
        return None

    username = prefix.removeprefix(":").split("!", 1)[0]
    channel_with_hash, text = message_part.split(" :", 1)
    channel = channel_with_hash.removeprefix("#")

    return ChatMessage(username=username, text=text, channel=channel)


def listen_to_chat(channel: str) -> None:
    """Главный цикл: получает строки IRC и печатает обычные сообщения чата."""
    normalized_channel = normalize_channel_name(channel)

    print(f"Подключаюсь к Twitch-чату канала #{normalized_channel}...")
    ws = connect_to_twitch_chat(normalized_channel)
    print("Соединение открыто. Новые сообщения будут появляться ниже.")
    print("Остановить программу можно через Ctrl+C.\n")

    try:
        while True:
            raw_frame = ws.recv()

            for irc_line in split_websocket_frame(raw_frame):
                if is_ping_message(irc_line):
                    answer_ping(ws)
                    continue

                chat_message = parse_chat_message(irc_line)

                if chat_message is not None:
                    print(f"[#{chat_message.channel}] {chat_message.username}: {chat_message.text}")
    finally:
        ws.close()


def parse_args() -> argparse.Namespace:
    """Читает аргументы командной строки."""
    parser = argparse.ArgumentParser(
        description="Слушает публичные сообщения Twitch-чата через IRC WebSocket."
    )
    parser.add_argument(
        "channel",
        nargs="?",
        default=DEFAULT_CHANNEL,
        help=f"Имя Twitch-канала. По умолчанию: {DEFAULT_CHANNEL}",
    )
    parser.add_argument(
        "--retry",
        action="store_true",
        help="Автоматически переподключаться, если соединение оборвалось.",
    )

    return parser.parse_args()


def ensure_dependency_is_installed() -> None:
    """Показывает понятную ошибку, если пакет websocket-client не установлен."""
    if websocket is not None and hasattr(websocket, "create_connection"):
        return

    print(
        "Не найдена корректная библиотека websocket-client.\n"
        "Установите зависимости в чистом виртуальном окружении:\n"
        "  python3 -m venv .venv\n"
        "  source .venv/bin/activate\n"
        "  python3 -m pip install -r requirements.txt",
        file=sys.stderr,
    )
    raise SystemExit(1)


def main() -> None:
    """Точка входа: подготавливает настройки и запускает прослушивание чата."""
    args = parse_args()
    ensure_dependency_is_installed()

    while True:
        try:
            listen_to_chat(args.channel)
            return
        except KeyboardInterrupt:
            print("\nОстановлено пользователем.")
            return
        except Exception as error:
            if not args.retry:
                print(f"Ошибка соединения: {error}", file=sys.stderr)
                raise SystemExit(1) from error

            print(f"Соединение оборвалось: {error}", file=sys.stderr)
            print("Повторная попытка через 5 секунд...", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    main()
