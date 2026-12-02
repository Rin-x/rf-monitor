import json
import os
import sys
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup

API_URL = "https://reservi.ru/api-fit1c/json/v2/"
SCHEDULE_URL = "https://runfactory.ru/account/?page=schedule"
STATE_FILE = "last_state.txt"

SALON_ID = "dfe2f0d8-e534-11ee-9b30-00505683f3d0"  # Run Factory Казань
API_KEY = "e02c543e-ac38-11ed-0c92-00505683b2c0"

TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN")
TG_CHAT_ID = os.environ.get("TG_CHAT_ID")

DAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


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


def extract_html_strings(obj) -> list[str]:
    result = []
    if isinstance(obj, str):
        if "data-timetable-item" in obj:
            result.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            result.extend(extract_html_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            result.extend(extract_html_strings(item))
    return result


def format_date(start_date: str) -> str:
    try:
        dt = datetime.strptime(start_date[:10], "%Y-%m-%d")
        return f"{dt.strftime('%d.%m')} ({DAYS_RU[dt.weekday()]})"
    except ValueError:
        return start_date[:10]


def format_workout(w: dict) -> str:
    date_str = format_date(w["start_date"])
    block = (
        f"📅 <b>{date_str} | {w['time']}</b>\n"
        f"🏃 {w['title']}\n"
        f"📍 {w['location']}\n"
        f"🎟 <b>{w['spots']}</b>"
    )
    if w["coach"]:
        block += f"\n👤 {w['coach']}"
    return block


def is_sold_out(spots_text: str) -> bool:
    return "мест нет" in spots_text.lower()


def fetch_week_workouts(week_offset: int) -> dict[str, dict]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": "https://runfactory.ru/",
        "Origin": "https://runfactory.ru",
    }
    payload = {
        "method": "getFitCalendar",
        "params[one_list]": "true",
        "params[week_current]": str(week_offset),
        "params[getAll]": "N",
        "params[calendarType]": "group",
        "params[salonId]": SALON_ID,
        "isLK": "true",
        "api_key": API_KEY,
        "lang": "ru",
    }

    resp = requests.post(API_URL, data=payload, headers=headers, timeout=20)
    resp.raise_for_status()
    data = resp.json()

    workouts = {}
    for html in extract_html_strings(data):
        soup = BeautifulSoup(html, "html.parser")
        for item in soup.select("a[data-timetable-item]"):
            item_id = item.get("data-id")
            if not item_id:
                continue

            try:
                options = json.loads(item.get("data-options", "{}"))
            except json.JSONDecodeError:
                options = {}

            start_date = options.get("start_date", "")
            time_el = item.select_one(".tm-s")
            title_el = item.select_one(".tit-beidj_rz")
            coach_el = item.select_one(".name-table_res")
            place_els = [
                el.get_text(" ", strip=True)
                for el in item.select(".place-table_res")
                if el.get_text(strip=True)
            ]

            location = place_els[0] if len(place_els) >= 1 else ""
            spots = place_els[1] if len(place_els) >= 2 else "Места не указаны"

            workouts[item_id] = {
                "start_date": start_date,
                "time": time_el.get_text(strip=True) if time_el else "",
                "title": title_el.get_text(strip=True) if title_el else "Тренировка",
                "coach": " ".join(coach_el.get_text(strip=True).split()) if coach_el else "",
                "location": location,
                "spots": spots,
            }

    return workouts


def load_old_state() -> dict | None:
    if not os.path.exists(STATE_FILE):
        return None
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def check_once() -> None:
    current_workouts: dict[str, dict] = {}
    for week in (0, 1):
        current_workouts.update(fetch_week_workouts(week))

    if not current_workouts:
        print("Тренировки не найдены (пустой ответ от API).")
        return

    old_workouts = load_old_state()

    if old_workouts is None:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(current_workouts, f, ensure_ascii=False, indent=2)
        print(f"Первичное состояние сохранено. Найдено тренировок: {len(current_workouts)}")
        return

    new_items = [
        info
        for wid, info in current_workouts.items()
        if wid not in old_workouts
    ]
    new_items.sort(key=lambda x: x["start_date"])

    freed_items = [
        info
        for wid, info in current_workouts.items()
        if wid in old_workouts
        and is_sold_out(old_workouts[wid].get("spots", ""))
        and not is_sold_out(info.get("spots", ""))
        and info.get("spots") != "Места не указаны"
    ]
    freed_items.sort(key=lambda x: x["start_date"])

    sections = []
    if new_items:
        blocks = "\n\n".join(format_workout(w) for w in new_items)
        sections.append(f"🔥 <b>Новые тренировки в Run Factory Казань!</b>\n\n{blocks}")

    if freed_items:
        blocks = "\n\n".join(format_workout(w) for w in freed_items)
        sections.append(f"🟢 <b>Освободилось место на тренировке!</b>\n\n{blocks}")

    if sections:
        message = (
            "\n\n━━━━━━━━━━━━━━\n\n".join(sections)
            + f"\n\n<a href='{SCHEDULE_URL}'>Открыть расписание</a>"
        )
        send_telegram(message)
        print(
            f"Уведомление отправлено. Новых: {len(new_items)}, "
            f"освободилось мест: {len(freed_items)}."
        )
    else:
        print(f"Изменений нет. Всего тренировок в базе: {len(current_workouts)}.")

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(current_workouts, f, ensure_ascii=False, indent=2)


def main() -> None:
    duration_minutes = int(os.environ.get("DURATION_MINUTES", "0"))

    if duration_minutes <= 0:
        check_once()
        return

    print(f"Запуск частого мониторинга на {duration_minutes} мин (раз в минуту).")
    end_time = time.time() + duration_minutes * 60

    while True:
        try:
            check_once()
        except Exception as e:
            print(f"Ошибка при проверке: {e}")

        if time.time() >= end_time:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()