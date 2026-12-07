import math
import re
from datetime import date, datetime, timedelta

import akshare as ak
import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="MO方向分析",
    page_icon="📈",
    layout="wide",
)

RISK_FREE_RATE = 0.015  # IV计算假设：年化无风险利率1.5%，可在网页调整


def number(value):
    try:
        x = float(value)
        return x if np.isfinite(x) else np.nan
    except (TypeError, ValueError):
        return np.nan


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(s, k, t, r, sigma, is_call):
    if min(s, k, t, sigma) <= 0:
        return np.nan
    d1 = (math.log(s / k) + (r + sigma * sigma / 2) * t) / (
        sigma * math.sqrt(t)
    )
    d2 = d1 - sigma * math.sqrt(t)
    if is_call:
        return s * norm_cdf(d1) - k * math.exp(-r * t) * norm_cdf(d2)
    return k * math.exp(-r * t) * norm_cdf(-d2) - s * norm_cdf(-d1)


def implied_vol(price, s, k, t, r, is_call):
    if any(not np.isfinite(x) for x in [price, s, k, t, r]):
        return np.nan
    if price <= 0 or s <= 0 or k <= 0 or t <= 0:
        return np.nan

    low, high = 0.005, 4.0
    p_low = bs_price(s, k, t, r, low, is_call)
    p_high = bs_price(s, k, t, r, high, is_call)

    if not np.isfinite(p_low) or price < p_low - 0.05 or price > p_high + 0.05:
        return np.nan

    for _ in range(80):
        mid = (low + high) / 2
        p_mid = bs_price(s, k, t, r, mid, is_call)
        if p_mid < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def bs_delta(s, k, t, r, sigma, is_call):
    if min(s, k, t, sigma) <= 0:
        return np.nan
    d1 = (math.log(s / k) + (r + sigma * sigma / 2) * t) / (
        sigma * math.sqrt(t)
    )
    delta = norm_cdf(d1)
    return delta if is_call else delta - 1


def expiry_from_symbol(symbol):
    """按MO合约月份估算第三个星期五；遇节假日需人工核对交易所到期日。"""
    match = re.search(r"mo(\d{2})(\d{2})", str(symbol).lower())
    if not match:
        return None
    year = 2000 + int(match.group(1))
    month = int(match.group(2))
    first = date(year, month, 1)
    first_friday = 1 + ((4 - first.weekday()) % 7)
    return date(year, month, first_friday + 14)


@st.cache_data(ttl=300, show_spinner=False)
def get_expiries():
    return ak.option_cffex_zz1000_list_sina()


@st.cache_data(ttl=300, show_spinner=False)
def get_option_chain(symbol):
    return ak.option_cffex_zz1000_realtime_sina(symbol=symbol)


@st.cache_data(ttl=1800, show_spinner=False)
def get_index_history():
    # 中证1000指数：新浪历史日线
    return ak.index_zh_daily_sina(symbol="sh000852")


@st.cache_data(ttl=1800, show_spinner=False)
def get_option_history(symbol):
    return ak.option_cffex_zz1000_daily_sina(symbol=symbol)


def calc_volume_pcr(chain, market_date):
    call_total = 0
    put_total = 0
    call_count = 0
    put_count = 0
    errors = []

    contracts = []
    for _, row in chain.iterrows():
        c = str(row.get("看涨合约-标识", "")).strip()
        p = str(row.get("看跌合约-标识", "")).strip()
        if c and c.lower() != "nan":
            contracts.append((c, "call"))
        if p and p.lower() != "nan":
            contracts.append((p, "put"))

    progress = st.progress(0, text="正在读取期权历史成交量，请稍候……")
    total = len(contracts)

    for i, (contract, side) in enumerate(contracts):
        try:
            hist = get_option_history(contract)
            if hist is None or hist.empty or "date" not in hist.columns:
                errors.append(contract)
                continue

            hist = hist.copy()
            hist["date"] = pd.to_datetime(hist["date"], errors="coerce").dt.date
            same_day = hist[hist["date"] == market_date]

            # 只统计与指数最新交易日一致的成交量，不用旧日期冒充当日数据
            if same_day.empty or "volume" not in same_day.columns:
                errors.append(contract)
                continue

            volume = number(same_day.iloc[-1]["volume"])
            if not np.isfinite(volume) or volume < 0:
                errors.append(contract)
                continue

            if side == "call":
                call_total += volume
                call_count += 1
            else:
                put_total += volume
                put_count += 1
        except Exception:
            errors.append(contract)

        progress.progress(
            (i + 1) / max(total, 1),
            text=f"读取历史成交量：{i + 1}/{total}",
        )

    progress.empty()

    pcr = put_total / call_total if call_total > 0 else np.nan
    return {
        "pcr": pcr,
        "call_volume": call_total,
        "put_volume": put_total,
        "call_count": call_count,
        "put_count": put_count,
        "failed": len(errors),
        "total": total,
    }


def build_iv_table(chain, spot, expiry, rate):
    today = datetime.now().date()
    if expiry is None:
        return pd.DataFrame()

    days = (expiry - today).days
    if days <= 0:
        return pd.DataFrame()

    t = days / 365.0
    rows = []

    for _, row in chain.iterrows():
        strike = number(row.get("行权价"))
        if not np.isfinite(strike) or strike <= 0:
            continue

        for side in ["call", "put"]:
            prefix = "看涨合约" if side == "call" else "看跌合约"
            bid = number(row.get(f"{prefix}-买价"))
            ask = number(row.get(f"{prefix}-卖价"))
            last = number(row.get(f"{prefix}-最新价"))
            contract = str(row.get(f"{prefix}-标识", "")).strip()

            # 优先使用有效买卖报价中间价；报价无效时不使用旧的最新价补值
            if (
                np.isfinite(bid)
                and np.isfinite(ask)
                and bid > 0
                and ask >= bid
                and ask > 0
            ):
                price = (bid + ask) / 2
                quote_type = "买卖中间价"
            else:
                price = np.nan
                quote_type = "无有效双边报价"

            iv = implied_vol(
                price, spot, strike, t, rate, side == "call"
            ) if np.isfinite(price) else np.nan

            delta = (
                bs_delta(spot, strike, t, rate, iv, side == "call")
                if np.isfinite(iv)
                else np.nan
            )

            rows.append({
                "合约": contract,
                "类型": "认购" if side == "call" else "认沽",
                "行权价": strike,
                "买价": bid,
                "卖价": ask,
                "最新价": last,
                "计算价格": price,
                "报价依据": quote_type,
                "IV": iv,
                "Delta": delta,
            })

    return pd.DataFrame(rows)


st.title("MO 中证1000股指期权方向分析")
st.caption(
    "用途：收盘后观察与2–4周方向研判。指标仅作辅助，不构成确定性预测或自动交易信号。"
)

st.info(
    "数据说明：实时期权链与指数历史日线可能存在时间差；"
    "IV采用买卖中间价和Black–Scholes近似计算，利率是可调整假设。"
)

with st.sidebar:
    st.header("分析设置")
    rate_pct = st.number_input(
        "年化无风险利率（%）",
        min_value=0.0,
        max_value=10.0,
        value=RISK_FREE_RATE * 100,
        step=0.1,
    )
    run_volume = st.button("计算成交量 PCR", type="primary")
    refresh = st.button("清除缓存并重新获取行情")

if refresh:
    st.cache_data.clear()
    st.rerun()

try:
    expiry_df = get_expiries()
    if expiry_df is None or expiry_df.empty or "合约" not in expiry_df.columns:
        st.error("无法获取 MO 到期月份列表，请稍后重试。")
        st.stop()

    expiries = expiry_df["合约"].dropna().astype(str).tolist()
    selected_symbol = st.selectbox("选择 MO 到期月份", expiries, index=0)
    chain = get_option_chain(selected_symbol)

    if chain is None or chain.empty:
        st.error("期权链为空，暂时无法分析。")
        st.stop()

    index_df = get_index_history()
    if index_df is None or index_df.empty:
        st.error("无法获取中证1000指数历史行情。")
        st.stop()

except Exception as e:
    st.error(f"行情获取失败：{e}")
    st.caption("请稍后重试；如果持续失败，需要检查数据源或依赖版本。")
    st.stop()

# 指数趋势
index_df = index_df.copy()
if "date" not in index_df.columns or "close" not in index_df.columns:
    st.error(f"指数行情字段与预期不一致：{list(index_df.columns)}")
    st.stop()

index_df["date"] = pd.to_datetime(index_df["date"], errors="coerce")
index_df["close"] = pd.to_numeric(index_df["close"], errors="coerce")
index_df = (
    index_df.dropna(subset=["date", "close"])
    .sort_values("date")
    .drop_duplicates("date")
    .reset_index(drop=True)
)

if len(index_df) < 21:
    st.warning("指数历史数据少于21个交易日，暂不完整计算20日指标。")
    st.stop()

index_df["MA5"] = index_df["close"].rolling(5).mean()
index_df["MA20"] = index_df["close"].rolling(20).mean()
index_df["R5"] = index_df["close"].pct_change(5) * 100
index_df["R20"] = index_df["close"].pct_change(20) * 100

latest = index_df.iloc[-1]
market_date = latest["date"].date()
spot = float(latest["close"])
ma5 = float(latest["MA5"])
ma20 = float(latest["MA20"])
r5 = float(latest["R5"])
r20 = float(latest["R20"])

st.subheader("一、指数趋势")
st.write(f"指数数据日期：**{market_date}**")
c1, c2, c3, c4 = st.columns(4)
c1.metric("中证1000收盘", f"{spot:.2f}")
c2.metric("5日涨跌幅", f"{r5:+.2f}%")
c3.metric("20日涨跌幅", f"{r20:+.2f}%")
c4.metric("MA5 / MA20", "MA5在上" if ma5 > ma20 else "MA5在下")

st.line_chart(index_df.set_index("date")[["close", "MA5", "MA20"]])

if ma5 > ma20 and r5 > 0 and r20 > 0:
    trend_score = 1
    trend_text = "偏多"
elif ma5 < ma20 and r5 < 0 and r20 < 0:
    trend_score = -1
    trend_text = "偏空"
else:
    trend_score = 0
    trend_text = "震荡 / 信号不一致"

st.metric("指数趋势信号", trend_text)

# PCR：期权链持仓量
st.subheader("二、PCR 指标")
required = [
    "看涨合约-持仓量",
    "看跌合约-持仓量",
    "看涨合约-标识",
    "看跌合约-标识",
    "行权价",
]

if not all(col in chain.columns for col in required):
    st.warning(f"期权链缺少必要字段。实际字段：{list(chain.columns)}")
    st.stop()

call_oi = pd.to_numeric(chain["看涨合约-持仓量"], errors="coerce").fillna(0).sum()
put_oi = pd.to_numeric(chain["看跌合约-持仓量"], errors="coerce").fillna(0).sum()
oi_pcr = put_oi / call_oi if call_oi > 0 else np.nan

p1, p2 = st.columns(2)
p1.metric("持仓量 PCR（当前到期月份）", f"{oi_pcr:.3f}" if np.isfinite(oi_pcr) else "不可用")
p2.metric("认沽 / 认购持仓量", f"{put_oi:,.0f} / {call_oi:,.0f}")

st.caption("PCR只汇总当前选择的到期月份，不等于全部MO合约的全市场PCR。PCR高低本身不直接等于涨跌方向。")

if run_volume:
    with st.spinner("正在读取所选到期月份的各合约历史成交量，可能需要较长时间……"):
        volume_result = calc_volume_pcr(chain, market_date)

    if np.isfinite(volume_result["pcr"]):
        st.metric("成交量 PCR（同一指数交易日）", f'{volume_result["pcr"]:.3f}')
        st.write(
            f'认购成交量：{volume_result["call_volume"]:,.0f}；'
            f'认沽成交量：{volume_result["put_volume"]:,.0f}'
        )
    else:
        st.warning("成交量 PCR 不可用：未能取得有效的同日认购与认沽成交量。")

    st.caption(
        f'成功读取认购 {volume_result["call_count"]} 个、'
        f'认沽 {volume_result["put_count"]} 个；'
        f'失败或缺少同日数据 {volume_result["failed"]}/{volume_result["total"]} 个。'
    )
else:
    st.info("成交量 PCR 尚未计算。请在左侧点击“计算成交量 PCR”；该操作会请求多个合约的历史行情。")

# IV 与 Skew
st.subheader("三、隐含波动率 IV 与 Skew")

expiry = expiry_from_symbol(selected_symbol)
if expiry is None:
    st.warning("无法从合约代码识别到期月份，IV和Skew暂不计算。")
elif expiry <= datetime.now().date():
    st.warning("该合约按月份推算的到期日已过，IV和Skew暂不计算。")
else:
    st.write(f"估算到期日：{expiry}（第三个星期五推算，节假日调整尚需核对）")
    st.caption(
        "IV使用指数最近收盘价与期权实时买卖中间价，存在时点不一致风险；"
        "到期日未按交易所节假日逐一校验，因此暂属观察指标。"
    )

    iv_df = build_iv_table(chain, spot, expiry, rate_pct / 100)

    if iv_df.empty:
        st.warning("没有足够的有效双边报价计算 IV。")
    else:
        valid_iv = iv_df.dropna(subset=["IV"]).copy()
        if valid_iv.empty:
            st.warning("当前期权报价无法计算出有效 IV。请检查报价质量和到期日。")
        else:
            st.metric("有效 IV 合约数量", f'{len(valid_iv)} / {len(iv_df)}')
            iv_df["IV百分比"] = iv_df["IV"] * 100
            st.dataframe(
                valid_iv[
                    ["合约", "类型", "行权价", "买价", "卖价", "计算价格", "IV", "Delta"]
                ].style.format({
                    "行权价": "{:.0f}",
                    "买价": "{:.2f}",
                    "卖价": "{:.2f}",
                    "计算价格": "{:.2f}",
                    "IV": "{:.2%}",
                    "Delta": "{:.3f}",
                }),
                use_container_width=True,
                hide_index=True,
            )

            puts = valid_iv[valid_iv["类型"] == "认沽"].copy()
            calls = valid_iv[valid_iv["类型"] == "认购"].copy()

            skew = np.nan
            if not puts.empty and not calls.empty:
                put_25 = puts.loc[(puts["Delta"] + 0.25).abs().idxmin()]
                call_25 = calls.loc[(calls["Delta"] - 0.25).abs().idxmin()]
                if abs(put_25["Delta"] + 0.25) <= 0.12 and abs(call_25["Delta"] - 0.25) <= 0.12:
                    skew = (put_25["IV"] - call_25["IV"]) * 100
                    s1, s2, s3 = st.columns(3)
                    s1.metric("近似25Δ认沽 IV", f'{put_25["IV"]:.2%}')
                    s2.metric("近似25Δ认购 IV", f'{call_25["IV"]:.2%}')
                    s3.metric("Skew（认沽减认购）", f"{skew:+.2f} 个波动率百分点")
                    st.caption(
                        "Skew定义为近似25Δ认沽IV减近似25Δ认购IV；"
                        "正值表示认沽相对更贵，负值表示认购相对更贵。"
                    )
                else:
                    st.warning("当前有效报价不足以找到可比的25Δ认沽与认购，Skew不输出。")
            else:
                st.warning("缺少有效认购或认沽 IV，无法计算 Skew。")

# 综合判断
st.subheader("四、综合观察")
st.write(f"指数趋势：**{trend_text}**")

st.markdown(
    """
    - 指数趋势是方向判断的主要依据之一。
    - PCR用于观察期权仓位与交易情绪，不应单独作为买卖信号。
    - IV反映期权价格隐含的波动预期，不直接预测涨跌方向。
    - Skew反映认沽与认购的相对定价，可能受避险需求、供需和流动性影响。
    """
)

if trend_score == 1:
    st.success("当前技术趋势偏多，但仍需结合PCR、IV、Skew及后续交易日确认。")
elif trend_score == -1:
    st.warning("当前技术趋势偏空，但不能据此断定未来必然下跌。")
else:
    st.info("当前趋势信号不一致，暂以中性观察为主，不强行输出偏多或偏空结论。")

st.caption(
    f"本页面计算时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}。"
    "此时间不代表行情数据日期；请以各指标展示的数据日期为准。"
)
