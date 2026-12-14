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
        try:
            page.wait_for_load_state("networkidle", timeout=25000)
        except Exception:
            pass

        page.wait_for_timeout(6000)
        html = page.content()

        # 1. Стандарт HTML <table> шалгах
        try:
            tables = pd.read_html(html)
        except ValueError:
            tables = []

        if tables:
            df = max(tables, key=lambda t: len(t))
            if isinstance(df.columns, pd.MultiIndex):
                new_cols = []
                for col in df.columns.values:
                    parts = [str(c).strip() for c in col if 'Unnamed' not in str(c)]
                    unique_parts = list(dict.fromkeys(parts))
                    new_cols.append(" - ".join(unique_parts))
                df.columns = new_cols
            df = df.dropna(how="all").fillna("")
            browser.close()
            print(f"HTML хүснэгтээс уншлаа: {len(df)} мөр")
            return df

        # 2. Хүснэгтийн мөрүүдийг (tr эсвэл role="row") унших
        rows_data = page.evaluate("""() => {
            const rows = Array.from(document.querySelectorAll('tr, [role="row"]'));
            return rows.map(r => {
                const cells = Array.from(r.querySelectorAll('th, td, [role="cell"], [role="columnheader"]'));
                return cells.map(c => c.innerText.trim());
            }).filter(r => r.length > 1);
        }""")
        browser.close()

        if not rows_data:
            raise RuntimeError("Хуудаснаас хүснэгтийн мөр олдсонгүй.")

        max_cols = max(len(r) for r in rows_data)
        normalized = [r + [""] * (max_cols - len(r)) for r in rows_data]
        headers = normalized[0] if len(normalized) > 1 else [f"Col_{i}" for i in range(max_cols)]
        # Хоосон эсвэл давхардсан баганын нэрийг өвөрмөц болгох
        clean_headers = []
        seen = {}
        for idx, h in enumerate(headers):
            name = h if h else f"Col_{idx+1}"
            if name in seen:
                seen[name] += 1
                name = f"{name}_{seen[name]}"
            else:
                seen[name] = 0
            clean_headers.append(name)

        df = pd.DataFrame(normalized[1:], columns=clean_headers)
        df = df.dropna(how="all").fillna("")
        print(f"Мөрүүдээс уншлаа: {len(df)} мөр, {len(df.columns)} багана")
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
