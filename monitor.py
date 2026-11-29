import os
import sys
import requests
from bs4 import BeautifulSoup

URL = "https://runfactory.ru/account/?page=schedule"
STATE_FILE = "last_state.txt"

TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID")


def send_telegram(text: str) -> None:
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("Не заданы TG_BOT_TOKEN или TG_CHAT_ID")
        sys.exit(1)

    api_url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    resp = requests.post(api_url, json=payload, timeout=15)
    resp.raise_for_status()


def fetch_schedule_lines() -> list[str]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(URL, headers=headers, timeout=20)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")

    # Удаляем скрипты, стили и навигацию, чтобы не было ложных срабатываний
    for tag in soup(["script", "style", "header", "footer", "nav"]):
        tag.decompose()

    # Извлекаем непустые строки текста
    lines = [
        line.strip()
        for line in soup.get_text(separator="\n").splitlines()
        if len(line.strip()) > 3
    ]
    return lines


def main() -> None:
    current_lines = fetch_schedule_lines()

    if not current_lines:
        print("Не удалось извлечь текст со страницы.")
        return

    # Первый запуск: просто сохраняем текущее состояние
    if not os.path.exists(STATE_FILE):
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(current_lines))
        print("Первичное состояние сохранено.")
        return

    with open(STATE_FILE, "r", encoding="utf-8") as f:
        old_lines = set(line.strip() for line in f if line.strip())

    # Ищем строки, которых не было в прошлый раз
    new_lines = [line for line in current_lines if line not in old_lines]

    if new_lines:
        preview = "\n".join(f"• {line}" for line in new_lines[:15])
        message = (
            f"🏃 <b>Обновление в расписании Run Factory!</b>\n\n"
            f"{preview}\n\n"
            f"<a href='{URL}'>Открыть расписание</a>"
        )
        send_telegram(message)

        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(current_lines))
        print(f"Найдено новых строк: {len(new_lines)}. Уведомление отправлено.")
    else:
        print("Изменений нет.")


if __name__ == "__main__":
    main()
