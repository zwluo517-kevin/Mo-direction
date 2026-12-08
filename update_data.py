
import json
import os
import math
import re
from datetime import datetime, date, timezone, timedelta

import akshare as ak
import pandas as pd

CHINA_TZ = timezone(timedelta(hours=8))
DAILY_FILE = "daily_data.json"
HISTORY_FILE = "history_data.json"
HISTORY_DAYS = 60
RISK_FREE_RATE = 0.015


def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_price(s, k, t, r, sigma, is_call):
    if min(s, k, t, sigma) <= 0:
        return float("nan")

    d1 = (
        math.log(s / k) + (r + sigma * sigma / 2) * t
    ) / (sigma * math.sqrt(t))
    d2 = d1 - sigma * math.sqrt(t)

    if is_call:
        return s * norm_cdf(d1) - k * math.exp(-r * t) * norm_cdf(d2)

    return (
        k * math.exp(-r * t) * norm_cdf(-d2)
        - s * norm_cdf(-d1)
    )


def implied_vol(price, s, k, t, r, is_call):
    if not all(math.isfinite(x) for x in [price, s, k, t, r]):
        return float("nan")
    if price <= 0 or s <= 0 or k <= 0 or t <= 0:
        return float("nan")

    low, high = 0.005, 4.0
    p_low = bs_price(s, k, t, r, low, is_call)
    p_high = bs_price(s, k, t, r, high, is_call)

    if price < p_low - 0.05 or price > p_high + 0.05:
        return float("nan")

    for _ in range(80):
        mid = (low + high) / 2
        if bs_price(s, k, t, r, mid, is_call) < price:
            low = mid
        else:
            high = mid

    return (low + high) / 2


def bs_delta(s, k, t, r, sigma, is_call):
    if min(s, k, t, sigma) <= 0:
        return float("nan")

    d1 = (
        math.log(s / k) + (r + sigma * sigma / 2) * t
    ) / (sigma * math.sqrt(t))

    delta = norm_cdf(d1)
    return delta if is_call else delta - 1


def expiry_from_symbol(symbol):
    match = re.search(r"mo(\d{2})(\d{2})", str(symbol).lower())
    if not match:
        return None

    year = 2000 + int(match.group(1))
    month = int(match.group(2))
    first = date(year, month, 1)
    first_friday = 1 + ((4 - first.weekday()) % 7)
    return date(year, month, first_friday + 14)


def calculate_skew(chain, spot, contract, today):
    expiry = expiry_from_symbol(contract)

    if expiry is None or expiry <= today or spot <= 0:
        return {}

    days = (expiry - today).days
    t = days / 365.0
    rows = []

    for _, row in chain.iterrows():
        strike = number(row.get("行权价"))
        if not math.isfinite(strike) or strike <= 0:
            continue

        for side in ["call", "put"]:
            prefix = "看涨合约" if side == "call" else "看跌合约"
            bid = number(row.get(f"{prefix}-买价"))
            ask = number(row.get(f"{prefix}-卖价"))

            # 仅使用有效买卖中间价，不用旧最新价填补
            if not (
                math.isfinite(bid)
                and math.isfinite(ask)
                and bid > 0
                and ask >= bid
            ):
                continue

            price = (bid + ask) / 2
            is_call = side == "call"
            iv = implied_vol(
                price, spot, strike, t,
                RISK_FREE_RATE, is_call
            )

            if not math.isfinite(iv):
                continue

            delta = bs_delta(
                spot, strike, t,
                RISK_FREE_RATE, iv, is_call
            )

            if math.isfinite(delta):
                rows.append({
                    "side": side,
                    "strike": strike,
                    "iv": iv,
                    "delta": delta,
                })

    puts = [x for x in rows if x["side"] == "put"]
    calls = [x for x in rows if x["side"] == "call"]

    if not puts or not calls:
        return {
            "expiry_date": expiry.isoformat(),
            "skew": None,
            "skew_status": "缺少有效认购或认沽IV",
        }

    put25 = min(puts, key=lambda x: abs(x["delta"] + 0.25))
    call25 = min(calls, key=lambda x: abs(x["delta"] - 0.25))

    if (
        abs(put25["delta"] + 0.25) > 0.12
        or abs(call25["delta"] - 0.25) > 0.12
    ):
        return {
            "expiry_date": expiry.isoformat(),
            "skew": None,
            "skew_status": "缺少可比的近似25Delta报价",
        }

    return {
        "expiry_date": expiry.isoformat(),
        "put25_iv": round(put25["iv"] * 100, 6),
        "call25_iv": round(call25["iv"] * 100, 6),
        "put25_delta": round(put25["delta"], 6),
        "call25_delta": round(call25["delta"], 6),
        "skew": round((put25["iv"] - call25["iv"]) * 100, 6),
        "skew_status": "calculated",
    }


def main():
    now = datetime.now(CHINA_TZ)
    result = {
        "update_time_china": now.isoformat(),
        "status": "failed",
        "data_date": None,
        "index_close": None,
        "index_return_5d_pct": None,
        "index_return_20d_pct": None,
        "main_mo_contract": None,
        "call_open_interest": None,
        "put_open_interest": None,
        "oi_pcr": None,
        "skew": None,
        "error": None,
    }

    try:
        index_df = ak.index_zh_daily_sina(symbol="sh000852")

        if index_df is None or index_df.empty:
            raise RuntimeError("中证1000指数历史行情为空")

        if not {"date", "close"}.issubset(index_df.columns):
            raise RuntimeError(
                f"指数数据字段不符合预期：{list(index_df.columns)}"
            )

        index_df = index_df.copy()
        index_df["date"] = pd.to_datetime(
            index_df["date"], errors="coerce"
        )
        index_df["close"] = pd.to_numeric(
            index_df["close"], errors="coerce"
        )
        index_df = (
            index_df.dropna(subset=["date", "close"])
            .sort_values("date")
            .drop_duplicates("date")
            .reset_index(drop=True)
        )

        if len(index_df) < 21:
            raise RuntimeError("指数历史数据不足21个交易日")

        latest = index_df.iloc[-1]
        spot = float(latest["close"])
        data_date = latest["date"].strftime("%Y-%m-%d")

        result.update({
            "data_date": data_date,
            "index_close": spot,
            "index_return_5d_pct": round(
                (spot / float(index_df.iloc[-6]["close"]) - 1) * 100, 4
            ),
            "index_return_20d_pct": round(
                (spot / float(index_df.iloc[-21]["close"]) - 1) * 100, 4
            ),
        })

        expiries = ak.option_cffex_zz1000_list_sina()
        if (
            expiries is None
            or expiries.empty
            or "合约" not in expiries.columns
        ):
            raise RuntimeError("无法获取MO到期月份列表")

        contract = str(expiries.iloc[0]["合约"])
        chain = ak.option_cffex_zz1000_realtime_sina(
            symbol=contract
        )

        if chain is None or chain.empty:
            raise RuntimeError("MO期权链为空")

        required = [
            "看涨合约-持仓量",
            "看跌合约-持仓量",
        ]
        if not all(c in chain.columns for c in required):
            raise RuntimeError(
                f"期权链缺少持仓量字段：{list(chain.columns)}"
            )

        call_oi = pd.to_numeric(
            chain["看涨合约-持仓量"], errors="coerce"
        ).fillna(0).sum()
        put_oi = pd.to_numeric(
            chain["看跌合约-持仓量"], errors="coerce"
        ).fillna(0).sum()

        if call_oi <= 0:
            raise RuntimeError("认购总持仓量为零，无法计算PCR")

        result.update({
            "main_mo_contract": contract,
            "call_open_interest": int(call_oi),
            "put_open_interest": int(put_oi),
            "oi_pcr": round(float(put_oi / call_oi), 6),
        })

        # Skew使用网页相同口径的BS近似和25Delta筛选
        skew_data = calculate_skew(
            chain, spot, contract, now.date()
        )
        result.update(skew_data)
        result["status"] = "success"

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    save_json(DAILY_FILE, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if result["status"] != "success":
        raise RuntimeError("行情更新失败，请查看上方错误信息")

    history = read_json(HISTORY_FILE, [])
    if not isinstance(history, list):
        history = []

    old_by_date = {
        item["data_date"]: item
        for item in history
        if isinstance(item, dict) and item.get("data_date")
    }

    current_date = result["data_date"]
    old_record = old_by_date.get(current_date, {})
    record = dict(result)

    # 同一天重复运行时，若本次Skew无法计算，保留该日之前有效值
    if record.get("skew") is None and old_record.get("skew") is not None:
        for key in [
            "skew", "put25_iv", "call25_iv",
            "put25_delta", "call25_delta", "expiry_date"
        ]:
            if old_record.get(key) is not None:
                record[key] = old_record[key]
        record["skew_status"] = "保留同日之前的有效值"

    old_by_date[current_date] = record

    history = sorted(
        old_by_date.values(),
        key=lambda item: item["data_date"]
    )[-HISTORY_DAYS:]

    save_json(HISTORY_FILE, history)
    print(f"历史数据保存成功：{len(history)}条；最新日期：{current_date}")


if __name__ == "__main__":
    main()
