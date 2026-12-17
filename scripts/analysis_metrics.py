"""可比期间的市场指标和按订单计算的佣金收益。"""
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from math import isfinite


def number(value, limit=None):
    if value is None or value == "unknown":
        return None
    if (type(value) not in (int, float) or not isfinite(value) or value < 0
            or (limit is not None and value > limit)):
        raise ValueError(f"数值越界或类型错误 {value!r}，上限 {limit}")
    return value


def series_values(value):
    if value in (None, "unknown"):
        return []
    if not isinstance(value, list):
        raise ValueError("市场样本必须为数组")
    return [number(x) for x in value]


def market(data):
    result = {"stage": "待观察"}
    if not data or data.get("comparable") is not True:
        return result
    days = number(data.get("days"))
    series = series_values(data.get("units"))
    if not days or not series or None in series:
        return result
    result.update(units=series, daily=round(series[-1] / days, 3))
    peers = series_values(data.get("peers"))
    if len(peers) >= 4 and None not in peers:
        result["percentile"] = round(100 * sum((x < series[-1]) + .5 * (x == series[-1])
                                               for x in peers) / len(peers), 2)
    if len(series) < 2:
        return result
    rates = [None if not a else round((b-a)/a, 5) for a, b in zip(series, series[1:])]
    result["growth"] = rates[-1]
    if series[-1] and not series[-2]:
        result["signal"] = "新增成交"
    if len(rates) >= 2 and None not in rates[-2:]:
        result["acceleration"] = round(rates[-1] - rates[-2], 5)
    if len(series) < 3 or data.get("promotion"):
        return result
    if data.get("seasonal_evidence") and series[-1] > series[-2]:
        result["stage"] = "季节性回升"
    elif series[-1] and series[-2] == 0:
        result["stage"] = "萌芽"
    elif None not in rates[-2:]:
        a, b = rates[-2:]
        if min(a, b) >= .1:
            result["stage"] = "增长"
        elif max(a, b) <= -.1:
            result["stage"] = "衰退"
        elif max(abs(a), abs(b)) < .1:
            result["stage"] = "饱和" if data.get("saturation_evidence") else "稳定"
    return result


def economics(data):
    def get(key, limit=None):
        x = number(data.get(key), limit)
        return None if x is None else Decimal(str(x))

    def money(x):
        return float(x.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))

    commission = get("commission")
    price, rate = get("price"), get("commission_rate", 1)
    if commission is None and None not in (price, rate):
        commission = price * rate
    result = {}
    if commission is None:
        return result
    result["commission"] = money(commission)
    loss = get("refund_loss", 1)
    if loss is None and commission:
        return result
    effective = commission * (1 - (loss or 0))
    result["effective"] = money(effective)
    ctr, cvr = get("ctr", 1), get("cvr", 1)
    if None not in (ctr, cvr):
        result["per_1000"] = money(1000 * ctr * cvr * effective)
    costs = [get(k) for k in ("sample_cost", "production_cost", "ad_cost")]
    variable = get("variable_cost")
    if effective == 0 or (variable is not None and effective <= variable):
        result["warning"] = "无法通过增加订单回本"
    if None in costs or variable is None:
        return result
    fixed = sum(costs)
    contribution = effective - variable
    result.update(fixed_cost=money(fixed), contribution=money(contribution))
    if contribution > 0:
        result["break_even_orders"] = int((fixed / contribution).to_integral_value(rounding=ROUND_CEILING))
    orders = get("orders")
    if orders is not None:
        result["net"] = money(orders * contribution - fixed)
    return result
