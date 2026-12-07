import streamlit as st
import pandas as pd
import akshare as ak
from datetime import datetime

st.set_page_config(
    page_title="MO方向分析",
    page_icon="📈",
    layout="wide",
)

st.title("MO 中证1000股指期权方向分析")
st.caption("免费公开行情测试版｜数据仅供参考")

st.info(
    "当前版本提供期权合约行情和持仓量 PCR。"
    "尚未接入完整指数趋势、隐含波动率 IV、Skew，"
    "因此暂不输出偏多或偏空结论。"
)

if "contracts" not in st.session_state:
    st.session_state.contracts = []

if "quote" not in st.session_state:
    st.session_state.quote = None

if "quote_symbol" not in st.session_state:
    st.session_state.quote_symbol = None

if st.button("获取最新 MO 合约列表", type="primary"):
    try:
        with st.spinner("正在获取 MO 合约列表……"):
            data = ak.option_cffex_zz1000_list_sina()

        if (
            data is None
            or data.empty
            or "合约" not in data.columns
        ):
            st.error("没有取得有效合约列表，请稍后重试。")
        else:
            st.session_state.contracts = (
                data["合约"]
                .dropna()
                .astype(str)
                .tolist()
            )
            st.session_state.quote = None
            st.session_state.quote_symbol = None
            st.success("合约列表获取成功。")

    except Exception as e:
        st.error(f"获取合约列表失败：{e}")

if st.session_state.contracts:
    st.subheader("选择到期月份")

    selected_symbol = st.selectbox(
        "MO 合约",
        options=st.session_state.contracts,
        index=0,
    )

    if st.button("获取所选月份期权行情"):
        try:
            with st.spinner("正在获取期权行情……"):
                quote = ak.option_cffex_zz1000_realtime_sina(
                    symbol=selected_symbol
                )

            if quote is None or quote.empty:
                st.error("该月份暂时没有返回行情，请稍后重试。")
            else:
                st.session_state.quote = quote.copy()
                st.session_state.quote_symbol = selected_symbol
                st.success("期权行情获取成功。")

        except Exception as e:
            st.error(f"获取期权行情失败：{e}")

if st.session_state.quote is not None:
    df = st.session_state.quote.copy()

    st.divider()
    st.subheader("期权行情")

    st.write(f"当前合约月份：{st.session_state.quote_symbol}")
    st.caption(
        "页面显示时间："
        + datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        + "（不代表行情数据的实际更新时间）"
    )

    call_col = "看涨合约-持仓量"
    put_col = "看跌合约-持仓量"

    st.subheader("PCR 指标")

    if call_col in df.columns and put_col in df.columns:
        call_oi = pd.to_numeric(
            df[call_col], errors="coerce"
        ).sum(min_count=1)

        put_oi = pd.to_numeric(
            df[put_col], errors="coerce"
        ).sum(min_count=1)

        if (
            pd.notna(call_oi)
            and pd.notna(put_oi)
            and call_oi > 0
        ):
            oi_pcr = put_oi / call_oi

            col1, col2 = st.columns(2)

            col1.metric(
                "持仓量 PCR",
                f"{oi_pcr:.3f}",
            )
            col2.metric(
                "认沽持仓量",
                f"{put_oi:,.0f}",
            )

            st.caption(
                "持仓量 PCR = 所选到期月份全部认沽持仓量 "
                "÷ 认购持仓量。"
            )
        else:
            st.warning("持仓量数据为空或不足，暂时无法计算 PCR。")
    else:
        st.warning(
            "行情数据中没有找到预期的持仓量字段。"
            "请检查下方原始数据列名。"
        )

    st.metric("成交量 PCR", "暂不可用")
    st.caption(
        "当前接口返回的是买卖报价量和持仓量，"
        "没有提供这里所需的认购、认沽总成交量字段。"
    )

    st.subheader("原始行情数据")
    st.dataframe(df, use_container_width=True)

    st.warning(
        "注意：PCR 只反映所选到期月份的数据，"
        "不能单独用于判断指数未来涨跌。"
    )

st.divider()
st.subheader("尚未接入的功能")

st.markdown(
    """
    - 中证1000指数趋势与动量
    - 期权隐含波动率 IV
    - 波动率偏斜 Skew
    - 多指标综合方向判断
    - 每个交易日收盘后自动更新
    """
)

st.caption(
    "本版本不会在缺少关键数据时虚构方向结论。"
)
st.divider()
st.subheader("中证1000指数趋势")

try:
    with st.spinner("正在获取中证1000指数日线……"):
        index_df = ak.index_zh_a_hist(
            symbol="000852",
            period="daily",
            start_date="20260101",
            end_date=datetime.now().strftime("%Y%m%d"),
        )

    if index_df is None or index_df.empty:
        st.warning("暂时没有获取到指数日线数据。")
    else:
        index_df = index_df.copy()
        index_df["日期"] = pd.to_datetime(index_df["日期"])
        index_df["收盘"] = pd.to_numeric(
            index_df["收盘"], errors="coerce"
        )
        index_df = (
            index_df.dropna(subset=["收盘"])
            .sort_values("日期")
            .reset_index(drop=True)
        )

        index_df["MA5"] = index_df["收盘"].rolling(5).mean()
        index_df["MA20"] = index_df["收盘"].rolling(20).mean()

        if len(index_df) >= 21:
            latest = index_df.iloc[-1]
            prev5 = index_df.iloc[-6]
            prev20 = index_df.iloc[-21]

            ret5 = (
                latest["收盘"] / prev5["收盘"] - 1
            ) * 100
            ret20 = (
                latest["收盘"] / prev20["收盘"] - 1
            ) * 100

            c1, c2, c3 = st.columns(3)
            c1.metric("最新收盘", f'{latest["收盘"]:.2f}')
            c2.metric("近5个交易日涨跌", f"{ret5:+.2f}%")
            c3.metric("近20个交易日涨跌", f"{ret20:+.2f}%")

            if latest["收盘"] > latest["MA5"] and latest["MA5"] > latest["MA20"]:
                st.success("技术状态：均线偏强")
            elif latest["收盘"] < latest["MA5"] and latest["MA5"] < latest["MA20"]:
                st.warning("技术状态：均线偏弱")
            else:
                st.info("技术状态：趋势信号不一致")

            chart_df = index_df.set_index("日期")[["收盘", "MA5", "MA20"]]
            st.line_chart(chart_df)

            st.caption(
                f'数据最后日期：{latest["日期"].strftime("%Y-%m-%d")}。'
                "均线状态仅为技术指标，不代表未来涨跌保证。"
            )
        else:
            st.warning("指数历史数据不足21个交易日，暂时无法计算完整指标。")

except Exception as e:
    st.error(f"中证1000指数数据获取失败：{e}")
