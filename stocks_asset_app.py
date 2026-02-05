import streamlit as st
from streamlit_autorefresh import st_autorefresh
import pandas as pd
import numpy as np
from datetime import datetime
import yfinance as yf
from decimal import Decimal, getcontext, ROUND_HALF_UP
import plotly.express as px
# 執行指令: python -m streamlit run stocks_asset_app.py
# 設定 Decimal 精度
getcontext().prec = 28

st.set_page_config(page_title="股票持倉報告", layout="wide")

STOCKS_PORTFOLIO_CSV_FILENAME = 'stocks_portfolio.csv'
STOCKS_ASSET_CSV_FILENAME = 'stocks_asset_value.csv'
TAIEX_TICKER = '^TWII'

@st.cache_data(ttl=60)
def get_taiex_price_yfinance(ticker: str):
    """嘗試 fast_info / info / history 取得價格，支援 .TW / .TWO"""
    try:
        t = yf.Ticker(ticker)
        price = None
        try:
            fast = getattr(t, "fast_info", None)
            if fast:
                price = fast.get("last_price") or fast.get("last_traded_price")
        except Exception:
            price = None

        if price is None:
            try:
                info = t.info or {}
            except Exception:
                info = {}
            price = info.get('currentPrice') or info.get('regularMarketPrice')

        if price is None:
            try:
                hist = t.history(period='1d', interval='1d')
                if not hist.empty:
                    price = hist['Close'].iloc[-1]
            except Exception:
                price = None

        if price is None or (isinstance(price, float) and np.isnan(price)):
            return None
        return float(price)
    except Exception:
        return None

def to_decimal(val) -> Decimal:
    """把可能含逗號或空值的欄位轉成 Decimal"""
    try:
        if pd.isna(val):
            return Decimal('0')
        s = str(val).replace(',', '').strip()
        if s == '' or s.lower() == 'nan':
            return Decimal('0')
        return Decimal(s)
    except Exception:
        return Decimal('0')

def update_stocks_report(save_csv: bool = False):
    """讀 CSV、抓報價、用 Decimal 計算並回傳 report_df 與 summary"""
    try:
        df_raw = pd.read_csv(STOCKS_PORTFOLIO_CSV_FILENAME)
        df_asset_value = pd.read_csv(STOCKS_ASSET_CSV_FILENAME)
    except FileNotFoundError:
        st.error(f"找不到 '{STOCKS_PORTFOLIO_CSV_FILENAME}'。")
        return None, None
    except Exception as e:
        st.error(f"讀取 CSV 錯誤: {e}")
        return None, None

    # 資產狀況在第一列
    asset_status = df_raw.iloc[0].to_dict()
    total_cash_d = to_decimal(asset_status.get('總現金', 0))

    portfolio_df = df_raw.iloc[1:].copy()
    # 若 CSV 已有代碼欄請改用該欄，否則以名稱 + .TW 建構
    if '代碼' not in portfolio_df.columns:
        portfolio_df['代碼'] = portfolio_df.apply(lambda r: f"{r['名稱']}.TW", axis=1)

    live_prices = {}
    has_live_data = True
    for ticker in portfolio_df['代碼'].dropna().unique():
        if not ticker:
            continue
        price = get_taiex_price_yfinance(ticker)
        if price is None:
            # 嘗試 .TWO
            if str(ticker).endswith('.TW'):
                alt = ticker.replace('.TW', '.TWO')
            else:
                alt = f"{str(ticker).split('.')[0]}.TWO"
            price = get_taiex_price_yfinance(alt)
            #print(f"{ticker} : {price}")
        if price is not None:
            live_prices[ticker] = price
            has_live_data = True
        else:
            # 使用 CSV 舊值（若存在）
            has_live_data = False
            try:
                live_prices[ticker] = portfolio_df.loc[portfolio_df['代碼'] == ticker, '最新報價'].iloc[0]
            except Exception:
                live_prices[ticker] = None

    portfolio_df = portfolio_df.set_index('代碼')
    # 更新最新報價欄
    if '最新報價' not in portfolio_df.columns:
        portfolio_df['最新報價'] = np.nan
    for code, price in live_prices.items():
        if price is not None and not pd.isna(price):
            portfolio_df.loc[code, '最新報價'] = price

    # 確保必要欄位存在
    for c in ['平均成本', '股數', '最新報價']:
        if c not in portfolio_df.columns:
            portfolio_df[c] = 0

    # 轉 Decimal 並計算（逐列）
    portfolio_df['平均成本_d'] = portfolio_df['平均成本'].apply(to_decimal)
    portfolio_df['股數_d'] = portfolio_df['股數'].apply(to_decimal)
    portfolio_df['最新報價_d'] = portfolio_df['最新報價'].apply(to_decimal)

    portfolio_df['當前市值_d'] = (portfolio_df['最新報價_d'] * portfolio_df['股數_d']).apply(
        lambda v: v.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    )
    portfolio_df['總成本_d'] = (portfolio_df['平均成本_d'] * portfolio_df['股數_d']).apply(
        lambda v: v.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    )
    portfolio_df['未實現損益_d'] = (portfolio_df['當前市值_d'] - portfolio_df['總成本_d']).apply(
        lambda v: v.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    )

    stocks_total_value_d = sum(portfolio_df['當前市值_d'].tolist())
    total_assets_d = stocks_total_value_d + total_cash_d

    def safe_div(a: Decimal, b: Decimal) -> Decimal:
        try:
            if b == Decimal('0'):
                return Decimal('0')
            return (a / b).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
        except Exception:
            return Decimal('0')

    portfolio_df['總占比_d'] = [safe_div(x, total_assets_d) for x in portfolio_df['當前市值_d']]

    # 轉回顯示用 float / percent
    portfolio_df['平均成本'] = portfolio_df['平均成本_d'].astype(float)
    portfolio_df['股數'] = portfolio_df['股數_d'].astype(float)
    portfolio_df['最新報價'] = portfolio_df['最新報價_d'].astype(float)
    portfolio_df['當前市值'] = portfolio_df['當前市值_d'].astype(float)
    portfolio_df['總成本'] = portfolio_df['總成本_d'].astype(float)
    portfolio_df['未實現損益'] = portfolio_df['未實現損益_d'].astype(float)
    portfolio_df['總占比'] = [float(x) for x in portfolio_df['總占比_d']]
    portfolio_df['未實現損益 (%)'] = portfolio_df.apply(
        lambda row: f"{row['未實現損益'] / row['總成本']:.2%}" if row['總成本'] != 0 else "0.00%",
        axis=1
    )
    group_sum_calculation = portfolio_df.groupby('族群')[['當前市值', '未實現損益', '總成本', '總占比']].sum().reset_index()
    group_sum_calculation['未實現損益 (%)'] = group_sum_calculation.apply(
        lambda row: f"{row['未實現損益'] / row['總成本']:.2%}" if row['總成本'] != 0 else "0.00%",
        axis=1
    )

    group_sum_calculation = group_sum_calculation.set_index('族群')
    group_sum = group_sum_calculation[['當前市值','總占比','未實現損益 (%)']].copy()

    # 清理暫存欄位
    drop_cols = [c for c in ['平均成本_d','股數_d','最新報價_d','當前市值_d','總成本_d','未實現損益_d','總占比_d'] if c in portfolio_df.columns]
    portfolio_df = portfolio_df.drop(columns=drop_cols)

    report_df = portfolio_df[['名稱','族群','公司名稱','股數','平均成本','最新報價','當前市值','未實現損益','未實現損益 (%)','總占比']].copy()

    summary = {
        'updated_at': datetime.now(),
        'stocks_total_value': float(stocks_total_value_d),
        'total_cash': float(total_cash_d),
        'total_unrealized_pl': float(portfolio_df['未實現損益'].sum()),
        'has_live_data': has_live_data
    }

    # 若要求寫回 CSV 且有 live data，更新原始 df_raw 的 '最新報價'
    if has_live_data:
        try:
            if '最新報價' in df_raw.columns:
                df_raw.iloc[1:, df_raw.columns.get_loc('最新報價')] = portfolio_df['最新報價'].values
            else:
                # 若原始沒有欄位則新增
                df_raw.insert(len(df_raw.columns), '最新報價', np.nan)
                df_raw.iloc[1:, df_raw.columns.get_loc('最新報價')] = portfolio_df['最新報價'].values
            df_raw.to_csv(STOCKS_PORTFOLIO_CSV_FILENAME, index=False, encoding='utf-8')
            # 記錄總資產
            Current_date = datetime.now().strftime("%Y/%m/%d")
            if Current_date in df_asset_value['日期'].values:
                df_asset_value.loc[df_asset_value['日期'] == Current_date, '總價值'] = total_assets_d
            else:
                new_row = pd.DataFrame({'日期': [Current_date], '總價值': [total_assets_d]})
                df_asset_value = pd.concat([df_asset_value, new_row], ignore_index=True)
            # 按日期排序
            df_asset_value = df_asset_value.sort_values('日期')
            df_asset_value.to_csv(STOCKS_ASSET_CSV_FILENAME, index=False, encoding='utf-8')
            st.success("總資產已成功更新至{STOCKS_ASSET_CSV_FILENAME}")
        except Exception as e:
            st.warning(f"寫回 CSV 失敗: {e}")

    return group_sum, report_df, summary

# --- Streamlit UI ---
st.title("TW股票持倉報告")
st.write(f"最後更新時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
left, right = st.columns([3,1])

with right:
    auto_refresh = st.checkbox("自動每 300 秒刷新", value=True)
    save_csv = st.checkbox("成功時寫回 CSV", value=False)
    refresh = st.button("立即更新")

with left:
    st.markdown("### 報告表格")
    table_area = st.empty()

if 'last_update' not in st.session_state:
    st.session_state['last_update'] = None

def do_update():
    group_sum, df, summary = update_stocks_report(save_csv=save_csv)
    st.session_state['last_update'] = datetime.now()
    return group_sum, df, summary

if refresh:
    group_sum, report_df, summary = do_update()
else:
    group_sum, report_df, summary = update_stocks_report(save_csv=False)

if report_df is None:
    st.stop()

# 概要顯示
c1, c2, c3, c4 = st.columns(4)
c1.metric("總市值 (TWD)", f"${summary['stocks_total_value']:,.0f}")
c2.metric("總現金 (TWD)", f"${summary['total_cash']:,.0f}")
c3.metric("總未實現損益 (TWD)", f"${summary['total_unrealized_pl']:,.0f}")
c4.metric("最後更新", summary['updated_at'].strftime('%Y-%m-%d %H:%M:%S'))

# 顯示表格並格式化
st.dataframe(group_sum.style.format({
    '當前市值': '{:,.2f}',
    '總占比': '{:.2%}'
}), width='stretch')

st.dataframe(report_df.style.format({
    '股數': '{:,.0f}',
    '平均成本': '{:,.2f}',
    '最新報價': '{:,.2f}',
    '當前市值': '{:,.2f}',
    '未實現損益': '{:,.2f}',
    '總占比': '{:.2%}'
}), width='stretch')

# Plot出資產總價值
try:
    df = pd.read_csv(STOCKS_ASSET_CSV_FILENAME)

    # 2. 側邊欄資訊
    # st.sidebar.header("資料摘要")
    # st.sidebar.metric("最後更新日期", str(df['日期'].dt.date.iloc[-1]))
    # st.sidebar.metric("目前總價值", f"${df['總價值'].iloc[-1]:,.0f}")

    # 3. 繪製圖表 (使用 Plotly 製作互動式圖表)
    fig = px.line(
        df, 
        x='日期', 
        y='總價值', 
        title='資產價值隨時間變化',
        markers=True,
        text='總價值'
    )
    
    # 優化圖表顯示
    fig.update_traces(textposition="top center")
    fig.update_layout(
        xaxis_title="日期",
        yaxis_title="總價值 (TWD)",
        hovermode="x unified"
    )
    # 設定 X 軸以「天」為單位
    fig.update_xaxes(
        dtick="D1",              # 強制設定間隔為 1 天 (D1)
        tickformat="%Y/%m/%d",    # 設定刻度顯示的格式
        tickangle=-45             # 旋轉 45 度避免日期重疊
    )
    # 在網頁顯示圖表
    st.plotly_chart(fig, width='stretch')

    # 4. 顯示原始資料表格
    with st.expander("查看原始數據"):
        st.dataframe(df.sort_values('日期', ascending=False), width='stretch')

except Exception as e:
    st.error(f"讀取檔案失敗: {e}")
# 自動刷新（簡單處理）
if auto_refresh:
    # 如果勾選了，就啟動計時器（單位為毫秒）
    st_autorefresh(interval=300000, key="refresh_check")