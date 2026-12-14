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

def scrape_mse():
    url = "https://www.mse.mn/todays-trade"
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1920, "height": 1080}
        )
        page = context.new_page()
        page.set_default_timeout(60000)

        print("Хуудас руу орж байна...")
        page.goto(url, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=25000)
        except Exception:
            pass

        # Доош гүйлгэж бүх мөрийг ачаалуулах
        page.evaluate("async () => { for (let i = 0; i < 6; i++) { window.scrollBy(0, 800); await new Promise(r => setTimeout(r, 500)); } window.scrollTo(0, 0); }")
        page.wait_for_timeout(4000)

        # Хуудасны бүх харагдах текстийг мөрөөр нь авах
        raw_text = page.evaluate("() => document.body.innerText")
        browser.close()

        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        print(f"Нийт уншигдсан мөрийн тоо: {len(lines)}")

        # Хувьцааны кодууд ихэвчлэн 3-6 том үсэгтэй байдаг (жишээ: AARD, ADB, AIC, APU, TDB, MSE...)
        # Эхний тохирох символын байрлалаас эхлэн бүлэглэж хүснэгт үүсгэнэ
        symbol_pattern = re.compile(r"^[A-Z0-9]{2,8}$")

        # "Симбол" толгой байгаа эсэхийг олох
        start_idx = 0
        for idx, line in enumerate(lines):
            if line == "Симбол":
                start_idx = idx
                break

        sub_lines = lines[start_idx:]

        # Хувьцааны мөрүүдийг олох: Том үсгээр бичигдсэн тикер код гарч ирэх бүрт шинэ бичлэг эхэлнэ
        rows = []
        current_row = None

        for item in sub_lines:
            # Хэрэв зөвхөн том үсэг/тоо (жишээ нь AARD, ADB) ба өмнөх мөр гүйцсэн эсвэл эхнийх бол
            if symbol_pattern.match(item) and item not in {"API", "IPO", "UUB", "MSE", "UTC", "USD", "MNT"}:
                if current_row and len(current_row) >= 5:
                    rows.append(current_row)
                current_row = [item]
            else:
                if current_row is not None:
                    current_row.append(item)

        if current_row and len(current_row) >= 5:
            rows.append(current_row)

        if not rows:
            # Хэрэв тикерээр бүлэглэж чадаагүй бол бүх мөрийг нэг баганад хадгална
            df = pd.DataFrame({"Raw_Text": lines})
            print("Тикерээр бүлэглэж чадсангүй, түүхий мөрүүдийг хадгална.")
            return df

        max_cols = max(len(r) for r in rows)
        headers = [
            "Симбол", "Нээлт", "Дээд", "Доод", "Сүүлийн ханш",
            "Өмнөх өдрийн хаалт", "Хаалтын ханш", "Өөрчлөлт", "Өөрчлөлт /%/",
            "Ширхэг", "Нийт мөнгөн дүн"
        ]
        # Илүү багана байвал нэмэлт нэр өгөх
        while len(headers) < max_cols:
            headers.append(f"Нэмэлт_{len(headers) + 1}")
        headers = headers[:max_cols]

        normalized_rows = [r + [""] * (max_cols - len(r)) for r in rows]
        df = pd.DataFrame(normalized_rows, columns=headers)
        print(f"Хүснэгт бэлэн боллоо: {len(df)} хувьцаа, {len(df.columns)} багана")
        return df

def update_google_sheet(df):
    ub_tz = timezone(timedelta(hours=8))
    now_ub = datetime.now(ub_tz).strftime("%Y-%m-%d %H:%M:%S")

    sheet.clear()
    sheet.update(range_name="A1", values=[[f"Сүүлд шинэчлэгдсэн (УБ цаг): {now_ub}"]])

    data = [df.columns.values.tolist()] + df.values.tolist()
    sheet.update(range_name="A2", values=data)
    print(f"Google Sheet амжилттай шинэчлэгдлээ: {len(df)} мөр ({now_ub})")

if __name__ == "__main__":
    df = scrape_mse()
    update_google_sheet(df)
