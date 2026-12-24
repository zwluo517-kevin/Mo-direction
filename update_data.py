
import json
import os
import math
import re
from datetime import datetime, date, timezone, timedelta

import akshare as ak
import pandas as pd


# =========================
# 基本配置
# =========================
CHINA_TZ = timezone(timedelta(hours=8))
DAILY_FILE = "daily_data.json"
HISTORY_FILE = "history_data.json"
HISTORY_DAYS = 60
RISK_FREE_RATE = 0.015


# =========================
# 文件读写
# =========================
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
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def clean_value(value):
    """将不可序列化或非有限数值转为JSON安全值。"""
    if isinstance(value, dict):
        return {k: clean_value(v) for k, v in value.items()}

    if isinstance(value, list):
        return [clean_value(v) for v in value]

    if isinstance(value, float) and not math.isfinite(value):
        return None

    return value


# =========================
# Black-Scholes计算
# =========================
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
        return (
            s * norm_cdf(d1)
            - k * math.exp(-r * t) * norm_cdf(d2)
        )

    return (
        k * math.exp(-r * t) * norm_cdf(-d2)
        - s * norm_cdf(-d1)
    )


def implied_vol(price, s, k, t, r, is_call):
    values = [price, s, k, t, r]

    if not all(math.isfinite(x) for x in values):
        return float("nan")

    if price <= 0 or s <= 0 or k <= 0 or t <= 0:
        return float("nan")

    low, high = 0.005, 4.0

    p_low = bs_price(s, k, t, r, low, is_call)
    p_high = bs_price(s, k, t, r, high, is_call)

    if not math.isfinite(p_low) or not math.isfinite(p_high):
        return float("nan")

    if price < p_low - 0.05 or price > p_high + 0.05:
        return float("nan")

    for _ in range(80):
        mid = (low + high) / 2
        calculated = bs_price(s, k, t, r, mid, is_call)

        if calculated < price:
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


# =========================
# MO合约到期日识别
# =========================
def expiry_from_symbol(symbol):
    """
    识别MO合约月份，例如 MO2612。
    常规到期日按第三个星期五估算。
    如遇法定假期调整，需以交易所实际到期日为准。
    """
    match = re.search(r"mo(\d{2})(\d{2})", str(symbol).lower())

    if not match:
        return None

    year = 2000 + int(match.group(1))
    month = int(match.group(2))

    if not 1 <= month <= 12:
        return None

    first = date(year, month, 1)

    first_friday = 1 + ((4 - first.weekday()) % 7)

    return date(year, month, first_friday + 14)


def select_valid_contracts(expiries, today):
    """过滤到期月份列表，按到期日从近到远排序。"""
    if expiries is None or expiries.empty:
        raise RuntimeError("MO到期月份列表为空")

    if "合约" not in expiries.columns:
        raise RuntimeError(
            f"合约列表缺少合约字段：{list(expiries.columns)}"
        )

    candidates = []

    for symbol in expiries["合约"].dropna().astype(str):
        expiry = expiry_from_symbol(symbol)

        if expiry is not None and expiry > today:
            candidates.append((expiry, symbol))

    candidates.sort(key=lambda x: (x[0], x[1]))

    if not candidates:
        raise RuntimeError("没有找到可识别的未到期MO合约")

    return candidates


# =========================
# Skew计算
# =========================
def calculate_skew(chain, spot, contract, valuation_date):
    expiry = expiry_from_symbol(contract)

    if expiry is None:
        return {
            "expiry_date": None,
            "skew": None,
            "skew_status": "无法识别合约到期日",
        }

    if expiry <= valuation_date or spot <= 0:
        return {
            "expiry_date": expiry.isoformat(),
            "skew": None,
            "skew_status": "合约已到期或标的价格无效",
        }

    days = (expiry - valuation_date).days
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

            # 只使用有效买卖中间价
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
                price,
                spot,
                strike,
                t,
                RISK_FREE_RATE,
                is_call,
            )

            if not math.isfinite(iv):
                continue

            delta = bs_delta(
                spot,
                strike,
                t,
                RISK_FREE_RATE,
                iv,
                is_call,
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
        "skew": round(
            (put25["iv"] - call25["iv"]) * 100,
            6,
        ),
        "skew_status": "calculated",
    }


# =========================
# 指数历史数据
# =========================
def get_index_data():
    index_df = ak.index_zh_daily_sina(symbol="sh000852")

    if index_df is None or index_df.empty:
        raise RuntimeError("中证1000指数历史行情为空")

    if not {"date", "close"}.issubset(index_df.columns):
        raise RuntimeError(
            f"指数数据字段不符合预期：{list(index_df.columns)}"
        )

    index_df = index_df.copy()

    index_df["date"] = pd.to_datetime(
        index_df["date"],
        errors="coerce",
    )

    index_df["close"] = pd.to_numeric(
        index_df["close"],
        errors="coerce",
    )

    index_df = (
        index_df.dropna(subset=["date", "close"])
        .sort_values("date")
        .drop_duplicates("date")
        .reset_index(drop=True)
    )

    if len(index_df) < 21:
        raise RuntimeError("指数历史数据不足21个交易日")

    return index_df


# =========================
# 获取第一个可用的有效期权链
# =========================
def get_valid_chain(expiries, today):
    """
    从最近到期月份开始尝试。
    如果某个合约链为空，则继续尝试下一个有效月份。
    """
    candidates = select_valid_contracts(expiries, today)
    errors = []

    for expiry, contract in candidates:
        try:
            chain = ak.option_cffex_zz1000_realtime_sina(
                symbol=contract
            )

            if chain is None or chain.empty:
                errors.append(f"{contract}: 期权链为空")
                continue

            required = [
                "行权价",
                "看涨合约-持仓量",
                "看跌合约-持仓量",
            ]

            missing = [
                col for col in required
                if col not in chain.columns
            ]

            if missing:
                errors.append(
                    f"{contract}: 缺少字段 {missing}"
                )
                continue

            return contract, expiry, chain

        except Exception as exc:
            errors.append(
                f"{contract}: {type(exc).__name__}: {exc}"
            )

    raise RuntimeError(
        "所有有效MO合约均无法获取期权链。"
        + "；".join(errors)
    )


# =========================
# 主更新流程
# =========================
def main():
    now = datetime.now(CHINA_TZ)
    today = now.date()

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
        "expiry_date": None,
        "skew": None,
        "skew_status": "尚未计算",
        "error": None,
    }

    try:
        # 1. 获取指数历史数据
        index_df = get_index_data()

        latest = index_df.iloc[-1]
        spot = float(latest["close"])

        valuation_date = latest["date"].date()
        data_date = valuation_date.isoformat()

        result.update({
            "data_date": data_date,
            "index_close": spot,
            "index_return_5d_pct": round(
                (
                    spot / float(index_df.iloc[-6]["close"]) - 1
                ) * 100,
                4,
            ),
            "index_return_20d_pct": round(
                (
                    spot / float(index_df.iloc[-21]["close"]) - 1
                ) * 100,
                4,
            ),
        })

        # 2. 获取MO合约列表
        expiries = ak.option_cffex_zz1000_list_sina()

        # 3. 按实际日期排除到期合约，并寻找可用期权链
        contract, expiry, chain = get_valid_chain(
            expiries,
            today,
        )

        # 4. 计算持仓量PCR
        call_oi = pd.to_numeric(
            chain["看涨合约-持仓量"],
            errors="coerce",
        ).fillna(0).sum()

        put_oi = pd.to_numeric(
            chain["看跌合约-持仓量"],
            errors="coerce",
        ).fillna(0).sum()

        if call_oi <= 0:
            raise RuntimeError(
                f"{contract}认购总持仓量为零，无法计算PCR"
            )

        result.update({
            "main_mo_contract": contract,
            "expiry_date": expiry.isoformat(),
            "call_open_interest": int(call_oi),
            "put_open_interest": int(put_oi),
            "oi_pcr": round(float(put_oi / call_oi), 6),
        })

        # 5. 按指数最新交易日计算Skew
        skew_data = calculate_skew(
            chain,
            spot,
            contract,
            valuation_date,
        )

        result.update(skew_data)

        result["status"] = "success"

    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"

    # 保存本次数据；失败时也保留错误信息
    result = clean_value(result)
    save_json(DAILY_FILE, result)

    print("本次更新结果：")
    print(json.dumps(result, ensure_ascii=False, indent=2))

    # 更新失败时，不将失败数据写入正常历史记录
    if result["status"] != "success":
        raise RuntimeError(
            "行情更新失败，请查看上方错误信息"
        )

    # =========================
    # 历史记录更新
    # =========================
    history = read_json(HISTORY_FILE, [])

    if not isinstance(history, list):
        history = []

    old_by_date = {}

    for item in history:
        if not isinstance(item, dict):
            continue

        record_date = item.get("data_date")

        if record_date:
            old_by_date[record_date] = item

    current_date = result["data_date"]
    old_record = old_by_date.get(current_date, {})

    record = dict(result)

    # 同一天重复运行：
    # 只有合约和到期日完全一致时，才保留之前的有效Skew。
    same_contract = (
        old_record.get("main_mo_contract")
        == record.get("main_mo_contract")
    )

    same_expiry = (
        old_record.get("expiry_date")
        == record.get("expiry_date")
    )

    if (
        record.get("skew") is None
        and old_record.get("skew") is not None
        and same_contract
        and same_expiry
    ):
        for key in [
            "skew",
            "put25_iv",
            "call25_iv",
            "put25_delta",
            "call25_delta",
        ]:
            if old_record.get(key) is not None:
                record[key] = old_record[key]

        record["skew_status"] = "保留同日同合约之前的有效值"

    # 如果当天重新运行时换了合约，不沿用旧合约的Skew
    old_by_date[current_date] = clean_value(record)

    # 按交易日期排序，保留最近60个有记录的交易日
    history = sorted(
        old_by_date.values(),
        key=lambda item: item.get("data_date", ""),
    )[-HISTORY_DAYS:]

    save_json(HISTORY_FILE, clean_value(history))

    print(
        f"历史数据保存成功：{len(history)}条；"
        f"最新日期：{current_date}；"
        f"合约：{contract}；"
        f"Skew状态：{record.get('skew_status')}"
    )


if __name__ == "__main__":
    main()
