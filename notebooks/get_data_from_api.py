import asyncio
import os
import json
import pandas as pd
from playwright.async_api import async_playwright

# --- CONFIGURATION ---
BASE_PATH = "/data/ds/projects/real-estate-fund-cashflow-stability/data/raw/fundsexplorer/metadata"
RESULTS_FILE = os.path.join(BASE_PATH, "statusinvest_dividends.csv")
TICKERS_FILE = os.path.join(BASE_PATH, "tickers_list.json")

async def main():
    # 1. Load Tickers
    if not os.path.exists(TICKERS_FILE):
        print("❌ Error: tickers_list.json missing.")
        return

    with open(TICKERS_FILE, 'r') as f:
        all_tickers = json.load(f)

    # 2. Check Resume Status
    scraped_tickers = set()
    if os.path.exists(RESULTS_FILE) and os.path.getsize(RESULTS_FILE) > 0:
        existing_df = pd.read_csv(RESULTS_FILE)
        if not existing_df.empty:
            scraped_tickers = set(existing_df['ticker'].unique())

    remaining = [t for t in all_tickers if t not in scraped_tickers]
    print(f"📊 Switching to StatusInvest. Funds to scrape: {len(remaining)}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True) # Usually works headless!
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
        )
        
        print("🚀 Starting High-Speed Download...")

        for index, ticker in enumerate(remaining):
            try:
                print(f"[{index+1}/{len(remaining)}] 📥 Fetching: {ticker}...")

                # StatusInvest's Clean API Endpoint
                # chartProventsType=1 means "Dividends"
                url = f"https://statusinvest.com.br/fii/companytickerprovents?ticker={ticker}&chartProventsType=1"
                
                response = await context.request.get(url)

                if response.status == 200:
                    data = await response.json()
                    
                    # StatusInvest returns a list: [{'y': 0.10, 'ed': '14/02/2024', ...}]
                    # 'assetEarningsModels' is sometimes the key, or it's a direct list
                    if 'assetEarningsModels' in data:
                        data = data['assetEarningsModels']

                    if data and isinstance(data, list):
                        df_temp = pd.DataFrame(data)
                        df_temp['ticker'] = ticker
                        
                        # RENAME StatusInvest columns to match your project standard
                        # ed = "Ex-Date" (Data Com), pd = "Payment Date" (Data Pagamento), v = "Value"
                        # We usually use 'ed' (Data Com) or 'pd' (Payment) as the reference date
                        # Let's check which columns exist
                        cols_map = {'ed': 'date', 'v': 'dividend'} # Fallback
                        if 'pd' in df_temp.columns:
                            cols_map = {'pd': 'date', 'v': 'dividend'} # Prefer Payment Date
                        
                        df_temp.rename(columns=cols_map, inplace=True)
                        
                        # Keep only relevant columns
                        if 'date' in df_temp.columns and 'dividend' in df_temp.columns:
                            df_final = df_temp[['ticker', 'date', 'dividend']]
                            
                            # Save immediately
                            write_header = not os.path.exists(RESULTS_FILE) or os.path.getsize(RESULTS_FILE) == 0
                            df_final.to_csv(RESULTS_FILE, mode='a', index=False, header=write_header, encoding='utf-8-sig')
                        else:
                             print(f"   ⚠️ Columns mismatch: {df_temp.columns}")
                    else:
                        print(f"   ⚠️ No history found (New fund?).")
                else:
                    print(f"   ❌ Status {response.status}")

                # Very fast sleep is fine here, they are lenient
                await asyncio.sleep(0.5)

            except Exception as e:
                print(f"   ❌ Error {ticker}: {e}")
                await asyncio.sleep(1)

        await browser.close()
        print(f"🏆 DONE! Clean data saved to: {RESULTS_FILE}")

if __name__ == "__main__":
    asyncio.run(main())