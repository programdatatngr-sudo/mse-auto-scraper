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

        # Хуудасны бүх элемент ачаалах хүртэл доош гүйлгэх
        page.evaluate("""async () => {
            for (let i = 0; i < 10; i++) {
                window.scrollBy(0, 1000);
                await new Promise(r => setTimeout(r, 400));
            }
            window.scrollTo(0, 0);
        }""")
        page.wait_for_timeout(4000)

        # Хуудасны харагдах текстийг мөрөөр нь авах
        raw_text = page.evaluate("() => document.body.innerText")
        browser.close()

        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        print(f"Нийт уншигдсан мөр: {len(lines)}")

        # "Симбол" эсвэл "Тухайн өдрийн ханш" гарчгийн дараах хэсгээс эхлэх
        start_idx = 0
        for idx, line in enumerate(lines):
            if line in ("Симбол", "Тухайн өдрийн ханш"):
                start_idx = idx
                break

        sub_lines = lines[start_idx:]

        # Монгол биржийн тикерүүд: 2-8 том латин үсэг/тоо (жишээ: AARD, ADB, TDB, MSE, XAC, APU...)
        symbol_re = re.compile(r"^[A-Z][A-Z0-9]{1,7}$")
        ignore_tokens = {
            "API", "IPO", "UUB", "MSE", "UTC", "USD", "MNT", "EUR", "CNY",
            "PDF", "XML", "CSV", "ID", "URL", "HTTP", "HTTPS", "FAQ"
        }

        rows = []
        current_row = None

        for item in sub_lines:
            # Хэрэв мөр нь цэвэр тикер код бол шинэ хувьцааны мөр эхэлнэ
            if symbol_re.match(item) and item not in ignore_tokens:
                if current_row is not None:
                    rows.append(current_row)
                current_row = [item]
            else:
                if current_row is not None:
                    # Хэрэв доод талын footer/цэс рүү орсон бол зогсоох
                    if item in ("Монголын хөрөнгийн бирж", "Холбоо барих", "Нууцлалын бодлого"):
                        break
                    current_row.append(item)

        if current_row is not None:
            rows.append(current_row)

        # Зөвхөн бодит арилжааны мөрүүдийг шүүх (өөрөөр хэлбэл дараа нь тоо/утга дагуулсан мөрүүд)
        valid_rows = [r for r in rows if len(r) >= 2]

        if not valid_rows:
            # Хэрэв огт тикер танигдаагүй бол бүх мөрийг шууд Sheet рүү гаргана
            df = pd.DataFrame({"Raw_Lines": lines})
            print("Тикер олдсонгүй, бүх мөрийг шууд хадгална.")
            return df

        max_cols = max(len(r) for r in valid_rows)
        base_headers = [
            "Симбол", "Нээлт", "Дээд", "Доод", "Сүүлийн ханш",
            "Өмнөх өдрийн хаалт", "Хаалтын ханш", "Өөрчлөлт", "Өөрчлөлт /%/",
            "Ширхэг", "Нийт мөнгөн дүн", "Авах тоо", "Авах үнэ", "Зарах тоо", "Зарах үнэ"
        ]
        headers = base_headers[:max_cols]
        while len(headers) < max_cols:
            headers.append(f"Багана_{len(headers) + 1}")

        normalized = [r + [""] * (max_cols - len(r)) for r in valid_rows]
        df = pd.DataFrame(normalized, columns=headers)
        print(f"Бэлтгэсэн мөрүүд: {len(df)} хувьцаа, {len(df.columns)} багана")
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
