#!/usr/bin/env python3
"""從固定 commit 的上游檔案取出 PHP 節錄、授權與公開案例，或檢查 repo 內的副本是否逐字相同。

    python3 -I oracle/upstream.py check            # 連網下載後比對
    python3 -I oracle/upstream.py check --dir DIR  # 用先前 --save 的檔案比對
    python3 -I oracle/upstream.py write --save DIR # 重新產生

下載的檔案只當文字讀取，這支程式不執行任何 PHP。
"""
import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CODEIGNITER = ("codeigniter4/CodeIgniter4", "701cf7ba10b06639d323678ab1fb71d1c8e9b914")
GUZZLE = ("guzzle/psr7", "4243ec33b3f2f0e967d1f677e22ac92803a6007e")
SYMFONY = ("symfony/console", "ca9e455dab4dfbce4145917a602ac94630fecea8")
YII = ("yiisoft/strings", "c0c1362e16c178fcd4ee0d48cc8b8039dce99f37")
HTTP = ("symfony/http-foundation", "7c90173051051338c49bc6bfb900b3862f6c1a6f")
YII_ARRAYS = ("yiisoft/arrays", "5856bd14bdf408df21112666c2ff3b3e72a64086")
SHEET = ("PHPOffice/PhpSpreadsheet", "def352a2654012f85e79c0a77fef1a76d5988a16")
NETTE = ("nette/utils", "a3f9e75b5f669d6fa509343d14b450a66212c7a6")

# lines 是一段 (起, 迄)，或同一檔案的好幾段；好幾段時在 original.php 裡依序用一個空行隔開。
# dependency 是另一個檔案裡、函式實際會呼叫到的部分，存成 dependency.php。
TASKS = {
    "01-compare-rules": {
        "repo": CODEIGNITER, "file": "system/Validation/Rules.php", "lines": [(83, 104), (140, 149), (225, 246)],
        "context": ["declare(strict_types=1);", "namespace CodeIgniter\\Validation;", "class Rules"],
        "test": "tests/system/Validation/RulesTest.php", "license": "LICENSE",
    },
    "02-date-to-excel": {
        "repo": SHEET, "file": "src/PhpSpreadsheet/Shared/Date.php", "lines": [(19, 20), (57, 57), (333, 367)],
        "context": ["namespace PhpOffice\\PhpSpreadsheet\\Shared;", "class Date"],
        "test": "tests/data/Shared/Date/FormattedPHPToExcel1900.php", "license": "LICENSE",
    },
    "03-size-to-bytes": {
        "repo": YII, "file": "src/NumericHelper.php", "lines": [(30, 60), (140, 166)],
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Strings;",
                    "use InvalidArgumentException;", "final class NumericHelper"],
        "test": "tests/NumericHelperTest.php", "license": "LICENSE.md",
    },
    "04-truncate": {
        "repo": NETTE, "file": "src/Utils/Strings.php",
        "lines": [(110, 128), (256, 276), (389, 400), (552, 586), (721, 741)],
        "context": ["<?php declare(strict_types=1);", "namespace Nette\\Utils;", "class Strings"],
        "dependency": {
            "file": "src/Utils/Callback.php", "lines": (21, 50),
            "context": ["namespace Nette\\Utils;", "final class Callback"],
        },
        "test": "tests/Utils/Strings.truncate().phpt", "license": "license.md",
    },
    "05-query-parse": {
        "repo": GUZZLE, "file": "src/Query.php", "lines": (13, 65),
        "context": ["declare(strict_types=1);", "namespace GuzzleHttp\\Psr7;", "final class Query"],
        "test": "tests/QueryTest.php", "license": "LICENSE",
    },
    "06-array-merge": {
        "repo": YII_ARRAYS, "file": "src/ArrayHelper.php", "lines": [(147, 160), (1392, 1423)],
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Arrays;", "final class ArrayHelper"],
        "test": "tests/ArrayHelper/MergeTest.php", "license": "LICENSE.md",
    },
    "07-format-time": {
        "repo": SYMFONY, "file": "Helper/Helper.php", "lines": (139, 179),
        "context": ["namespace Symfony\\Component\\Console\\Helper;",
                    "abstract class Helper implements HelperInterface"],
        "test": "Tests/Helper/HelperTest.php", "license": "LICENSE",
    },
    "08-header-split": {
        "repo": HTTP, "file": "HeaderUtils.php", "lines": [(45, 78), (153, 156), (287, 328)],
        "context": ["namespace Symfony\\Component\\HttpFoundation;", "class HeaderUtils"],
        "test": "Tests/HeaderUtilsTest.php", "license": "LICENSE",
    },
    "09-parse-path": {
        "repo": YII, "file": "src/StringHelper.php", "lines": (536, 616),
        "context": ["declare(strict_types=1);", "namespace Yiisoft\\Strings;",
                    "use InvalidArgumentException;", "final class StringHelper"],
        "test": "tests/StringHelperTest.php", "license": "LICENSE.md",
    },
    "10-fraction-format": {
        "repo": SHEET, "file": "src/PhpSpreadsheet/Style/NumberFormat/FractionFormatter.php", "lines": (7, 104),
        "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;",
                    "class FractionFormatter extends BaseFormatter"],
        "dependency": {
            "file": "src/PhpSpreadsheet/Style/NumberFormat/BaseFormatter.php", "lines": (9, 13),
            "context": ["namespace PhpOffice\\PhpSpreadsheet\\Style\\NumberFormat;", "abstract class BaseFormatter"],
        },
        "test": "tests/data/Style/NumberFormatFractions.php", "license": "LICENSE",
    },
}


class Source:
    def __init__(self, directory, save):
        self.directory, self.save = directory, save

    def get(self, repo, name):
        path, sha = repo
        flat = f"{path}/{name}".replace("/", "__")
        if self.directory:
            return (self.directory / flat).read_bytes()
        url = f"https://raw.githubusercontent.com/{path}/{sha}/{name}"
        request = urllib.request.Request(url, headers={"User-Agent": "curl"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
        if self.save:
            self.save.mkdir(parents=True, exist_ok=True)
            (self.save / flat).write_bytes(data)
        return data


# --- 讀取測試資料表裡的 PHP 字面值 ---

TOKEN = re.compile(r"""
    (?P<skip>\s+|//[^\n]*)
  | '(?P<sq>(?:[^'\\]|\\.)*)'
  | "(?P<dq>(?:[^"\\$]|\\t)*)"
  | (?P<float>-?\d+\.\d+)
  | (?P<int>-?\d+)
  | (?P<word>null|true|false)
  | (?P<punct>=>|\[|\]|,)
""", re.X | re.S)


def php_literal(text):
    """解析只含字串、數字、null、布林與陣列的 PHP 字面值，回傳帶型別標記的 JSON 值。"""
    tokens, pos = [], 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unsupported PHP literal near {text[pos:pos + 30]!r}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "sq":
            # 單引號字串只有 \\ 與 \' 兩種跳脫，其他反斜線照留。
            tokens.append(("val", {"t": "str", "v": re.sub(r"\\([\\'])", r"\1", m["sq"])}))
        elif kind == "dq":  # 測試資料裡只用到 \t 這一種跳脫，其他一律在比對 TOKEN 時就報錯
            tokens.append(("val", {"t": "str", "v": m["dq"].replace("\\t", "\t")}))
        elif kind in ("int", "float"):
            tokens.append(("val", {"t": kind, "v": m[kind]}))
        elif kind == "word":
            word = m["word"]
            tokens.append(("val", {"t": "null"} if word == "null" else {"t": "bool", "v": word == "true"}))
        elif kind == "punct":
            tokens.append((m["punct"], None))

    def value(i):
        kind, val = tokens[i]
        if kind == "val":
            return val, i + 1
        if kind != "[":
            raise ValueError(f"unexpected token {kind}")
        i, pairs, keyed = i + 1, [], False
        while tokens[i][0] != "]":
            item, i = value(i)
            if tokens[i][0] == "=>":
                keyed = True
                key = item
                item, i = value(i + 1)
            else:
                taken = [int(k["v"]) for k, _ in pairs if k["t"] == "int"]
                key = {"t": "int", "v": str(max(taken) + 1 if taken else 0)}
            pairs.append([array_key(key), item])
            if tokens[i][0] == ",":
                i += 1
        if keyed:
            return {"t": "map", "v": pairs}, i + 1
        return {"t": "list", "v": [p[1] for p in pairs]}, i + 1

    result, end = value(0)
    if end != len(tokens):
        raise ValueError("trailing tokens")
    return result


def array_key(key):
    if key["t"] == "str" and re.fullmatch(r"0|-?[1-9]\d{0,17}", key["v"]):
        return {"t": "int", "v": key["v"]}
    return key


def table(source, function, opener="return ["):
    """取出 data provider 裡每一列，附行號。"""
    start = source.index(f"function {function}(")
    begin = source.index(opener, start) + len(opener) - 1
    end = source.index("\n        ];", begin) + len("\n        ]")
    rows = php_literal(source[begin:end])["v"]
    lines = [i for i, line in enumerate(source.splitlines(), 1)
             if source.count("\n", 0, begin) + 1 < i <= source.count("\n", 0, end)
             and line.strip().startswith("[")]
    if len(lines) != len(rows):
        raise ValueError(f"{function}: {len(rows)} rows but {len(lines)} source lines")
    return list(zip(lines, (row["v"] for row in rows)))


def data_file(source):
    """整個檔案就是 return [...]; 的測試資料，每一列跨好幾行，可能有名稱當鍵。"""
    rows = php_literal(source[source.index("return [") + len("return "):source.rindex(";")])["v"]
    lines = [i for i, line in enumerate(source.splitlines(), 1) if re.fullmatch(r"    (?:'[^']*' => )?\[", line)]
    if len(lines) != len(rows):
        raise ValueError(f"{len(rows)} rows but {len(lines)} source lines")
    return list(zip(lines, (row[1]["v"] if isinstance(row, list) else row["v"] for row in rows)))


STRING = r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*\""""


def phpt_string(literal):
    r""".phpt 斷言裡的字串：單引號只有 \\ 與 \' 兩種跳脫，雙引號只用到 \u{...}。"""
    body = literal[1:-1]
    if literal[0] == "'":
        return re.sub(r"\\([\\'])", r"\1", body)
    if "$" in body or "\\" in re.sub(r"\\u\{[0-9A-Fa-f]+\}", "", body):
        raise ValueError(f"unsupported PHP string {literal!r}")
    return re.sub(r"\\u\{([0-9A-Fa-f]+)\}", lambda m: chr(int(m[1], 16)), body)


def phpt_calls(source):
    """取出每一行 Assert::same(期望, Strings::truncate(...))，附行號。省略的第三個參數補上原函式的預設值。"""
    assign = re.compile(rf"\s*\$(\w+) = ({STRING});")
    call = re.compile(rf"\s*Assert::same\(({STRING}), Strings::truncate\("
                      rf"(\$\w+|{STRING}), (-?\d+)(?:, ({STRING}))?\)\);")
    variables, rows = {}, []
    for n, line in enumerate(source.splitlines(), 1):
        if m := assign.match(line):
            variables[m[1]] = phpt_string(m[2])
        elif m := call.match(line):
            expected, subject, limit, append = m.groups()
            subject = variables[subject[1:]] if subject.startswith("$") else phpt_string(subject)
            append = "\u2026" if append is None else phpt_string(append)
            rows.append((n, [subject, int(limit), append], phpt_string(expected)))
    if len(rows) != source.count("Assert::same("):
        raise ValueError(f"phpt: {len(rows)} rows but {source.count('Assert::same(')} assertions")
    return rows


def merge_cases(test):
    """MergeTest 的資料是測試方法裡的區域變數。只取呼叫 merge 的測試，和資料表裡不限深度的那一組。"""
    def literal(start, marker):
        begin = test.index(marker, start) + len(marker)
        return php_literal(test[begin:test.index(";\n", begin)])

    def line(index):
        return test.count("\n", 0, index) + 1

    rows = []
    for name, variables in [("testEmptyMerge", []), ("testMerge", ["a", "b", "c"]),
                            ("testMergeWithNullValues", ["a", "b"]),
                            ("testMergeIntegerKeyedArraysWithSameValue", ["a", "b", "c"])]:
        start = test.index(f"function {name}(")
        call = test.index("ArrayHelper::merge(", start)
        expected = literal(start, "$expected = ") if variables else {"t": "list", "v": []}
        rows.append((line(call), [literal(start, f"${v} = ") for v in variables], {"return": expected}))
    begin = test.index("'unlimited' => ")
    expected, depth = php_literal(
        test[begin + len("'unlimited' => "):test.index("'without-recursion'")].rstrip(" \n,"))["v"]
    if depth != {"t": "null"}:
        raise ValueError("the unlimited row has a depth limit")
    start = test.index("function testParametrizedMerge(")
    rows.append((line(begin), [literal(start, f"$array{n} = ") for n in (1, 2, 3)], {"return": expected}))
    return rows


def line_of(source, snippet):
    if source.count(snippet) != 1:
        raise ValueError(f"expected exactly one {snippet!r}")
    return source.count("\n", 0, source.index(snippet)) + 1


def s(v):
    return {"t": "str", "v": v}


def i(v):
    return {"t": "int", "v": str(v)}


def b(v):
    return {"t": "bool", "v": v}


def public_cases(task, test):
    """回傳 [(行號, 參數, 原測試的斷言)]。"""
    if task == "01-compare-rules":
        # 原測試把參數嵌進 "greater_than[{$second}]" 再跑整個驗證流程；$second 是 null 時函式收到的是空字串。
        # 這裡改成直接呼叫：[方法名, 值, 參數]。testNotInList 用的是另一個函式，不收。
        return [(n, [s(rule), value, s("") if param["t"] == "null" else param], {"return": result})
                for provider, rule in [("provideGreaterThan", "greater_than"),
                                       ("provideGreaterThanEqual", "greater_than_equal_to"),
                                       ("provideLessThan", "less_than"),
                                       ("provideLessThanEqual", "less_than_equal_to"),
                                       ("provideInList", "in_list")]
                for n, (value, param, result) in table(test, provider, "yield from [")]
    if task == "02-date-to-excel":
        # 資料表只給前 3 或 6 個引數，其餘補上 PHP 簽名的預設值（時分秒 0、calendar null）。
        defaults = [i(0), i(0), i(0), {"t": "null"}]
        return [(n, r[1:] + defaults[len(r) - 4:], {"return": r[0]}) for n, r in data_file(test)]
    if task == "04-truncate":
        return [(n, [s(a), i(m), s(e)], {"return": s(r)}) for n, (a, m, e), r in phpt_calls(test)]
    if task == "05-query-parse":
        rows = [(n, [r[0], b(True)], {"return": r[1]}) for n, r in table(test, "parseQueryProvider")]

        def single(snippet, args, key, val):
            rows.append((line_of(test, snippet), args, {"return": {"t": "map", "v": [[s(key), s(val)]]}}))
        line_of(test, "$str = 'foo%20=bar';")
        single("self::assertSame(['foo%20' => 'bar'], $data);", [s("foo%20=bar"), b(False)], "foo%20", "bar")
        single("Psr7\\Query::parse('var=foo+bar', PHP_QUERY_RFC3986);", [s("var=foo+bar"), i(2)], "var", "foo+bar")
        single("Psr7\\Query::parse('var=foo+bar', PHP_QUERY_RFC1738);", [s("var=foo+bar"), i(1)], "var", "foo bar")
        return rows
    if task == "03-size-to-bytes":
        name = "dataConvertHumanReadableSizeToBytes"
        return ([(n, r[:1], {"return": r[1]}) for n, r in table(test, name)]
                + [(n, r[:1], {"throw": {"class": "InvalidArgumentException", "message": r[1]}})
                   for n, r in table(test, name + "WithInvalidStrings")])
    if task == "06-array-merge":
        return merge_cases(test)
    if task == "08-header-split":
        return [(n, r[1:], {"return": r[0]}) for n, r in table(test, "provideHeaderToSplit")]
    if task == "10-fraction-format":
        return [(n, r[1:], {"return": r[0]}) for n, r in data_file(test)]
    if task == "07-format-time":
        return [(n, [r[0], r[2]], {"return": r[1]}) for n, r in table(test, "formatTimeProvider")]
    rows = [(n, r[:4], {"return": r[4]}) for n, r in table(test, "dataParsePath")]
    for snippet, args, message in [
        ("StringHelper::parsePath('key1..key2.key3', '..');", ["key1..key2.key3", "..", "\\"],
         "Only 1 character is allowed for delimiter."),
        ("StringHelper::parsePath('key1.key2.key3', '.', '//');", ["key1.key2.key3", ".", "//"],
         "Only 1 escape character is allowed."),
        ("StringHelper::parsePath('key1.key2.key3', '.', '.');", ["key1.key2.key3", ".", "."],
         "Delimiter and escape character must be different."),
    ]:
        line_of(test, message)
        rows.append((line_of(test, snippet), [s(a) for a in args] + [b(False)],
                     {"throw": {"class": "InvalidArgumentException", "message": s(message)}}))
    return rows


def dump_cases(task, cases):
    body = ",\n".join("    " + json.dumps(c, ensure_ascii=False) for c in cases)
    return f'{{\n  "task": "{task}",\n  "cases": [\n{body}\n  ]\n}}\n'.encode()


def excerpt_of(source, repo, spec):
    """回傳 (整個檔案, 節錄, 有幾段就幾個網址)。"""
    full = source.get(repo, spec["file"])
    lines = full.splitlines(keepends=True)
    for context in spec["context"]:
        if (context + "\n").encode() not in lines:
            raise ValueError(f"{spec['file']}: upstream file lacks line {context!r}")
    ranges = spec["lines"] if isinstance(spec["lines"], list) else [spec["lines"]]
    excerpt = b"\n".join(b"".join(lines[first - 1:last]) for first, last in ranges)
    path, sha = repo
    return full, excerpt, [f"https://github.com/{path}/blob/{sha}/{spec['file']}#L{a}-L{b}" for a, b in ranges]


def build(source):
    files, assertions = {}, {}
    for task, spec in TASKS.items():
        repo, sha = spec["repo"]
        full, excerpt, urls = excerpt_of(source, spec["repo"], spec)
        test = source.get(spec["repo"], spec["test"]).decode()
        meta = {
            "repo": repo, "commit": sha, "file": spec["file"], "lines": spec["lines"],
            "url": urls if isinstance(spec["lines"], list) else urls[0],
            "test_url": f"https://github.com/{repo}/blob/{sha}/{spec['test']}",
            "file_context": spec["context"],
            "excerpt_sha256": hashlib.sha256(excerpt).hexdigest(),
            "full_file_sha256": hashlib.sha256(full).hexdigest(),
        }
        if "dependency" in spec:
            other = spec["dependency"]
            other_full, other_excerpt, other_urls = excerpt_of(source, spec["repo"], other)
            files[f"tasks/{task}/dependency.php"] = other_excerpt
            meta["dependency"] = {
                "file": other["file"], "lines": other["lines"], "url": other_urls[0],
                "file_context": other["context"],
                "excerpt_sha256": hashlib.sha256(other_excerpt).hexdigest(),
                "full_file_sha256": hashlib.sha256(other_full).hexdigest(),
            }
        cases, asserted = [], {}
        for n, (line, args, outcome) in enumerate(public_cases(task, test), 1):
            case_id = f"pub-{n:02d}"
            cases.append({"id": case_id, "source": f"{spec['test']}:{line}", "args": args})
            asserted[case_id] = outcome
        files[f"tasks/{task}/original.php"] = excerpt
        files[f"tasks/{task}/source.json"] = (json.dumps(meta, indent=2) + "\n").encode()
        files[f"tasks/{task}/LICENSE"] = source.get(spec["repo"], spec["license"])
        files[f"tasks/{task}/public_cases.json"] = dump_cases(task, cases)
        assertions[task] = asserted
    files["oracle/upstream_assertions.json"] = (json.dumps(assertions, ensure_ascii=False, indent=1) + "\n").encode()
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["check", "write"])
    parser.add_argument("--dir", type=Path, help="改讀這個目錄裡的上游檔案，不連網")
    parser.add_argument("--save", type=Path, help="把下載的上游檔案存到這個目錄")
    options = parser.parse_args()
    bad = 0
    for name, data in build(Source(options.dir, options.save)).items():
        path = ROOT / name
        if options.action == "write":
            path.write_bytes(data)
            print("wrote", name)
        elif path.exists() and path.read_bytes() == data:
            print("same ", name)
        else:
            print("DIFF ", name)
            bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
