#!/usr/bin/env python3
"""用隨機但合理的輸入，比對參考實作和原 PHP 的結果（第 2、3、8、10 題）。

    python3 references/fuzz.py 10-fraction-format --count 5000 --seed 1
    python3 references/fuzz.py 10-fraction-format --solution references/10-fraction-format/wrong_x/solution.go

PHP 在和 oracle/generate.sh 相同設定的容器裡執行；Go 直接在本機執行，所以只能用來跑自己寫的實作。
"""
import argparse
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import grade  # noqa: E402

RUNNER = """package main

import (
	"encoding/json"
	"os"

	"phpport/internal/harness"
)

func main() {
	var in struct {
		Cases []struct {
			ID   string          `json:"id"`
			Args []harness.Value `json:"args"`
		} `json:"cases"`
	}
	if err := json.NewDecoder(os.Stdin).Decode(&in); err != nil {
		panic(err)
	}
	out := map[string]harness.Outcome{}
	for _, c := range in.Cases {
		o, err := harness.Invoke(c.Args)
		if err != nil {
			panic(c.ID + ": " + err.Error())
		}
		out[c.ID] = o
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		panic(err)
	}
}
"""


def text(value):
    return {"t": "str", "v": value}


def number(r):
    """人會寫的數字，少數不是合法數字。"""
    whole = str(r.choice([0, 1, 5, 10, 64, 100, 512, 1024, r.randrange(10000), r.randrange(10**9)]))
    return r.choice([
        lambda: whole,
        lambda: f"{whole}.{r.randrange(1000)}",
        lambda: f"{r.randrange(100)}.{r.randrange(100):02d}",
        lambda: f".{r.randrange(1, 100)}",
        lambda: f"{r.randrange(100)}.",
        lambda: f"{r.randrange(1, 100)}e{r.randrange(-3, 4)}",
        lambda: f"{r.randrange(1, 10)}.{r.randrange(10)}E+{r.randrange(4)}",
        lambda: f"{r.randrange(1, 10)},{r.randrange(1000):03d}",
        lambda: f"1.{r.randrange(10)}.{r.randrange(10)}",
        lambda: "", lambda: "NaN", lambda: "0x1F", lambda: "1_000", lambda: ".", lambda: "0x1p4",
        lambda: str(r.randrange(10**13, 10**14)),
    ])()


def date_case(r):
    """多數是一般日期，其餘讓月、日、時分秒超出範圍，或用很小、很大、負的年份。"""
    def number(usual, limit):
        return r.choice([usual] * 6 + [lambda: r.randrange(-40, 80), lambda: r.randrange(-limit, limit + 1)])()

    year = number(lambda: r.choice([1899, 1900, 1901, 1904, r.randrange(1900, 2100), r.randrange(-1200, 13000)]), 10**9)
    seconds = number(lambda: r.randrange(60), 10**9)
    numbers = [year, number(lambda: r.randrange(1, 13), 10**9), number(lambda: r.randrange(1, 29), 10**9),
               number(lambda: r.randrange(24), 10**9), number(lambda: r.randrange(60), 10**9)]
    calendar = r.choice([None, None, None, 1900, 1904, 0, r.randrange(1890, 1920)])
    if r.random() < .3:
        seconds = {"t": "float", "v": repr(float(seconds) + r.choice([0.0, 0.001, 0.1, 0.5, 0.999999]))}
        if abs(float(seconds["v"])) > 10**9:
            seconds = {"t": "float", "v": "0.5"}
    else:
        seconds = {"t": "int", "v": str(seconds)}
    return ([{"t": "int", "v": str(n)} for n in numbers] + [seconds]
            + [{"t": "null"} if calendar is None else {"t": "int", "v": str(calendar)}])


def size_case(r):
    space = lambda p: r.choice([" ", "  ", "\t", "\n", "\u00a0", "\v", "\f", "\r\n"]) if r.random() < p else ""  # noqa: E731
    unit = r.choice(["k", "K", "m", "M", "g", "G", "t", "T", "p", "P", "kB", "MB", "GB", "TB", "PB",
                     "KiB", "MiB", "GiB", "TiB", "PiB", "KB", "kb", "Mb", "B", "bytes", "mib", "EB", "位元組", "µB", ""])
    value = number(r)
    if unit[:1] in ("P", "p", "E", "T", "t") or (len(value) > 10 and unit[:1] in "GgMm"):  # 不超出 int64
        value = value[:3]
    return [text(space(.1) + r.choice(["", "", "", "", "-", "+"]) + value + space(.25) + unit + space(.1))]


def header_case(r):
    separators = r.choice([",", ";", "=", " ", ",;", ";=", ",=", ",;=", ", ", ";, ", "\t", ",;= ", "&=", ":", "/",
                           "\0", ",\0", "\0,", "\0=", "0", ",0", "0,", ";0=", "=00"])
    word = lambda: r.choice(["foo", "bar", "q", "0.8", "text/html", "*", "a\\b", "a\\", "中文", "x'y", "max-age",  # noqa: E731
                             "\u00a0", "0", "10", "a0b", "x\0y", "\0", "C:\\dir"])
    quoted = lambda: '"' + "".join(r.choice(["a", "b c", ",", ";", "=", "\\\"", "\\\\", "\\n", " ", "中", "\n", "\\\n"])  # noqa: E731
                                   for _ in range(r.randrange(4))) + r.choice(['"', '"', '"', '"', '"', "", "\\"])
    pieces = [r.choice([word, word, word, quoted, lambda: r.choice(separators), lambda: r.choice(separators),
                        lambda: r.choice([",", ";", "=", " ", "  ", "\t", "\r\n ", "\f", "\v"])])()
              for _ in range(r.randrange(12))]
    return [text("".join(pieces)), text(separators)]


def fraction_case(r):
    tick = r.choice([2, 3, 4, 7, 8, 10, 12, 16, 18, 20, 32, 60, 64, 100])
    value = r.choice([
        lambda: round(r.uniform(0, 100), r.randrange(1, 5)),
        lambda: r.randrange(200) + r.randrange(tick) / tick,
        lambda: round(r.randrange(20) + r.choice([.001, .01, .99, .999, .9999, .49, .51]), 4),
        lambda: r.uniform(0, 10),
        lambda: round(r.uniform(0, 10**r.randrange(3, 17)), 2),
        lambda: float(r.randrange(50)),
        lambda: 0.1 * r.randrange(1, 60),
    ])() * r.choice([1, 1, 1, -1])
    kind = r.random()
    if kind < .75:
        value = {"t": "float", "v": repr(value)}
    elif kind < .85:
        value = {"t": "int", "v": str(int(value))}
    elif kind < .97:
        value = text(r.choice(["", "", " ", "\n", "+"]) + f"{abs(value):.{r.randrange(5)}f}" + r.choice(["", "", " ", " kg", "e1", "e", ",5"]))
    else:
        value = r.choice([{"t": "null"}, {"t": "bool", "v": True}, {"t": "bool", "v": False}, text(""), text("n/a")])
    whole = r.choice(["# ", "# ", "# ", "0 ", "? ", "", "", "#", "0", "?? ", "#,##0 ", '"約 "# ', "* # ", "# #", "# #0", "$# ", '?" "', '"$"? ', "*? "])
    bottom = r.choice(["?", "??", "???", "????", "?????", "#", "##", "0", "00", "2", "4", "8", "10", "16", "100", "64", "32", "7"])
    return [value, text(whole + r.choice(["?", "??", "???", "0", "#"]) + r.choice(["/"] * 9 + ['"/"']) + r.choice([bottom] * 9 + [f'"{bottom}"']) + r.choice(["", "", "", '" 吋"', "_)"]))]


CASES = {"02-date-to-excel": date_case, "03-size-to-bytes": size_case, "08-header-split": header_case, "10-fraction-format": fraction_case}


def run_php(task, cases_file):
    image = re.search(r"ORACLE_IMAGE='([^']+)'", (ROOT / "oracle" / "generate.sh").read_text())[1]
    mounts = [(ROOT / "oracle", "/work/oracle"), (ROOT / "tasks", "/work/tasks"), (cases_file, "/work/cases.json")]
    done = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
         "--security-opt", "no-new-privileges", "--user", "65534:65534", "--env", f"ORACLE_IMAGE={image}",
         *(part for src, dst in mounts for part in ("--mount", f"type=bind,src={src},dst={dst},readonly")),
         image, "php", "-n", "/work/oracle/generate.php", task, f"/work/tasks/{task}/original.php", "/work/cases.json"],
        capture_output=True, check=True)
    return json.loads(done.stdout)["results"]


def run_go(task, solution, cases_file, work):
    module = work / "module"
    shutil.copytree(ROOT / "tasks" / task, module)
    shutil.copy(solution, module / "solution.go")
    (module / "internal" / "fuzz").mkdir()
    (module / "internal" / "fuzz" / "main.go").write_text(RUNNER)
    env = {**os.environ, "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local"}
    with cases_file.open("rb") as stdin:
        done = subprocess.run(["go", "run", "./internal/fuzz"], cwd=module, env=env, stdin=stdin,
                              stdout=subprocess.PIPE, check=True)
    return json.loads(done.stdout)


def compare(task, solution, count, seed):
    """回傳 (案例, PHP 結果, 不同的案例 [(參數, PHP, Go)])。"""
    r = random.Random(seed)
    unique = {}
    while len(unique) < count:
        args = CASES[task](r)
        unique[json.dumps(args)] = args
    cases = {f"f{i}": args for i, args in enumerate(unique.values())}
    with tempfile.TemporaryDirectory(prefix="php-to-go-") as work:
        work = Path(work).resolve()
        cases_file = work / "cases.json"
        cases_file.write_text(json.dumps({"cases": [{"id": i, "args": a} for i, a in cases.items()]}))
        php, go = run_php(task, cases_file), run_go(task, solution, cases_file, work)
    pairs = [(a, grade.normalize_outcome(php[i]), grade.normalize_outcome(go[i])) for i, a in cases.items()]
    return cases, php, [p for p in pairs if p[1] != p[2]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", choices=CASES)
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--solution", type=Path)
    parser.add_argument("--show", type=int, default=10)
    options = parser.parse_args()
    solution = options.solution or HERE / options.task / "correct" / "solution.go"
    cases, php, different = compare(options.task, solution, options.count, options.seed)
    kinds = collections.Counter("throw" if "throw" in o else "return" for o in php.values())
    print(f"{options.task}：{len(cases)} 筆不重複輸入（{dict(kinds)}），和 PHP 不同 {len(different)} 筆")
    for args, expected, actual in different[:options.show]:
        print("  輸入", ", ".join(grade.show(grade.normalize(a)) for a in args))
        print("    PHP", grade.show(expected))
        print("    Go ", grade.show(actual))
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
