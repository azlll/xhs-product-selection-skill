# 独立收益测算

只计算佣金或利润时，不启动类目、账号适配和市场筛选。只询问会改变结果的字段：订单规格对应的成交价和佣金、退款失佣、固定投入、每单变动成本、订单情景。用户没有成本资料时保留未知，分别报告可得的佣金与无法计算的净收益。

默认对话测算。仅允许文件计算时在临时目录或已授权的任务目录的 data/profit-input.json 写入数据。佣金可直接填 commission，或填写 price 与 commission_rate；比例用 0 至 1。成本没有发生时才填 0。每种情景单独填订单数。

```json
{
  "economics": {
    "price": 19.9,
    "commission_rate": 0.15,
    "refund_loss": null,
    "sample_cost": 19.9,
    "production_cost": null,
    "ad_cost": null,
    "variable_cost": null
  },
  "scenarios": {
    "10单": {"orders": 10},
    "100单": {"orders": 100}
  }
}
```

运行 `python3 -B "$S/scripts/profit_scenarios.py" "$T/data/profit-input.json"`。结果分开显示名义佣金、退款调整后佣金、固定成本、变动成本和净收益。缺任何必要成本时，不生成净收益；不把累计销量或兴趣人数转换成订单预测。跨 SKU、佣金规则或售价变动时分别建模。

聊天末段「👉 下一步」针对所问口径给行动。只问佣金就说明如何核对结算单数。问净收益时只补未知的退款失佣比例和实际成本，不询问定位。
