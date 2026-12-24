#!/usr/bin/env python3
"""用正式標準答案評分所有參考與錯誤實作，列出每筆隱藏案例被哪些錯誤實作抓到。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import grade  # noqa: E402


def main():
    ok = True
    for task in grade.TASKS:
        print(f"\n## {task}\n")
        caught = {}
        for solution in sorted((HERE / task).glob("*/solution.go")):
            name = solution.parent.name
            report = grade.grade(task, solution.read_bytes())
            print(f"- `{name}`：公開 {report['public']['passed']}/{report['public']['total']}，"
                  f"隱藏 {report['hidden']['passed']}/{report['hidden']['total']}，"
                  f"失敗類別 {report['failed_behaviors'] or '無'}")
            ok &= report["solved"] == (name == "correct")
            for failure in report["failures"]:
                caught.setdefault(failure["id"], []).append(name)
        print("\n| 隱藏案例 | 行為 | 說明 | 會抓到的錯誤實作 |\n|---|---|---|---|")
        for case in grade.load_cases(task):
            if case["set"] == "hidden":
                names = "、".join(n.removeprefix("wrong_") for n in caught.get(case["id"], [])) or "**沒有**"
                print(f"| {case['id']} | {case['behavior']} | {case['note'].replace('|', chr(92) + '|')} | {names} |")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
