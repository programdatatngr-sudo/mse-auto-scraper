import os
import json
import re
import pandas as pd
import gspread
from google.oauth2.service_account import Credentials
from playwright.sync_api import sync_playwright
from datetime import datetime, timezone, timedelta

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

creds_json = json.loads(os.environ["GCP_CREDENTIALS"])
creds = Credentials.from_service_account_info(creds_json, scopes=SCOPES)
client = gspread.authorize(creds)

SPREADSHEET_ID = os.environ["SPREADSHEET_ID"]
sheet = client.open_by_key(SPREADSHEET_ID).sheet1


def extract_json_records(obj, found):
    if isinstance(obj, dict):
        # Хэрэв хувьцааны арилжааны объект шиг талбарууд байвал хадгалах
        keys_lower = {str(k).lower() for k in obj.keys()}
        if any(k in keys_lower for k in {"symbol", "ticker", "code", "lastprice", "closeprice", "openprice", "volume"}):
            found.append(obj)
        for v in obj.values():
            extract_json_records(v, found)
    elif isinstance(obj, list):
        for item in obj:
            extract_json_records(item, found)


def scrape_mse():
    url = "https://www.mse.mn/todays-trade"
    api_records = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1920, "height": 1080}
        )
        page = context.new_page()
        page.set_default_timeout(60000)

        def on_response(response):
            try:
                ct = response.headers.get("content-type", "")
                if "application/json" in ct:
                    data = response.json()
                    extract_json_records(data, api_records)
            except Exception:
                pass

        page.on("response", on_response)

        print("Хуудас руу орж байна...")
        page.goto(url, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=25000)
        except Exception:
            pass

        page.wait_for_timeout(5000)
        raw_text = page.evaluate("() => document.body.innerText")
        browser.close()

    # 1. Хэрэв API-аас шууд JSON арилжааны дата олдсон бол тэрийг цэвэр хүснэгт болгох
    if len(api_records) >= 5:
        df = pd.DataFrame(api_records).drop_duplicates().fillna("")
        print(f"API JSON-оос уншлаа: {len(df)} мөр, {len(df.columns)} багана")
        return df

    # 2. Үгүй бол хуудасны мөрүүдийг бүтнээр нь хэвлэж, шинжилж бичих
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    print(f"Нийт мөр: {len(lines)}")
    for i, l in enumerate(lines[:80]):
        print(f"{i}: {l}")

    # "Симбол"-ын дараах бүх мөрийг 15 баганын блок болгон хуваах (хүснэгтийн бүтцээр)
    start_idx = 0
    for idx, line in enumerate(lines):
        if line == "Симбол":
            start_idx = idx
            break

    # Толгойн хэсгийг алгасаж эхний тикер (том үсэгтэй код)-ийг олох
    symbol_re = re.compile(r"^[A-Z]{2,8}$")
    first_sym_idx = None
    for idx in range(start_idx, len(lines)):
        if symbol_re.match(lines[idx]) and lines[idx] not in {"API", "IPO", "UUB", "MSE", "UTC"}:
            first_sym_idx = idx
            break

    if first_sym_idx is None:
        return pd.DataFrame({"Page_Text": lines})

    data_lines = lines[first_sym_idx:]
    # Дараагийн том үсэгтэй тикер тааралдах бүрт шинэ хувьцааны мөр эхэлнэ
    rows = []
    cur = []
    for item in data_lines:
        if item in ("Монголын хөрөнгийн бирж", "Холбоо барих", "Тусламж"):
            break
        if symbol_re.match(item) and item not in {"API", "IPO", "UUB", "MSE", "UTC"}:
            if cur:
                rows.append(cur)
            cur = [item]
        else:
            if cur:
                cur.append(item)
    if cur:
        rows.append(cur)

    rows = [r for r in rows if len(r) >= 2]
    max_cols = max((len(r) for r in rows), default=1)
    base_headers = [
        "Симбол", "Нээлт", "Дээд", "Доод", "Сүүлийн ханш",
        "Өмнөх өдрийн хаалт", "Хаалтын ханш", "Өөрчлөлт", "Өөрчлөлт /%/",
        "Ширхэг", "Нийт мөнгөн дүн", "Авах тоо", "Авах үнэ", "Зарах тоо", "Зарах үнэ"
    ]
    headers = base_headers[:max_cols] + [f"Багана_{i+1}" for i in range(len(base_headers), max_cols)]
    normalized = [r + [""] * (max_cols - len(r)) for r in rows]
    df = pd.DataFrame(normalized, columns=headers).fillna("")
    print(f"Тексээс уншсан мөр: {len(df)}")
    return df


def update_google_sheet(df):
    ub_tz = timezone(timedelta(hours=8))
    now_ub = datetime.now(ub_tz).strftime("%Y-%m-%d %H:%M:%S")

    sheet.clear()
    sheet.update(range_name="A1", values=[[f"Сүүлд шинэчлэгдсэн (УБ цаг): {now_ub}"]])

    data = [df.columns.values.tolist()] + df.values.tolist()
    sheet.update(range_name="A2", values=data)
    print(f"Google Sheet шинэчлэгдлээ: {len(df)} мөр ({now_ub})")


if __name__ == "__main__":
    df = scrape_mse()
    update_google_sheet(df)
