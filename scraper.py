import os
import json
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
        
        # Хуудасны контент ачаалахыг хүлээх
        try:
            page.wait_for_load_state("networkidle", timeout=25000)
        except Exception:
            print("networkidle timeout болсон ч үргэлжлүүлнэ...")

        page.wait_for_timeout(5000)

        html = page.content()
        body_text = page.inner_text("body")
        browser.close()

    # HTML дотроос хүснэгтүүдийг унших
    try:
        tables = pd.read_html(html)
    except ValueError:
        tables = []

    if tables:
        # Хамгийн олон мөртэй хүснэгтийг сонгох
        df = max(tables, key=lambda t: len(t))
        if isinstance(df.columns, pd.MultiIndex):
            new_cols = []
            for col in df.columns.values:
                parts = [str(c).strip() for c in col if 'Unnamed' not in str(c)]
                unique_parts = list(dict.fromkeys(parts))
                new_cols.append(" - ".join(unique_parts))
            df.columns = new_cols

        df = df.dropna(how="all").fillna("")
        print(f"HTML хүснэгт олдлоо: {len(df)} мөр, {len(df.columns)} багана")
        return df

    # Хэрэв <table> олдоогүй бол хуудасны эхний хэсгийн текстийг лог дээр хэвлэж шалгах
    print("HTML <table> олдсонгүй! Хуудасны текстийн хэсэг:")
    print(body_text[:1500])
    raise ValueError("Хүснэгтийн өгөгдөл олдсонгүй.")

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
