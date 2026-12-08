
import json
import os
from datetime import datetime, timezone, timedelta

import akshare as ak
import pandas as pd

CHINA_TZ = timezone(timedelta(hours=8))
DAILY_FILE = "daily_data.json"
HISTORY_FILE = "history_data.json"
HISTORY_DAYS = 60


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
        # 1. 中证1000指数日线
        index_df = ak.index_zh_daily_sina(symbol="sh000852")
        if index_df is None or index_df.empty:
            raise RuntimeError("中证1000指数历史行情为空")

        if not {"date", "close"}.issubset(index_df.columns):
            raise RuntimeError(
                f"指数字段不符合预期：{list(index_df.columns)}"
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
        data_date = latest["date"].strftime("%Y-%m-%d")

        result["data_date"] = data_date
        result["index_close"] = float(latest["close"])
        result["index_return_5d_pct"] = round(
            (latest["close"] / index_df.iloc[-6]["close"] - 1) * 100,
            4,
        )
        result["index_return_20d_pct"] = round(
            (latest["close"] / index_df.iloc[-21]["close"] - 1) * 100,
            4,
        )

        # 2. 获取主力 MO 合约期权链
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

        required = ["看涨合约-持仓量", "看跌合约-持仓量"]
        if not all(c in chain.columns for c in required):
            raise RuntimeError(
                f"MO期权链缺少持仓量字段：{list(chain.columns)}"
            )

        call_oi = pd.to_numeric(
            chain["看涨合约-持仓量"], errors="coerce"
        ).fillna(0).sum()
        put_oi = pd.to_numeric(
            chain["看跌合约-持仓量"], errors="coerce"
        ).fillna(0).sum()

        if call_oi <= 0:
            raise RuntimeError("看涨期权总持仓量为零，无法计算PCR")

        result["main_mo_contract"] = contract
        result["call_open_interest"] = int(call_oi)
        result["put_open_interest"] = int(put_oi)
        result["oi_pcr"] = round(float(put_oi / call_oi), 6)
        result["status"] = "success"

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    # 无论成功或失败，都保存本次运行状态
    save_json(DAILY_FILE, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))

    # 失败时不把错误数据写入历史记录
    if result["status"] != "success":
        raise RuntimeError("行情更新失败，请查看上方错误信息")

    # 3. 读取历史数据并按交易日期更新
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

    # 当前程序尚未重新计算Skew时，保留同日已有的真实值
    record = {
        "data_date": current_date,
        "index_close": result["index_close"],
        "index_return_5d_pct": result["index_return_5d_pct"],
        "index_return_20d_pct": result["index_return_20d_pct"],
        "main_mo_contract": result["main_mo_contract"],
        "call_open_interest": result["call_open_interest"],
        "put_open_interest": result["put_open_interest"],
        "oi_pcr": result["oi_pcr"],
        "skew": old_record.get("skew"),
        "update_time_china": result["update_time_china"],
    }

    old_by_date[current_date] = record

    # 保留最近60个有数据的交易日
    history = sorted(
        old_by_date.values(),
        key=lambda item: item["data_date"]
    )[-HISTORY_DAYS:]

    save_json(HISTORY_FILE, history)

    print(
        f"历史数据保存成功：{len(history)}条；"
        f"最新日期：{current_date}"
    )


if __name__ == "__main__":
    main()
