"""檢查題目檔案本身：起始檔能編譯、標準答案和上游測試相符、受測者看不到隱藏資料。"""
import hashlib
import json
import os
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
DEPENDENCY = {"10-fraction-format"}
# 會丟例外的題目，只會丟這一種。
THROWS = {"03-size-to-bytes", "08-header-split", "09-parse-path"}
# 原函式對只有空引號的項目會取空字串的第 0 個字元：PHP 發 warning 後照常往下跑，結果仍由原始碼決定。
WARNINGS = {("08-header-split", case_id): ["2: Uninitialized string offset 0"]
            for case_id in ("hid-01", "hid-02", "hid-03")}
SHARED = ("go.mod", "types.go", "public_test.go", "internal/harness/codec.go")


def visible(task):
    base = ROOT / "tasks" / task
    return {str(p.relative_to(base)): p for p in base.rglob("*") if p.is_file() and p.name != ".DS_Store"}


def cases(path):
    return json.loads(path.read_text())["cases"]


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
        for task, name, code in [("03-size-to-bytes", "correct", 0), ("03-size-to-bytes", "wrong_round", 0),
                                 ("03-size-to-bytes", "wrong_hex_float", 0), ("10-fraction-format", "wrong_brute_force", 0),
                                 ("08-header-split", "correct", 0), ("08-header-split", "wrong_ignore_quotes", 1),
                                 ("10-fraction-format", "correct", 0), ("10-fraction-format", "wrong_carry", 0),
                                 ("05-query-parse", "correct", 0), ("05-query-parse", "wrong_net_url", 1),
                                 ("07-format-time", "correct", 0), ("07-format-time", "wrong_count_nonzero", 1),
                                 ("09-parse-path", "correct", 0), ("09-parse-path", "wrong_previous_byte_only", 1)]:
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
            hidden = cases(ROOT / "hidden" / f"{task}.json")
            secrets = {c["behavior"] for c in hidden} | {c["note"] for c in hidden} | {"references/", "wrong_", "hid-"}
            # 只有一兩個字的輸入（例如 "."）本來就會出現在別處，不拿來比。
            secrets |= {json.dumps(c["args"][0], ensure_ascii=False) for c in hidden
                        if len(str(c["args"][0].get("v", "xxx"))) > 2 or c["args"][0]["t"] != "str"}
            # 公開案例剛好也有的輸入字串（例如空路徑）不算洩漏。
            secrets -= {json.dumps(c["args"][0], ensure_ascii=False)
                        for c in cases(ROOT / "tasks" / task / "public_cases.json")}
            for name, path in visible(task).items():
                text = path.read_text()
                self.assertEqual([s for s in secrets if s in text], [], f"{task}/{name}")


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
                self.assertEqual(grade.normalize_outcome(outcome),
                                 grade.normalize_outcome(assertions[task][case_id]), f"{task} {case_id}")


if __name__ == "__main__":
    unittest.main()
