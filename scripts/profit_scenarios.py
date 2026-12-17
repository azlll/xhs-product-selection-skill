#!/usr/bin/env python3
"""Calculate commission and profit scenarios without running product research."""
import argparse
import json
from pathlib import Path
from analysis_metrics import economics


def calculate(data):
    if not isinstance(data, dict):
        raise ValueError("输入必须是 JSON 对象")
    base = data.get("economics") or {}
    if not isinstance(base, dict):
        raise ValueError("economics 必须是对象")
    scenarios = data.get("scenarios") or {}
    if not isinstance(scenarios, dict):
        raise ValueError("scenarios 必须是对象")
    results = {}
    for label, case in scenarios.items():
        if not isinstance(case, dict):
            raise ValueError(f"{label} 情景必须是对象")
        results[label] = economics({**base, **case})
    if not results:
        results["输入订单数"] = economics(base)
    return {"version": 1, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        result = calculate(json.loads(args.input.read_text(encoding="utf-8-sig")))
        serialized = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(serialized)
        print(serialized, end="")
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
