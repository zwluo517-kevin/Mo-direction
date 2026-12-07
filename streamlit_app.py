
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
st.caption("免费公开行情测试版")

st.info(
    "当前版本提供 MO 期权行情、持仓量 PCR 和指数技术趋势。"
    "暂未接入完整 IV、Skew 和自动收盘后更新，"
    "因此不输出综合偏多或偏空结论。"
)

# 初始化网页状态
if "contracts" not in st.session_state:
    st.session_state.contracts = []

if "quote" not in st.session_state:
    st.session_state.quote = None

if "quote_symbol" not in st.session_state:
    st.session_state.quote_symbol = None


# 获取 MO 合约列表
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
                data["合约"].dropna().astype(str).tolist()
            )
            st.session_state.quote = None
            st.session_state.quote_symbol = None
            st.success("合约列表获取成功。")

    except Exception as e:
        st.error(f"获取 MO 合约列表失败：{e}")


# 选择到期月份并获取行情
if st.session_state.contracts:
    st.subheader("MO 期权行情")

    selected_symbol = st.selectbox(
        "选择到期月份",
        options=st.session_state.contracts,
    )

    if st.button("获取所选月份期权行情"):
        try:
            with st.spinner("正在获取期权行情……"):
                quote = ak.option_cffex_zz1000_realtime_sina(
                    symbol=selected_symbol
                )

            if quote is None or quote.empty:
                st.error("没有取得有效期权行情，请稍后重试。")
            else:
                st.session_state.quote = quote.copy()
                st.session_state.quote_symbol = selected_symbol
                st.success("期权行情获取成功。")

        except Exception as e:
            st.error(f"获取期权行情失败：{e}")


# 展示期权行情和持仓量 PCR
if st.session_state.quote is not None:
    df = st.session_state.quote.copy()

    st.divider()
    st.subheader("期权持仓量 PCR")

    call_col = "看涨合约-持仓量"
    put_col = "看跌合约-持仓量"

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
            pcr = put_oi / call_oi

            c1, c2, c3 = st.columns(3)
            c1.metric("持仓量 PCR", f"{pcr:.3f}")
            c2.metric("认购持仓量", f"{call_oi:,.0f}")
            c3.metric("认沽持仓量", f"{put_oi:,.0f}")

            st.caption(
                "PCR = 所选到期月份认沽持仓量之和 "
                "÷ 认购持仓量之和。"
            )
        else:
            st.warning("持仓量数据不足，无法计算 PCR。")
    else:
        st.warning(
            "没有找到预期的认购/认沽持仓量字段。"
            "请检查下方原始数据。"
        )

    st.metric("成交量 PCR", "暂不可用")
    st.caption(
        "当前代码不使用买卖盘口量冒充成交量。"
        "所选月份的 PCR 不代表全部 MO 市场。"
    )

    st.subheader("期权原始行情")
    st.dataframe(df, use_container_width=True)

    st.caption(
        "网页显示时间："
        + datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        + "。这不是行情数据的实际更新时间。"
    )


# 中证1000指数趋势
st.divider()
st.subheader("中证1000指数趋势")

try:
    with st.spinner("正在获取中证1000指数日线……"):
        index_df = ak.index_zh_hist_em(
            symbol="中证1000",
            period="日",
            start_date="20260101",
            end_date=datetime.now().strftime("%Y%m%d"),
        )

    if index_df is None or index_df.empty:
        st.warning("暂时没有获取到指数日线数据。")
    else:
        date_col = next(
            (
                c for c in ["日期", "date", "时间"]
                if c in index_df.columns
            ),
            None,
        )

        close_col = next(
            (
                c for c in ["收盘", "close", "最新价"]
                if c in index_df.columns
            ),
            None,
        )

        if date_col is None or close_col is None:
            st.error(
                "指数接口已返回数据，但列名与预期不一致。"
                "实际列名如下："
            )
            st.write(list(index_df.columns))
        else:
            index_df = index_df.copy()

            index_df[date_col] = pd.to_datetime(
                index_df[date_col], errors="coerce"
            )
            index_df[close_col] = pd.to_numeric(
                index_df[close_col], errors="coerce"
            )

            index_df = (
                index_df.dropna(subset=[date_col, close_col])
                .sort_values(date_col)
                .reset_index(drop=True)
            )

            index_df["MA5"] = (
                index_df[close_col].rolling(5).mean()
            )
            index_df["MA20"] = (
                index_df[close_col].rolling(20).mean()
            )

            if len(index_df) < 21:
                st.warning(
                    "指数有效数据不足21个交易日，"
                    "暂时无法计算完整的趋势指标。"
                )
            else:
                latest = index_df.iloc[-1]
                prev5 = index_df.iloc[-6]
                prev20 = index_df.iloc[-21]

                ret5 = (
                    latest[close_col] / prev5[close_col] - 1
                ) * 100

                ret20 = (
                    latest[close_col] / prev20[close_col] - 1
                ) * 100

                c1, c2, c3 = st.columns(3)

                c1.metric(
                    "最新指数收盘",
                    f'{latest[close_col]:.2f}',
                )
                c2.metric(
                    "近5个交易日涨跌",
                    f"{ret5:+.2f}%",
                )
                c3.metric(
                    "近20个交易日涨跌",
                    f"{ret20:+.2f}%",
                )

                if (
                    latest[close_col] > latest["MA5"]
                    and latest["MA5"] > latest["MA20"]
                ):
                    st.success("技术状态：均线偏强")
                elif (
                    latest[close_col] < latest["MA5"]
                    and latest["MA5"] < latest["MA20"]
                ):
                    st.warning("技术状态：均线偏弱")
                else:
                    st.info("技术状态：趋势信号不一致")

                chart_df = index_df.set_index(date_col)[
                    [close_col, "MA5", "MA20"]
                ]
                chart_df.columns = ["指数收盘", "MA5", "MA20"]

                st.line_chart(chart_df)

                st.caption(
                    "指数数据最后日期："
                    + latest[date_col].strftime("%Y-%m-%d")
                    + "。均线状态仅是技术指标，"
                    "不代表未来涨跌保证。"
                )

except Exception as e:
    st.error(f"中证1000指数数据获取失败：{e}")


# 尚未接入的功能
st.divider()
st.subheader("后续待接入功能")

st.markdown(
    """
    - 认购/认沽实际成交量 PCR
    - 期权隐含波动率 IV
    - 波动率偏斜 Skew
    - 指数趋势、PCR、IV 等指标综合分析
    - 每个交易日收盘后自动更新
    """
)

st.caption(
    "本版本不会在关键数据缺失时虚构行情或方向结论。"
)

