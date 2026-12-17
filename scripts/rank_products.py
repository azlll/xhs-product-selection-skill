"""批量排序。缺失值给出区间，证据门槛独立于得分。"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
import re

from analysis_metrics import economics, market, number

LIMITS = dict(sales_30=30, image_25=25, visualization_15=15, price_15=15, persona_10=10, commission_5=5)
WEIGHTS = {"新号起量": [50,25,5,20], "稳定出单": [30,40,15,15],
           "利润优先": [20,30,40,10], "蓝海探索": [25,20,15,40]}
LEVELS = ["首测", "备选", "待核验", "观察", "淘汰"]


def instant(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("时间需含时区")
    return t


def recent_period(value, now):
    if not isinstance(value, str):
        return False
    if re.fullmatch(r"(?:近|最近|过去|滚动)\s*(?:[1-9]|[1-8]\d|90)\s*(?:天|日)|近[一1]周|近[一1]月|今日|昨天|昨日", value.strip()):
        return True
    dates = re.findall(r"\d{4}-\d\d-\d\d", value)
    if len(dates) != 2:
        return False
    try:
        start, end = [datetime.fromisoformat(day).date() for day in dates]
        return 0 <= (end-start).days < 90 and 0 <= (now.date()-end).days <= 7
    except ValueError:
        return False


def status(p, now):
    flag = p.get("freshness_status", "unknown")
    try:
        seen = instant(p["observed_at"])
        until = instant(p["valid_until"])
    except (ValueError, KeyError, AttributeError, TypeError):
        return flag if flag in ("snapshot_only", "historical", "stale") else "unknown"
    if seen > now:
        return "unknown"
    if now >= min(until, seen + timedelta(days=1)) or now.astimezone(seen.tzinfo).date() != seen.date():
        return "stale"
    if flag not in ("fresh", "snapshot_only", "historical", "stale"):
        return "unknown"
    if flag == "fresh" and not recent_period(p.get("data_period"), seen):
        return "snapshot_only"
    return flag


def known(value):
    return bool(value) and str(value).strip().lower() not in ("", "unknown", "累计", "页面累计", "未知", "待核验")


def complete(parts):
    return None if None in parts else sum(parts)


def period_days(period):
    if not isinstance(period, str):
        return None
    dates = re.findall(r"\d{4}-\d\d-\d\d", period)
    if len(dates) == 2:
        try:
            a,b = map(datetime.fromisoformat, dates)
            return (b-a).days + 1
        except ValueError:
            return None
    digits = re.search(r"([0-9]+)\s*[日天]", period)
    if digits:
        return int(digits[1])
    return {"近一周":7,"近1周":7,"今日":1,"昨天":1,"昨日":1}.get(period.strip())


def rank(p, mode, now):
    p = dict(p)
    for key in ("scores","reasons","score_sources","economics","scenarios","market"):
        if p.get(key) in (None, "unknown"):
            p[key] = {}
        if not isinstance(p[key],dict):
            raise ValueError(key+" 应为对象")
    if not known(p.get("evidence_confidence")):
        p["evidence_confidence"] = "D"
    if not known(p.get("gate")):
        p["gate"] = "unknown"
    name = p["name"].strip()
    if not name:
        raise ValueError("商品名为空")
    conf = p.get("evidence_confidence", "D").upper()
    gate = p.get("gate", "unknown").lower()
    if conf not in list("ABCD") or gate not in ("pass", "unknown", "fail"):
        raise ValueError("核验状态或置信度无效")
    fields = {k: number(p.get("scores", {}).get(k), v) for k,v in LIMITS.items()}
    trend = market(p.get("market"))
    if p["market"]:
        pct, growth = trend.get("percentile"), trend.get("growth")
        fields["sales_30"] = None
        if pct is not None and growth is not None and not p["market"].get("promotion"):
            fields["sales_30"] = round(.2*pct + max(0, min(10, 5+10*growth)), 2)
        if trend.get("daily") == 0:
            fields["sales_30"] = 0
    if p.get("image_status") == "pending":
        fields["image_25"] = None
    gaps = []
    if not p["market"] or not period_days(p.get("data_period")) or period_days(p.get("data_period")) != p["market"].get("days"):
        fields["sales_30"] = None
        gaps.append("成交周期与市场窗口未对齐")
    def supported(key):
        return all(isinstance(p[group].get(key), str) and known(p[group][key])
                   for group in ("reasons","score_sources"))
    for key in fields:
        if fields[key] is not None and not supported(key):
            gaps.append(key+" 缺理由或证据出处")
            fields[key] = None
    v = list(fields.values())
    flow, conv, total = complete(v[:3]), complete(v[3:]), complete(v)
    raw = p.get("economics") or {}
    money = economics(raw)
    scenarios = {label: economics({**raw, **case}) for label, case in p["scenarios"].items() if case not in (None,"unknown")}
    opportunity = number(p.get("opportunity"), 100)
    if not supported("opportunity"):
        opportunity = None
        gaps.append("竞争机会缺理由或证据出处")
    # 佣金只计入收益维度一次。
    dims = [None if flow is None else flow*100/70,
            None if None in v[3:5] else sum(v[3:5])*4,
            None if v[5] is None else v[5]*20, opportunity]
    unprofitable = money.get("warning") or money.get("net", 1) <= 0
    if unprofitable:
        dims[2] = 0
    low = sum((x or 0)*w for x,w in zip(dims, WEIGHTS[mode])) / 100
    high = low + sum(w for x,w in zip(dims, WEIGHTS[mode]) if x is None)
    score = round(low, 2) if None not in dims else None
    fresh = status(p, now)
    labels = ["近期销量", "商品图", "内容演示", "价格", "账号适配", "收益"]
    blockers = gaps + [label + "待核" for label, value in zip(labels, v) if value is None]
    if not p.get("market"):
        blockers.append("缺可比销量样本")
    if not known(p.get("reasons", {}).get("opportunity")):
        blockers.append("待补竞争样本说明")
    if unprofitable and mode == "新号起量" and p.get("loss_accepted") is not True:
        blockers.append("需确认起量投入上限")
    if unprofitable and mode == "新号起量" and "net" not in money:
        blockers.append("待计算最大投入")
    for ok, reason in [
        (gate == "pass", "品质或资质未通过核验"),
        (fresh == "fresh", "时效或统计周期不足"),
        (known(p.get("data_period")), "缺少近期销量周期"),
        (known(p.get("source")), "缺少站内来源"),
        (p.get("platform") == "小红书", "缺小红书成交证据"),
        (p.get("image_status") == "verified", "未看真实商品图"),
        (known(p.get("image_source")), "缺商品图出处"),
        (conf in ("A","B"), "证据不足"),
        (opportunity is not None, "缺竞争依据"),
        (money.get("commission") is not None, "佣金待核"),
        (mode != "利润优先" or "net" in money, "收益待核"),
        (not p.get("missing_critical"), "关键字段待核"),
    ]:
        if not ok:
            blockers.append(reason)
    if gate == "fail":
        level = "淘汰"
    elif conf == "D":
        level = "观察"
        blockers.append("仅可探索")
    elif blockers:
        level = "待核验"
    elif unprofitable and mode != "新号起量":
        level = "观察"
        blockers.append("收益不足")
    elif score >= 75 and flow >= 50 and conv >= 20 and v[0] > 0:
        level = "首测"
    elif score >= 60 or flow >= 50 or conv >= 20:
        level = "备选"
    else:
        level = "观察"
    if unprofitable and mode == "新号起量":
        blockers.append("预计无净收益，仅作起量测试")
    return dict(p, name=name, gate=gate, evidence_confidence=conf, scores=fields, flow_score=flow,
                conversion_score=conv, total_score=total, trend=trend, profit=money, estimates=scenarios,
                freshness_status=fresh, strategy_score=score, score_range=[round(low,2),round(high,2)],
                dimensions=dict(zip(("traffic","conversion","income","opportunity"),dims)),
                recommendation=level, blockers=blockers)


def calculate(data, mode=None, now=None):
    if isinstance(data, list):
        data = {"products":data}
    if not isinstance(data, dict):
        raise ValueError("输入应为数组或对象")
    mode = mode or data.get("strategy") or "稳定出单"
    if mode not in WEIGHTS or not isinstance(data.get("products"),list) or not data["products"]:
        raise ValueError("需要非空商品数组及有效策略")
    now = now or datetime.now().astimezone()
    rows, errors = [], []
    for i, p in enumerate(data["products"]):
        try:
            rows.append(rank(p,mode,now))
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as e:
            errors.append({"row":i+1,"reason":str(e)})
    rows.sort(key=lambda p:(LEVELS.index(p["recommendation"]), -p["score_range"][0],
                            p["evidence_confidence"],len(p["blockers"]), str(p.get("id") or p["name"])))
    return dict(version=2, strategy=mode, weights=WEIGHTS[mode], calculated_at=now.isoformat(),
                products=rows, errors=errors)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("-o","--output", type=Path)
    cli.add_argument("--strategy",choices=WEIGHTS)
    args = cli.parse_args()
    try:
        data = calculate(json.loads(args.input.read_text(encoding="utf-8-sig")),args.strategy)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            with args.output.open("x",encoding="utf-8") as f:
                f.write(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
        print("|商品|流量|转化|旧总分|策略分|建议|缺口或限制|\n|---|---|---|---|---|---|---|")
        for p in data["products"]:
            cells = [p[k] for k in ("name","flow_score","conversion_score","total_score","strategy_score","recommendation")]
            print("|"+"|".join(str(x).replace("|",r"\|").replace("\n"," ") if x is not None else "待核"
                               for x in cells+["、".join(p["blockers"])])+"|")
        for err in data["errors"]:
            print(err,file=sys.stderr)
        return 2 if data["errors"] else 0
    except (ValueError, OSError, AttributeError) as e:
        cli.error(str(e))


if __name__ == "__main__":
    sys.exit(main())
