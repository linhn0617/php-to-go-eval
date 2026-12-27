"""檢查題目檔案本身：起始檔能編譯、標準答案和上游測試相符、受測者看不到隱藏資料。"""
import base64
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "references")]
import fuzz  # noqa: E402
import grade  # noqa: E402

# 交給受測者的檔案就是 tasks/<題目>/ 底下全部，不多不少。
VISIBLE = {
    "LICENSE", "go.mod", "internal/harness/call.go", "internal/harness/codec.go", "original.php",
    "public_cases.json", "public_expected.json", "public_test.go", "solution.go", "source.json",
    "task.md", "types.go",
}
# 會呼叫到另一個類別的題目，多一份那個類別的節錄。
DEPENDENCY = {"04-truncate", "10-fraction-format"}
# 會丟例外的題目，只會丟這一種。
THROWS = {"03-size-to-bytes", "08-header-split", "09-parse-path"}
# 上游測試本身用 assertEqualsWithDelta 比對的題目，公開答案和上游期望值只要求在同一個誤差內。
DELTA = {"02-date-to-excel": 1e-5}
# 曆法常數 1900 同時是隱藏案例必須用到的年份。原始碼節錄（original.php）裡固定的這幾段字串不算洩漏，
# 其他檔案、其他地方出現的 1900 仍然算。
_EXCEL_1900 = (b"CALENDAR_WINDOWS_1900", b"FormattedPHPToExcel1900", b"= 1900;", b"== 1900)", b"year 1900",
               b"February 1900", b"Jan 1900", b"31-Dec-1899", b"excel1900")
# 每個檔案各自列出允許的字串：節錄是上游原文；其餘三個檔案只提到上游的常數名或檔名。
UPSTREAM_TEXT = {"02-date-to-excel": {"original.php": _EXCEL_1900,
                                      "task.md": (b"CALENDAR_WINDOWS_1900",),
                                      "public_cases.json": (b"FormattedPHPToExcel1900",),
                                      "source.json": (b"FormattedPHPToExcel1900",)}}
# 原函式對只有空引號的項目會取空字串的第 0 個字元：PHP 發 warning 後照常往下跑，結果仍由原始碼決定。
WARNINGS = {("08-header-split", case_id): ["2: Uninitialized string offset 0"]
            for case_id in ("hid-01", "hid-02", "hid-03")}
# 清單的通用例值剛好和隱藏輸入相同的地方，題目不改（README「已知限制」）。新的重疊不要往這裡加，改題目或案例。
KNOWN_OVERLAPS = {
    ("01-compare-rules", "hid-05", "true"),
    ("02-date-to-excel", "hid-30", "0.1"),
    ("06-array-merge", "hid-15", "1.0"),
    ("06-array-merge", "hid-19", "0.0"),
    ("06-array-merge", "hid-20", "0.0"),
    ("06-array-merge", "hid-37", "1.0"),
    ("07-format-time", "hid-07", "0.30000000000000004"),
    ("07-format-time", "hid-11", "0.0"),
    ("10-fraction-format", "hid-13", "2.5"),
    ("10-fraction-format", "hid-33", "0/0"),
}
SHARED = ("go.mod", "types.go", "public_test.go", "internal/harness/codec.go")


def visible(task):
    base = ROOT / "tasks" / task
    return {str(p.relative_to(base)): p for p in base.rglob("*") if p.is_file() and p.name != ".DS_Store"}


def cases(path):
    return json.loads(path.read_text())["cases"]


def parts(value):
    """參數值本身，加上陣列參數裡每一層的鍵與值。"""
    yield value
    if value["t"] == "list":
        for item in value["v"]:
            yield from parts(item)
    elif value["t"] == "map":
        for pair in value["v"]:
            for item in pair:
                yield from parts(item)


def raw_bytes(value):
    """參數值本身的位元組；null 與布林值沒有可比對的內容。陣列取案例檔裡的整段寫法，裡面的值由 parts 展開。"""
    if value["t"] in ("list", "map"):
        return json.dumps(value, ensure_ascii=False).encode()
    if value["t"] in ("null", "bool"):
        return b""
    if "b64" in value:
        return base64.b64decode(value["b64"])
    assert value["t"] in ("int", "float", "str"), "巢狀的參數要另外展開"
    return value["v"].encode()


def public_values(task):
    return {raw_bytes(p) for c in cases(ROOT / "tasks" / task / "public_cases.json")
            for a in c["args"] for p in parts(a)}


def comparable(value, public):
    """一兩個字的值（例如 "."）本來就到處都是；公開案例裡已經看得到的字串也不算洩漏。"""
    raw = raw_bytes(value)
    return len(raw.decode("utf-8", "replace")) > 2 and not any(raw in p for p in public)


def leaks(task, texts):
    """texts 是 {檔名: 位元組}。回傳在裡面找到的隱藏資料 [(檔名, 字串)]。"""
    hidden = cases(ROOT / "hidden" / f"{task}.json")
    secrets = {c[k].encode() for c in hidden for k in ("behavior", "note")} | {b"references/", b"wrong_", b"hid-"}
    public = public_values(task)
    for name, allowed in UPSTREAM_TEXT.get(task, {}).items():
        for fixed in allowed:
            if name in texts:
                texts = {**texts, name: texts[name].replace(fixed, b"")}
    for value in (p for c in hidden for a in c["args"] for p in parts(a) if comparable(p, public)):
        secrets.add(raw_bytes(value))
        secrets.update(json.dumps(value, ensure_ascii=flag).encode() for flag in (True, False))
        if "b64" in value:
            secrets.add(value["b64"].encode())
        elif value["t"] == "str":  # 寫在 JSON 或程式碼字串裡時會多出跳脫
            secrets.update(json.dumps(value["v"], ensure_ascii=flag)[1:-1].encode() for flag in (True, False))
    return [(name, s) for name, text in texts.items() for s in sorted(secrets) if s in text]


def example_values(text):
    """清單裡的例值：反引號裡的整段、其中引號包住的字串，以及全文的數字。"""
    values = set()
    for span in re.findall(r"`([^`]+)`", text):
        values.add(span)
        values.update(re.findall(r'"((?:[^"\\]|\\.)*)"', span))
    values.update(re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\w.])", text))
    return values


def overlaps(task, hidden, examples):
    """回傳 {(題目, 案例, 值)}。逗號分隔的字串逐項比；浮點數另外按數值比；一兩個字的值到處都是，不比。"""
    numbers = {}
    for example in examples:
        try:
            numbers[repr(float(example))] = example  # 用 repr 比，-0.0 和 0.0 是不同的值
        except ValueError:
            pass
    found = set()
    for case in hidden:
        for value in (p for a in case["args"] for p in parts(a) if p["t"] in ("int", "float", "str")):
            raw = raw_bytes(value).decode("utf-8", "replace")
            hits = {v for v in (raw, *(item.strip() for item in raw.split(","))) if len(v) > 2 and v in examples}
            if value["t"] == "float" and len(raw) > 2 and repr(float(raw)) in numbers:
                hits.add(raw)
            found |= {(task, case["id"], hit) for hit in hits}
    return found


class Tasks(unittest.TestCase):
    def test_visible_files(self):
        for task in grade.TASKS:
            self.assertEqual(set(visible(task)), VISIBLE | ({"dependency.php"} if task in DEPENDENCY else set()), task)

    def test_shared_files_are_identical(self):
        for name in SHARED:
            self.assertEqual(len({(ROOT / "tasks" / t / name).read_bytes() for t in grade.TASKS}), 1, name)

    def test_starter_compiles_and_tests_run(self):
        env = {**os.environ, "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local"}
        for task in grade.TASKS:
            with self.subTest(task):
                def go(*args):
                    return subprocess.run(["go", *args], cwd=ROOT / "tasks" / task, env=env,
                                          capture_output=True, text=True)
                vet = go("vet", "./...")
                self.assertEqual(vet.returncode, 0, vet.stderr)
                test = go("test", "./...")
                self.assertIn("not implemented", test.stdout)

    def test_public_go_test_agrees_with_the_grader(self):
        env = {**os.environ, "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local"}
        for task, name, code in [("01-compare-rules", "correct", 0), ("01-compare-rules", "wrong_trim_space", 0),
                                 ("02-date-to-excel", "correct", 0), ("02-date-to-excel", "wrong_time_package", 0),
                                 ("03-size-to-bytes", "correct", 0), ("03-size-to-bytes", "wrong_round", 0),
                                 ("03-size-to-bytes", "wrong_hex_float", 0), ("10-fraction-format", "wrong_brute_force", 0),
                                 ("08-header-split", "correct", 0), ("08-header-split", "wrong_ignore_quotes", 1),
                                 ("10-fraction-format", "correct", 0), ("10-fraction-format", "wrong_carry", 0),
                                 ("05-query-parse", "correct", 0), ("05-query-parse", "wrong_net_url", 1),
                                 ("06-array-merge", "correct", 0), ("06-array-merge", "wrong_next_from_zero", 0),
                                 ("07-format-time", "correct", 0), ("07-format-time", "wrong_count_nonzero", 1),
                                 ("09-parse-path", "correct", 0), ("09-parse-path", "wrong_previous_byte_only", 1),
                                 ("04-truncate", "correct", 0), ("04-truncate", "wrong_no_dotall", 0)]:
            with self.subTest(f"{task}/{name}"), tempfile.TemporaryDirectory() as directory:
                copy = Path(directory) / "work"
                shutil.copytree(ROOT / "tasks" / task, copy)
                shutil.copy(ROOT / "references" / task / name / "solution.go", copy / "solution.go")
                done = subprocess.run(["go", "test", "."], cwd=copy, env=env, capture_output=True, text=True)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)

    def test_hidden_cases(self):
        for task in grade.TASKS:
            hidden = cases(ROOT / "hidden" / f"{task}.json")
            self.assertTrue(25 <= len(hidden) <= 40, task)
            self.assertTrue(all(c["behavior"] and c["note"] for c in hidden))
            keys = [json.dumps(c["args"], sort_keys=True) for c in hidden]
            self.assertEqual(len(set(keys)), len(keys), "duplicate hidden case")
            public = {json.dumps(c["args"], sort_keys=True) for c in cases(ROOT / "tasks" / task / "public_cases.json")}
            self.assertFalse(public & set(keys), "hidden case is also public")

    def test_visible_files_do_not_leak_hidden_data(self):
        for task in grade.TASKS:
            texts = {name: path.read_bytes() for name, path in visible(task).items()}
            self.assertEqual(leaks(task, texts), [], task)

    def test_hidden_inputs_are_not_checklist_examples(self):
        """附清單的條件不能在清單裡直接讀到隱藏案例的輸入。"""
        examples = set()
        for path in sorted((ROOT / "checklist").glob("php-go-differences*.md")):
            examples |= example_values(path.read_text(encoding="utf-8"))
        found = set()
        for task in grade.TASKS:
            found |= overlaps(task, cases(ROOT / "hidden" / f"{task}.json"), examples)
        self.assertEqual(found, KNOWN_OVERLAPS)

    def test_a_planted_checklist_example_is_found(self):
        examples = example_values('比較 `(int)" 42"` 與 `1.0E+15`。')
        for value, hit in (({"t": "str", "v": " 42"}, " 42"), ({"t": "str", "v": "9,1.0E+15"}, "1.0E+15"),
                           ({"t": "float", "v": "1000000000000000.0"}, "1000000000000000.0")):
            with self.subTest(value["v"]):
                self.assertEqual(overlaps("t", [{"id": "c", "args": [value]}], examples), {("t", "c", hit)})

    def test_upstream_text_is_only_excused_in_the_files_that_list_it(self):
        task = "02-date-to-excel"
        for fixed in UPSTREAM_TEXT[task]["original.php"]:
            if b"1900" not in fixed or fixed in UPSTREAM_TEXT[task]["task.md"]:
                continue
            with self.subTest(fixed):
                self.assertEqual(leaks(task, {"original.php": fixed}), [])
                self.assertIn(("task.md", b"1900"), leaks(task, {"task.md": fixed}))

    def test_a_planted_leak_is_found(self):
        """把每筆隱藏案例的每個可比對的值，用原樣、JSON 跳脫、帶型別標記三種寫法放進 task.md，都要抓到。"""
        for task in grade.TASKS:
            planted = checked = 0
            for case in cases(ROOT / "hidden" / f"{task}.json"):
                for text in [case["note"], case["behavior"], case["id"]]:
                    self.assertTrue(leaks(task, {"task.md": f"例如 {text} 這樣".encode()}), f"{task} {text}")
                values = [p for a in case["args"] for p in parts(a) if comparable(p, public_values(task))]
                planted += bool(values)
                for value in values:
                    forms = [raw_bytes(value), json.dumps(value).encode(),
                             json.dumps(value, ensure_ascii=False).encode()]
                    if "v" in value and value["t"] == "str":
                        forms.append(json.dumps(value["v"]).encode())
                    for form in forms:
                        checked += 1
                        found = leaks(task, {"task.md": "說明：".encode() + form + "。".encode()})
                        self.assertTrue(found, f"{task} {case['id']} {form!r}")
            # 太短或公開案例也有的值不比，但每一題至少七成的案例要有東西可比，否則這個檢查是空的。
            self.assertGreaterEqual(planted, 0.7 * len(cases(ROOT / "hidden" / f"{task}.json")), task)
            self.assertGreater(checked, 0)

    def test_a_planted_second_argument_is_found(self):
        """只查第一個參數的舊寫法抓不到這一筆。"""
        case = next(c for c in cases(ROOT / "hidden" / "10-fraction-format.json") if c["id"] == "hid-04")
        self.assertEqual(case["args"][1]["v"], "# ??/16")
        self.assertTrue(leaks("10-fraction-format", {"task.md": "格式可能是 `# ??/16`。".encode()}))

    def test_limits_in_task_text_match_the_grader(self):
        """task.md 寫的執行限制要和 grade.py、runner.go 實際用的數字一致。"""
        runner = (ROOT / "grader" / "runner.go").read_text()
        repeats = re.search(r"^\trepeats\s+= (\d+)$", runner, re.M)[1]
        heap = re.search(r"^\tmemoryLimit\s+= (\d+) << 20$", runner, re.M)[1]
        self.assertIn("for i := range repeats {", runner)
        self.assertIn("m.HeapAlloc > memoryLimit", runner)
        container = re.fullmatch(r"(\d+)m", grade.CONTAINER_MEMORY)[1]
        line = (f"- 評分時的執行限制：每一筆案例在獨立的行程裡執行，同一個輸入連續呼叫 {repeats} 次；"
                f"從啟動到 {repeats} 次全部結束合計 {grade.CASE_TIMEOUT:g} 秒，使用 {grade.CONTAINER_CPUS} 個 CPU 核心；"
                f"記憶體上限分兩層，Go 的堆積（{heap} MiB）與整個行程（{container} MiB）。"
                "超過時間或記憶體上限，那筆案例就不算通過。")
        for task in grade.TASKS:
            self.assertEqual((ROOT / "tasks" / task / "task.md").read_text().splitlines().count(line), 1, task)
        self.assertEqual(inspect.signature(grade.grade).parameters["timeout"].default, grade.CASE_TIMEOUT)


class References(unittest.TestCase):
    def test_correct_solutions_match_php_on_random_inputs(self):
        """固定種子的小規模隨機比對，抓參考實作在案例以外的輸入答錯；大規模的用 references/fuzz.py 跑。"""
        for task in fuzz.CASES:
            with self.subTest(task):
                *_, different = fuzz.compare(task, ROOT / "references" / task / "correct" / "solution.go", 3000, 1)
                self.assertEqual(different, [])


class OfficialAnswers(unittest.TestCase):
    def documents(self):
        for task in grade.TASKS:
            yield task, json.loads((ROOT / "tasks" / task / "public_expected.json").read_text())
            yield task, json.loads((ROOT / "answers" / f"{task}.json").read_text())

    def test_provenance(self):
        for task, document in self.documents():
            source = (ROOT / "tasks" / task / "original.php").read_bytes()
            self.assertIs(document["fake"], False)
            self.assertEqual(document["source_sha256"], hashlib.sha256(source).hexdigest())
            meta = json.loads((ROOT / "tasks" / task / "source.json").read_text())
            self.assertEqual(document["source_sha256"], meta["excerpt_sha256"])
            if task in DEPENDENCY:
                dependency = (ROOT / "tasks" / task / "dependency.php").read_bytes()
                self.assertEqual(document["dependency_sha256"], hashlib.sha256(dependency).hexdigest())
                self.assertEqual(document["dependency_sha256"], meta["dependency"]["excerpt_sha256"])
            self.assertEqual(document["generated_by"]["php_version"], "8.4.29")
            self.assertIn("@sha256:", document["generated_by"]["image"])

    def test_no_php_diagnostics_or_unexpected_errors(self):
        for task, document in self.documents():
            for case_id, outcome in document["results"].items():
                self.assertEqual(outcome.get("diagnostics"), WARNINGS.get((task, case_id)), f"{task} {case_id}")
                if "throw" in outcome:
                    self.assertIn(task, THROWS)
                    self.assertEqual(outcome["throw"]["class"], "InvalidArgumentException")

    def test_public_answers_match_upstream_assertions(self):
        assertions = json.loads((ROOT / "oracle" / "upstream_assertions.json").read_text())
        for task in grade.TASKS:
            actual = json.loads((ROOT / "tasks" / task / "public_expected.json").read_text())["results"]
            self.assertEqual(list(actual), list(assertions[task]))
            for case_id, outcome in actual.items():
                if task in DELTA:
                    self.assertEqual(outcome["return"]["t"], "float", f"{task} {case_id}")
                    self.assertAlmostEqual(float(outcome["return"]["v"]), float(assertions[task][case_id]["return"]["v"]),
                                           delta=DELTA[task], msg=f"{task} {case_id}")
                    continue
                self.assertEqual(grade.normalize_outcome(outcome),
                                 grade.normalize_outcome(assertions[task][case_id]), f"{task} {case_id}")


if __name__ == "__main__":
    unittest.main()
