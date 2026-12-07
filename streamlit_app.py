
import streamlit as st
import pandas as pd
import akshare as ak
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(page_title="MO方向分析", page_icon="📈", layout="wide")
st.title("MO 中证1000股指期权方向分析")
st.caption("免费公开行情测试版")

if "contracts" not in st.session_state:
    st.session_state.contracts = None
if "quote" not in st.session_state:
    st.session_state.quote = None
if "quote_symbol" not in st.session_state:
    st.session_state.quote_symbol = None

if st.button("获取最新 MO 行情", type="primary"):
    try:
        with st.spinner("正在获取合约列表……"):
            data = ak.option_cffex_zz1000_list_sina()
        if data is None or data.empty or "合约" not in data.columns:
            st.error("没有取得有效合约列表，请稍后重试。")
        else:
            st.session_state.contracts = (
                data["合约"].dropna().astype(str).tolist()
            )
            st.session_state.quote = None
            st.success(f"已获取 {len(st.session_state.contracts)} 个合约。")
    except Exception as e:
        st.error("获取合约列表失败")
        st.code(str(e))

contracts = st.session_state.contracts

if contracts:
    symbol = st.selectbox("选择 MO 到期月份", contracts)

    if st.button("读取所选合约行情", type="primary"):
        try:
            with st.spinner("正在获取期权行情……"):
                quote = ak.option_cffex_zz1000_realtime_sina(
                    symbol=symbol
                )
            if quote is None or quote.empty:
                st.error("该合约未返回行情。")
                st.session_state.quote = None
            else:
                st.session_state.quote = quote
                st.session_state.quote_symbol = symbol
        except Exception as e:
            st.error("读取行情失败")
            st.code(str(e))

if st.session_state.quote is not None:
    df = st.session_state.quote
    st.subheader(f"合约行情：{st.session_state.quote_symbol}")
    st.caption(
        "网页读取时间（北京时间）："
        + datetime.now(ZoneInfo("Asia/Shanghai")).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    )
    st.dataframe(df, use_container_width=True)

    def total_col(name):
        if name not in df.columns:
            return None
        return pd.to_numeric(df[name], errors="coerce").sum(min_count=1)

    call_vol = total_col("看涨合约-成交量")
    put_vol = total_col("看跌合约-成交量")
    call_oi = total_col("看涨合约-持仓量")
    put_oi = total_col("看跌合约-持仓量")

    st.subheader("PCR 指标")
    a, b = st.columns(2)

    if call_vol is not None and put_vol is not None and pd.notna(call_vol) and pd.notna(put_vol) and call_vol > 0:
        a.metric("成交量 PCR", f"{put_vol / call_vol:.3f}")
    else:
        a.metric("成交量 PCR", "数据不足")

    if call_oi is not None and put_oi is not None and pd.notna(call_oi) and pd.notna(put_oi) and call_oi > 0:
        b.metric("持仓量 PCR", f"{put_oi / call_oi:.3f}")
    else:
        b.metric("持仓量 PCR", "数据不足")

    st.warning(
        "尚未接入指数趋势、IV 和 Skew，因此不输出偏多或偏空结论。"
        "网页读取时间不等于行情日期。"
    )
else:
    st.info("先获取合约列表，再选择合约并读取行情。")

st.caption("当前版本尚未实现每日定时更新、自动换月及完整方向模型。")
