
import streamlit as st
import pandas as pd
import akshare as ak
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(
    page_title="MO方向分析",
    page_icon="📈",
    layout="wide"
)

st.title("MO 中证1000股指期权方向分析")
st.caption("免费公开行情试运行版｜方向判断仅在数据充分时提供")

st.info(
    "本版先验证公开行情能否正常接入。"
    "PCR 是市场活动指标，不能单独决定指数方向。"
)

if st.button("获取最新 MO 行情", type="primary"):
    try:
        with st.spinner("正在读取 MO 合约列表……"):
            contracts = ak.option_cffex_zz1000_list_sina()

        if contracts is None or contracts.empty:
            st.error("未获取到 MO 合约列表，请稍后重试。")
            st.stop()

        st.subheader("可用 MO 合约")
        st.dataframe(contracts, use_container_width=True)

        symbols = contracts["合约"].dropna().astype(str).tolist()
        symbol = st.selectbox(
            "选择期权到期月份",
            symbols,
            index=0
        )

        if st.button("读取所选合约行情"):
            with st.spinner("正在获取期权行情……"):
                df = ak.option_cffex_zz1000_realtime_sina(
                    symbol=symbol
                )

            if df is None or df.empty:
                st.error("该合约没有返回行情数据。")
                st.stop()

            st.success("行情接口已返回数据")
            st.write("合约：", symbol)
            st.write(
                "网页读取时间（北京时间）：",
                datetime.now(
                    ZoneInfo("Asia/Shanghai")
                ).strftime("%Y-%m-%d %H:%M:%S")
            )

            st.subheader("期权行情原始数据")
            st.dataframe(df, use_container_width=True)

            def sum_col(name):
                if name not in df.columns:
                    return None
                return pd.to_numeric(
                    df[name], errors="coerce"
                ).sum(min_count=1)

            call_vol = sum_col("看涨合约-成交量")
            put_vol = sum_col("看跌合约-成交量")
            call_oi = sum_col("看涨合约-持仓量")
            put_oi = sum_col("看跌合约-持仓量")

            st.subheader("PCR 指标")

            c1, c2 = st.columns(2)

            if (
                call_vol is not None
                and put_vol is not None
                and pd.notna(call_vol)
                and pd.notna(put_vol)
                and call_vol > 0
            ):
                c1.metric(
                    "成交量 PCR",
                    f"{put_vol / call_vol:.3f}"
                )
            else:
                c1.metric("成交量 PCR", "数据不足")

            if (
                call_oi is not None
                and put_oi is not None
                and pd.notna(call_oi)
                and pd.notna(put_oi)
                and call_oi > 0
            ):
                c2.metric(
                    "持仓量 PCR",
                    f"{put_oi / call_oi:.3f}"
                )
            else:
                c2.metric("持仓量 PCR", "数据不足")

            st.warning(
                "暂不输出偏多或偏空结论："
                "目前尚未接入指数趋势、连续交易日指标、"
                "IV 和 Skew。网页读取时间也不代表行情日期。"
            )

    except Exception as e:
        st.error("行情读取失败。可能是公开接口暂时不可用。")
        st.code(str(e))

else:
    st.write("点击上方按钮，开始测试免费行情接口。")

st.divider()
st.caption(
    "本版尚未实现定时自动更新、自动换月及完整方向模型。"
    "请勿将单次 PCR 数值直接用于交易决策。"
)
