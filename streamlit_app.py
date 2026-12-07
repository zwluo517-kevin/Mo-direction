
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
    "当前版本提供 MO 期权行情、持仓量 PCR、"
    "尝试计算真实成交量 PCR，以及指数技术趋势。"
    "IV、Skew 和每日自动更新尚未完成。"
)

if "contracts" not in st.session_state:
    st.session_state.contracts = []

if "quote" not in st.session_state:
    st.session_state.quote = None

if "quote_symbol" not in st.session_state:
    st.session_state.quote_symbol = None

if "volume_pcr_result" not in st.session_state:
    st.session_state.volume_pcr_result = None


# 单个期权合约日线：缓存1小时，避免反复请求
@st.cache_data(ttl=3600, show_spinner=False)
def get_option_daily(symbol):
    return ak.option_cffex_zz1000_daily_sina(
        symbol=str(symbol)
    )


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
            st.session_state.volume_pcr_result = None
            st.success("合约列表获取成功。")

    except Exception as e:
        st.error(f"获取 MO 合约列表失败：{e}")


# 选择到期月份并获取实时行情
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
                st.session_state.volume_pcr_result = None
                st.success("期权行情获取成功。")

        except Exception as e:
            st.error(f"获取期权行情失败：{e}")


# 展示期权行情
if st.session_state.quote is not None:
    df = st.session_state.quote.copy()

    st.divider()
    st.subheader("持仓量 PCR")

    call_oi_col = "看涨合约-持仓量"
    put_oi_col = "看跌合约-持仓量"

    if call_oi_col in df.columns and put_oi_col in df.columns:
        call_oi = pd.to_numeric(
            df[call_oi_col], errors="coerce"
        ).sum(min_count=1)

        put_oi = pd.to_numeric(
            df[put_oi_col], errors="coerce"
        ).sum(min_count=1)

        if (
            pd.notna(call_oi)
            and pd.notna(put_oi)
            and call_oi > 0
        ):
            c1, c2, c3 = st.columns(3)
            c1.metric("持仓量 PCR", f"{put_oi / call_oi:.3f}")
            c2.metric("认购持仓量", f"{call_oi:,.0f}")
            c3.metric("认沽持仓量", f"{put_oi:,.0f}")
        else:
            st.warning("持仓量数据不足，无法计算 PCR。")
    else:
        st.warning("未找到认购/认沽持仓量字段。")

    st.divider()
    st.subheader("真实成交量 PCR")

    st.caption(
        "逐个查询所选到期月份的认购、认沽合约日线成交量。"
        "首次查询可能较慢；只在日期一致且全部合约数据有效时计算。"
    )

    call_id_col = "看涨合约-标识"
    put_id_col = "看跌合约-标识"

    if call_id_col not in df.columns or put_id_col not in df.columns:
        st.error("缺少认购或认沽合约标识，无法计算成交量 PCR。")
    else:
        call_symbols = (
            df[call_id_col].dropna().astype(str).unique().tolist()
        )
        put_symbols = (
            df[put_id_col].dropna().astype(str).unique().tolist()
        )

        st.write(
            f"待查询认购合约：{len(call_symbols)} 个；"
            f"认沽合约：{len(put_symbols)} 个。"
        )

        if st.button("计算真实成交量 PCR"):
            all_symbols = [
                ("认购", s) for s in call_symbols
            ] + [
                ("认沽", s) for s in put_symbols
            ]

            daily_by_symbol = {}
            errors = []
            progress = st.progress(0)
            status = st.empty()

            for i, (side, symbol) in enumerate(all_symbols):
                status.text(
                    f"正在查询 {i + 1}/{len(all_symbols)}：{symbol}"
                )

                try:
                    hist = get_option_daily(symbol)

                    if (
                        hist is None
                        or hist.empty
                        or "date" not in hist.columns
                        or "volume" not in hist.columns
                    ):
                        errors.append(f"{symbol}：日线为空或字段不符")
                    else:
                        temp = hist[["date", "volume"]].copy()
                        temp["date"] = pd.to_datetime(
                            temp["date"], errors="coerce"
                        ).dt.strftime("%Y-%m-%d")
                        temp["volume"] = pd.to_numeric(
                            temp["volume"], errors="coerce"
                        )
                        temp = temp.dropna(
                            subset=["date", "volume"]
                        )

                        # 保留最近10个交易日，供统一日期匹配
                        temp = temp.tail(10)
                        daily_by_symbol[symbol] = dict(
                            zip(temp["date"], temp["volume"])
                        )

                        if not daily_by_symbol[symbol]:
                            errors.append(f"{symbol}：没有有效成交量记录")

                except Exception as e:
                    errors.append(f"{symbol}：{str(e)[:150]}")

                progress.progress((i + 1) / len(all_symbols))

            status.empty()
            progress.empty()

            if errors:
                st.session_state.volume_pcr_result = None
                st.error(
                    f"有 {len(errors)} 个合约查询失败。"
                    "为避免漏算后产生错误 PCR，本次不输出结果。"
                )
                with st.expander("查看失败详情"):
                    for error in errors[:30]:
                        st.write(error)
                    if len(errors) > 30:
                        st.write(f"另有 {len(errors) - 30} 条错误。")

            elif len(daily_by_symbol) != len(all_symbols):
                st.error("合约数据不完整，本次不计算 PCR。")
                st.session_state.volume_pcr_result = None

            else:
                # 只选所有合约共同拥有的最近交易日
                common_dates = None

                for symbol in all_symbols:
                    dates = set(daily_by_symbol[symbol[1]].keys())

                    if common_dates is None:
                        common_dates = dates
                    else:
                        common_dates &= dates

                if not common_dates:
                    st.session_state.volume_pcr_result = None
                    st.error(
                        "所有合约没有共同的成交量日期，"
                        "无法可靠地汇总。"
                    )
                else:
                    target_date = max(common_dates)

                    call_volume = sum(
                        daily_by_symbol[s][target_date]
                        for s in call_symbols
                    )
                    put_volume = sum(
                        daily_by_symbol[s][target_date]
                        for s in put_symbols
                    )

                    if call_volume <= 0:
                        st.session_state.volume_pcr_result = None
                        st.error("认购总成交量为零，无法计算 PCR。")
                    else:
                        st.session_state.volume_pcr_result = {
                            "date": target_date,
                            "call_volume": call_volume,
                            "put_volume": put_volume,
                            "pcr": put_volume / call_volume,
                            "call_count": len(call_symbols),
                            "put_count": len(put_symbols),
                        }

        result = st.session_state.volume_pcr_result

        if result is not None:
            c1, c2, c3 = st.columns(3)
            c1.metric("成交量 PCR", f'{result["pcr"]:.3f}')
            c2.metric("认购成交量", f'{result["call_volume"]:,.0f}')
            c3.metric("认沽成交量", f'{result["put_volume"]:,.0f}')

            st.caption(
                f'成交量数据日期：{result["date"]}。'
                f'已纳入认购 {result["call_count"]} 个、'
                f'认沽 {result["put_count"]} 个合约。'
                "该指标仅代表所选到期月份。"
            )

    st.subheader("期权原始行情")
    st.dataframe(df, use_container_width=True)

    st.caption(
        "网页显示时间："
        + datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        + "。这不是行情实际更新时间。"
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
            (c for c in ["日期", "date", "时间"] if c in index_df.columns),
            None,
        )
        close_col = next(
            (c for c in ["收盘", "close"] if c in index_df.columns),
            None,
        )

        if date_col is None or close_col is None:
            st.error("指数返回列名与预期不一致。")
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

            index_df["MA5"] = index_df[close_col].rolling(5).mean()
            index_df["MA20"] = index_df[close_col].rolling(20).mean()

            if len(index_df) < 21:
                st.warning("指数有效数据不足21个交易日。")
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
                c1.metric("最新指数收盘", f'{latest[close_col]:.2f}')
                c2.metric("近5个交易日涨跌", f"{ret5:+.2f}%")
                c3.metric("近20个交易日涨跌", f"{ret20:+.2f}%")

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
                    + "。均线仅是技术指标，不保证未来涨跌。"
                )

except Exception as e:
    st.error(f"中证1000指数数据获取失败：{e}")


st.divider()
st.subheader("后续待接入功能")

st.markdown(
    """
    - 期权隐含波动率 IV
    - 波动率偏斜 Skew
    - 指数趋势、PCR、IV 综合判断
    - 每个交易日收盘后自动更新
    """
)
