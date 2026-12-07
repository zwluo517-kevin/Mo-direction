
import json
import os
from datetime import datetime, timezone, timedelta

import akshare as ak
import pandas as pd

CHINA_TZ = timezone(timedelta(hours=8))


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
        "error": None,
    }

    try:
        # 获取中证1000指数日线
        index_df = ak.index_zh_daily_sina(symbol="sh000852")
        if index_df is None or index_df.empty:
            raise RuntimeError("中证1000指数历史行情为空")

        required = {"date", "close"}
        if not required.issubset(index_df.columns):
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
        result["data_date"] = latest["date"].strftime("%Y-%m-%d")
        result["index_close"] = float(latest["close"])
        result["index_return_5d_pct"] = round(
            (latest["close"] / index_df.iloc[-6]["close"] - 1) * 100,
            4,
        )
        result["index_return_20d_pct"] = round(
            (latest["close"] / index_df.iloc[-21]["close"] - 1) * 100,
            4,
        )

        # 获取主力 MO 到期月份期权链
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

        required_chain = [
            "看涨合约-持仓量",
            "看跌合约-持仓量",
        ]
        if not all(c in chain.columns for c in required_chain):
            raise RuntimeError(
                f"MO期权链缺少持仓量字段：{list(chain.columns)}"
            )

        call_oi = pd.to_numeric(
            chain["看涨合约-持仓量"], errors="coerce"
        ).fillna(0).sum()
        put_oi = pd.to_numeric(
            chain["看跌合约-持仓量"], errors="coerce"
        ).fillna(0).sum()

        result["main_mo_contract"] = contract
        result["call_open_interest"] = int(call_oi)
        result["put_open_interest"] = int(put_oi)
        result["oi_pcr"] = (
            round(float(put_oi / call_oi), 6)
            if call_oi > 0
            else None
        )
        result["status"] = "success"

    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    with open("daily_data.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(json.dumps(result, ensure_ascii=False, indent=2))

    if result["status"] != "success":
        raise RuntimeError("行情更新检查失败，请查看上方错误信息")


if __name__ == "__main__":
    main()
