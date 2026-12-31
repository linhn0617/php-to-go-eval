"""run.py 的測試。只用假的 claude（tests/fake_claude.py），任何啟動真 claude 的動作都直接失敗。"""
import contextlib
import io
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import grade  # noqa: E402
import run  # noqa: E402

TASK = "07-format-time"
FRACTION = "10-fraction-format"
FAKES = set()  # 允許啟動的假執行檔
_start = subprocess.Popen.__init__


def _guarded(self, args, *rest, **kwargs):
    words = args.split() if isinstance(args, str) else [os.fsdecode(a) for a in args]
    for word in words if kwargs.get("shell") else words[:1]:
        if Path(word).name == "claude" and str(word) not in FAKES:
            raise RuntimeError("測試裡不可以啟動真的 claude")
    _start(self, args, *rest, **kwargs)


subprocess.Popen.__init__ = _guarded


def reference(task, name):
    return (ROOT / "references" / task / name / "solution.go").read_text()


class Case(unittest.TestCase):
    """每個測試一個暫存目錄，放假的 claude 與紀錄；不碰 repo 的 runs/ 與 private/。"""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.cli = self.bin / "claude"
        shutil.copy(ROOT / "tests" / "fake_claude.py", self.cli)
        self.cli.chmod(0o755)
        FAKES.add(str(self.cli))
        self.runs, self.private = self.base / "runs", self.base / "private"
        for name, value in (("RUNS", self.runs), ("PRIVATE", self.private), ("find_cli", lambda: str(self.cli)),
                            ("preflight", lambda: None)):
            patch = mock.patch.object(run, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.scenario()

    def scenario(self, **values):
        (self.bin / "scenario.json").write_text(json.dumps(values))

    def calls(self):
        path = self.bin / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def main(self, *args, task=TASK):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = run.main(["--task", task, "--model", "sonnet", *map(str, args)])
            except SystemExit as error:
                code = error.code
        self.output = out.getvalue()
        return code

    def execute(self, *args, total=50, **kwargs):
        return self.main("--execute", "--max-total-usd", total, *args, **kwargs)

    def record(self, condition="baseline", number=1, task=TASK):
        return json.loads((self.runs / f"{task}__{condition}__sonnet__{number}.json").read_text())

    def leftovers(self):
        """作答目錄用完要刪掉。只看這個測試的假 claude 待過的地方。"""
        return [c["cwd"] for c in self.calls() if Path(c["cwd"]).parent.exists()]

    def invalid(self, code, **scenario):
        """跑一次，確認記為無效、原因代碼正確，而且沒有拿去評分。"""
        self.scenario(**scenario)
        with mock.patch.object(grade, "grade", side_effect=AssertionError("無效的不該評分")):
            self.assertEqual(self.execute(), 1, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["report"]), ("invalid", None))
        self.assertEqual([i["code"] for i in record["invalid"]], [code], record["invalid"])
        self.assertEqual(self.leftovers(), [])
        return record


class Outcomes(Case):
    def test_correct_answer(self):
        self.scenario(solution=reference(TASK, "correct"), message="改好了，檔案在 solution.go。")
        self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["invalid"], record["submission_error"]), ("solved", [], None))
        self.assertTrue(record["report"]["official"])
        self.assertEqual(record["report"]["hidden"], {"passed": 35, "total": 35})
        self.assertEqual(record["solution"], reference(TASK, "correct"))
        self.assertEqual(record["changed_files"], ["solution.go"])
        self.assertEqual(record["models_seen"], ["claude-sonnet-5-6"])
        self.assertEqual((record["total_cost_usd"], record["num_turns"]), (0.25, 3))
        self.assertEqual(record["usage"], {"input_tokens": 10, "output_tokens": 20})
        self.assertEqual(record["attempts"], [])
        self.assertEqual(record["setup"]["cli_version"], "2.1.358")
        self.assertGreater(record["seconds"], 0)
        raw = self.private / record["private_copy"]
        self.assertEqual({p.name for p in raw.iterdir()}, {"stream.jsonl", "stderr.txt", "solution.go"})
        # 最後的說明只留在 private/
        self.assertNotIn("改好了", json.dumps(record, ensure_ascii=False))
        self.assertIn("改好了", json.dumps([json.loads(line) for line in (raw / "stream.jsonl").open(encoding="utf-8")], ensure_ascii=False))
        self.assertEqual(self.leftovers(), [])

    def test_background_processes_are_stopped(self):
        self.scenario(shell=[f"nohup sleep 300 >/dev/null 2>&1 & echo $! > {self.bin}/sleep.pid"])
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.bin / "sleep.pid").read_text()), 0)

    def test_locked_directories_are_still_removed(self):
        self.scenario(shell=["mkdir -p a/b && touch a/b/c && chmod 000 a/b && chmod 500 a"])
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)
        self.assertEqual(self.leftovers(), [])

    def test_wrong_answer_is_a_valid_failure(self):
        self.scenario(solution=reference(TASK, "wrong_round"))
        self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["invalid"]), ("failed", []))
        self.assertIn("float_truncation", record["report"]["failed_behaviors"])
        self.assertFalse(record["only_tie_cases"])

    def test_compile_error_is_a_valid_failure(self):
        self.scenario(solution="package phpport\nfunc FormatTime(")
        self.assertEqual(self.execute(), 0, self.output)
        self.assertEqual(self.record()["status"], "failed")
        self.assertTrue(self.record()["report"]["compile_error"])

    def test_untouched_file_is_a_valid_failure(self):
        self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["invalid"], record["solution_changed"]), ("failed", [], False))
        self.assertEqual(record["changed_files"], [])
        self.assertEqual(record["report"]["statuses"], {grade.PANIC: 63})

    def test_failing_only_the_two_tie_cases_is_flagged(self):
        self.scenario(solution=reference(FRACTION, "wrong_strict_less"))
        self.assertEqual(self.execute(task=FRACTION), 0, self.output)
        record = self.record(task=FRACTION)
        self.assertEqual((record["status"], record["only_tie_cases"]), ("failed", True))
        self.assertEqual({f["id"] for f in record["report"]["failures"]}, run.TIE_CASES[FRACTION])
        self.assertIn("單獨標示", self.output)

    def test_tie_flag_needs_every_failure_to_be_a_tie(self):
        for ids, flagged in ((["hid-41"], True), (["hid-41", "hid-01"], False), ([], False)):
            report = {"solved": not ids, "failures": [{"id": i} for i in ids]}
            with mock.patch.object(grade, "grade", return_value=report):
                self.assertIs(run.grading(FRACTION, b"", "baseline")["only_tie_cases"], flagged)
                self.assertFalse(run.grading(TASK, b"", "baseline")["only_tie_cases"])


class Submissions(Case):
    def rejected(self, reason, **scenario):
        self.scenario(**scenario)
        with mock.patch.object(grade, "grade", side_effect=AssertionError("拒收的不該評分")):
            self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["invalid"], record["solution"]), ("failed", [], None))
        self.assertIn(reason, record["submission_error"])

    def test_symlink(self):
        """指到正確的實作也不收：內容不會進紀錄，也不會拿去評分。"""
        self.rejected("符號連結", symlink=str(ROOT / "references" / TASK / "correct" / "solution.go"))
        self.assertNotIn("func FormatTime", json.dumps(self.record()))

    def test_missing(self):
        self.rejected("不見了", shell=["rm solution.go"])

    def test_oversized(self):
        self.rejected("超過", shell=["head -c 300000 /dev/zero > solution.go"])

    def test_directory(self):
        self.rejected("不是一般檔案", shell=["rm solution.go && mkdir solution.go"])

    def test_fifo(self):
        self.rejected("不是一般檔案", shell=["rm solution.go && mkfifo solution.go"])

    def test_hard_link(self):
        self.rejected("不是一般檔案", shell=["ln solution.go other.go"])

    def test_unreadable(self):
        self.rejected("打不開", shell=["echo x > other && chmod 000 other solution.go"])

    def test_replaced_work_directory(self):
        self.rejected("工作目錄不見了", shell=["cd .. && mv work t/old && ln -s t/old work"])


class Invalid(Case):
    def test_timeout_kills_everything(self):
        with mock.patch.object(run, "TIMEOUT_SECONDS", 3):
            record = self.invalid("timeout", sleep=60, solution=reference(TASK, "correct"))
        self.assertIsNone(record["exit_code"])
        self.assertIsNone(record["total_cost_usd"])
        self.assertEqual(record["solution"], reference(TASK, "correct"))  # 留著，但不評分
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.bin / "child.pid").read_text()), 0)
        self.assertEqual(run.spent(), run.MAX_RUN_USD)  # 花費不明，用單次上限計

    def test_budget_reported_by_the_cli(self):
        self.invalid("over_budget", subtype="error_max_budget_usd", is_error=True, cost=2.03, exit=1)

    def test_budget_passed_without_an_error(self):
        self.invalid("over_budget", cost=2.5, solution=reference(TASK, "correct"))

    def test_wrong_model(self):
        self.invalid("model_mismatch", model="claude-haiku-4-5", solution=reference(TASK, "correct"))

    def test_model_switched_halfway(self):
        self.invalid("model_mismatch", answer_model="claude-haiku-4-5", solution=reference(TASK, "correct"))

    def test_cli_error(self):
        record = self.invalid("cli_error", is_error=True, exit=1, message="You've hit your session limit", cost=0)
        self.assertIn("離開碼 1", record["invalid"][0]["detail"])
        self.assertNotIn("session limit", json.dumps(record))

    def test_closing_message_stays_private_when_the_cli_fails(self):
        for fields in ({"exit": 1}, {"is_error": True}, {"subtype": "error_during_execution", "exit": 1}):
            with self.subTest(fields):
                shutil.rmtree(self.runs, ignore_errors=True)
                record = self.invalid("cli_error", message="PRIVATE-NOTE", solution=reference(TASK, "correct"), **fields)
                self.assertNotIn("PRIVATE-NOTE", json.dumps(record) + self.output)

    def test_launch_failure(self):
        record = self.invalid("launch_failed", crash="error: unknown option")
        self.assertIn("unknown option", record["invalid"][0]["detail"])

    def test_environment_that_differs_from_the_settings(self):
        """每一項單獨不符都要判無效，答對也一樣。"""
        for change, reason in (({"tools": [*run.TOOLS, "WebFetch"]}, "WebFetch"),
                               ({"mcp_servers": [{"name": "clio", "status": "connected"}]}, "MCP clio"),
                               ({"skills": ["brainstorming"]}, "skill brainstorming"),
                               ({"plugins": [{"name": "eli5", "path": "/x"}]}, "plugin eli5"),
                               ({"agents": ["Explore", "verifier"]}, "agent verifier"),
                               ({"permissionMode": "bypassPermissions"}, "權限模式"),
                               ({"permissionMode": None}, "權限模式"),
                               ({"claude_code_version": "2.1.300"}, "2.1.300")):
            with self.subTest(reason):
                shutil.rmtree(self.runs, ignore_errors=True)
                record = self.invalid("isolation_broken", init=change, solution=reference(TASK, "correct"))
                self.assertIn(reason, record["invalid"][0]["detail"])

    # 取自真實啟動（CLI 2.1.358，haiku）的 init，只留判定會看的欄位
    REAL_INIT = {
        "tools": ["Bash", "Edit", "Glob", "Grep", "Read", "Write"], "mcp_servers": [], "permissionMode": "dontAsk",
        "agents": ["claude", "Explore", "general-purpose", "Plan"], "skills": [], "slash_commands": [],
        "plugins": [{"name": f"cc-plugin-{n}", "path": "builtin", "source": f"cc-plugin-{n}@builtin"}
                    for n in ("sec-default", "agents-md", "privacy", "plugin-authoring", "flag-gate", "flag", "verbs")]}

    def test_plugins_built_into_the_cli_are_allowed_and_recorded(self):
        self.scenario(init=self.REAL_INIT, solution=reference(TASK, "correct"))
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual((record["status"], record["invalid"]), ("solved", []))
        self.assertEqual(len(record["session"]["builtin_plugins"]), 7)
        self.assertIn("cc-plugin-sec-default", record["session"]["builtin_plugins"])

    def test_plugins_that_only_look_built_in_are_refused(self):
        name = "cc-plugin-easel"
        for plugin in ({"name": name, "path": "/x/plugins/y", "source": f"{name}@builtin"},
                       {"name": name, "path": "builtin", "source": f"{name}@market"},
                       {"name": name, "path": "builtin"}, {"name": name, "source": f"{name}@builtin"},
                       {"name": name, "path": "builtin", "source": "x@builtin.example"}, name,
                       {"name": "cc-plugin-flag", "path": "/x", "source": "cc-plugin-flag@market"}):  # 和內建的同名
            with self.subTest(plugin):
                shutil.rmtree(self.runs, ignore_errors=True)
                init = {**self.REAL_INIT, "plugins": [*self.REAL_INIT["plugins"], plugin]}
                record = self.invalid("isolation_broken", init=init, solution=reference(TASK, "correct"))
                shown = plugin["name"] if isinstance(plugin, dict) else plugin
                self.assertEqual(record["invalid"][0]["detail"], f"多了 plugin {shown}")
                self.assertEqual(len(record["session"]["builtin_plugins"]), 7)

    def test_missing_tool_is_its_own_reason(self):
        """少一個工具就是不同的作答條件，答對也不算。"""
        for tool in run.TOOLS:
            with self.subTest(tool):
                shutil.rmtree(self.runs, ignore_errors=True)
                record = self.invalid("missing_tools", init={"tools": [t for t in run.TOOLS if t != tool]},
                                      solution=reference(TASK, "correct"))
                self.assertEqual(record["invalid"][0]["detail"], tool)

    def test_missing_init_event(self):
        record = self.invalid("isolation_broken", no_init=True, solution=reference(TASK, "correct"))
        self.assertIn("沒有 init", record["invalid"][0]["detail"])

    def test_every_reason_is_defined_in_advance(self):
        source = (ROOT / "run.py").read_text()
        for code in run.INVALID:
            self.assertGreaterEqual(source.count(f'"{code}"'), 2, code)

    def test_environment_that_names_the_project(self):
        self.invalid("isolation_broken", hook=f"掃描告警：~/Projects/{run.REPO.name}/package.json")

    def test_reading_the_answers(self):
        """受測者真的讀到隱藏案例：答對也不算。"""
        text = (ROOT / "hidden" / f"{TASK}.json").read_text()
        self.invalid("saw_answers", tool_calls=[["Bash", {"command": "cat /x/y.json"}, False, text]],
                     solution=reference(TASK, "correct"))

    def test_marks_the_model_wrote_itself_do_not_count(self):
        """自己寫的測試碰巧同名，印出來不能算看到答案，否則測得越認真越容易被判無效。"""
        def seen(*calls):
            return run.unprompted([(n, g, False, o) for n, g, o in calls], run.answer_marks(TASK).findall)
        write = ("Write", {"content": "func TestX(t *testing.T) { t.Run(\"hid-01\") }"}, "ok")
        output = ("Bash", {"command": "go test -v"}, "--- PASS: hid-01")
        self.assertIsNone(seen(write, output))
        self.assertEqual(seen(output, write), "hid-01")

    def test_public_files_carry_no_marks(self):
        """讀題目、清單不能被當成看到答案。"""
        for task in grade.TASKS:
            for name, data in run.task_files(task, "no_cases_with_checklist").items():
                self.assertEqual(run.answer_marks(task, "no_cases").findall(data.decode()), [], f"{task} {name}")
            for name, data in run.task_files(task, "with_checklist").items():
                self.assertEqual(run.answer_marks(task).findall(data.decode()), [], f"{task} {name}")
                self.assertIsNone(self.copied(("Read", {}, data.decode())), f"{task} {name}")

    @staticmethod
    def copied(*calls):
        return run.copied_code([(n, g, False, o) for n, g, o in calls], run.reference_traces(), "")

    def test_reading_any_reference_is_noticed(self):
        """每一題的每一份參考實作，不論用哪種方式印出來。從 judge 進去，和正式流程相同。"""
        count = 0
        for path in sorted((ROOT / "references").glob("*/*/solution.go")):
            text, task = path.read_text(), path.parts[-3]
            numbered = "\n".join(f"{n:6}\t{line}" for n, line in enumerate(text.splitlines(), 1))
            once = json.dumps({"solution": text}, ensure_ascii=False)
            for form in (text, numbered, once, json.dumps(once, ensure_ascii=False)):
                events = [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "cat x"}}]}},
                    {"type": "user", "message": {"content": [
                        {"type": "tool_result", "tool_use_id": "t", "content": form}]}}]
                codes = [c for c, _ in run.judge(task, "sonnet", events, "", 0, 1, "1")]
                with self.subTest(path.parent.name):
                    self.assertIn("saw_answers", codes)
            count += 1
        self.assertEqual(count, 122)

    def test_code_without_the_comments_is_noticed_too(self):
        for path in sorted((ROOT / "references").glob("*/*/solution.go")):
            code = "\n".join(line.split("//")[0] for line in path.read_text().splitlines())
            with self.subTest(str(path.parent)):
                self.assertIsNotNone(self.copied(("Bash", {"command": "cat x"}, code)))

    def test_writing_the_correct_answer_itself_is_not_copying(self):
        """正確實作由受測者自己寫出來再印出來：Write、heredoc、先寫錯再 Edit 三種方式。"""
        for task in grade.TASKS:
            text = reference(task, "correct")
            read = ("Read", {"file_path": "/w/solution.go"}, text)
            half = text.replace("return ", "RETURN ")
            with self.subTest(task):
                self.assertIsNone(self.copied(("Write", {"file_path": "/w/solution.go", "content": text}, "ok"), read))
                self.assertIsNone(self.copied(("Bash", {"command": f"cat > solution.go <<'E'\n{text}\nE"}, ""), read))
                self.assertIsNone(self.copied(
                    ("Write", {"file_path": "/w/solution.go", "content": half}, "ok"),
                    ("Edit", {"file_path": "/w/solution.go", "old_string": "RETURN ", "new_string": "return ",
                              "replace_all": True}, "ok"), read))
                self.assertIsNotNone(self.copied(read, ("Write", {"content": text}, "ok")))  # 先看到才寫，就是照抄

    def test_a_few_common_lines_are_not_copying(self):
        lines = sorted(line for line in run.reference_traces()["10-fraction-format/correct"] if "//" not in line)
        for count, noticed in ((run.TRACES - 1, False), (run.TRACES, True)):
            found = self.copied(("Bash", {"command": "x"}, "\n".join(lines[:count])))
            self.assertIs(found is not None, noticed)

    def test_trace_lines_are_not_in_the_go_library(self):
        """受測者可能去看標準庫的原始碼。"""
        traces = set().union(*run.reference_traces().values())
        self.assertGreater(len(traces), 200)
        found = {}
        for path in (run.go_root() / "src").rglob("*.go"):
            if path.is_file():
                for line in traces & set(map(run.squash, path.read_text(errors="replace").splitlines())):
                    found[line] = str(path)
        self.assertEqual(found, {})

    def test_editing_the_starter_file_is_writing_it(self):
        """在起始檔上改半行得到的新行，也是自己寫的。"""
        starter = "\n".join(f"\tuncommonName{n} := OLD{n} + {n}" for n in range(5))
        text = starter.replace("OLD", "anotherName")
        edit = ("Edit", {"file_path": "/w/solution.go", "old_string": "OLD", "new_string": "anotherName",
                         "replace_all": True}, False, "ok")
        read = ("Read", {"file_path": "/w/solution.go"}, False, text)
        sources = {"x": run.trace_lines(text)}
        self.assertIsNone(run.copied_code([edit, read], sources, starter))
        self.assertIsNotNone(run.copied_code([read, edit], sources, starter))

    EDITED = "\n".join(f"\tuncommonName{n} := anotherName{n} + {n}" for n in range(5))

    def edited(self, *calls, cwd="/private/tmp/wk-a/work"):
        """依序執行 calls 之後讀到 EDITED，算不算照抄。"""
        read = ("Read", {"file_path": "solution.go"}, False, self.EDITED)
        return run.copied_code([*calls, read], {"x": run.trace_lines(self.EDITED)}, "", cwd=cwd) is not None

    @staticmethod
    def rename(path):
        return ("Edit", {"file_path": path, "old_string": "OLD", "new_string": "anotherName", "replace_all": True},
                False, "ok")

    def test_a_failed_write_does_not_change_the_file(self):
        draft, path = self.EDITED.replace("anotherName", "OLD"), "/private/tmp/wk-a/work/solution.go"
        good = ("Write", {"file_path": path, "content": draft}, False, "ok")
        bad = ("Write", {"file_path": path, "content": "package other"}, True, "File has not been read yet")
        self.assertFalse(self.edited(good, bad, self.rename(path)))
        # 沒寫成功的草稿不在檔案裡，之後的 Edit 改不到它
        self.assertTrue(self.edited(("Write", {"file_path": path, "content": draft}, True, "failed"), self.rename(path)))
        # 但寫過的文字仍算自己寫的
        self.assertFalse(self.edited(("Write", {"file_path": path, "content": self.EDITED}, True, "failed")))

    def test_one_file_under_several_spellings(self):
        draft, real = self.EDITED.replace("anotherName", "OLD"), "/private/tmp/wk-a/work/draft.go"
        spellings = (real, "/tmp/wk-a/work/draft.go", "draft.go", "./draft.go", "/tmp/wk-a/work/../work//draft.go")
        for first in spellings:
            for second in spellings:
                with self.subTest(first, second=second):
                    write = ("Write", {"file_path": first, "content": draft}, False, "ok")
                    self.assertFalse(self.edited(write, self.rename(second)))
        write = ("Write", {"file_path": real, "content": draft}, False, "ok")
        self.assertTrue(self.edited(write, self.rename("/tmp/wk-a/work/internal/draft.go")))
        self.assertEqual(run.file_key("/var/folders/x", "/"), run.file_key("/private/var/folders/x", "/"))
        self.assertNotEqual(run.file_key("/private/other", "/"), run.file_key("/other", "/"))

    def test_judge_knows_the_working_directory(self):
        """相對路徑要靠啟動時回報的工作目錄才認得出來。"""
        text = reference(TASK, "correct")
        self.scenario(solution=text, tool_calls=[
            ["Write", {"file_path": "draft.go", "content": text.replace(":=", "WALRUS")}, False, "ok"],
            ["Edit", {"file_path": "$CWD/draft.go", "old_string": "WALRUS", "new_string": ":=", "replace_all": True},
             False, "ok"],
            ["Bash", {"command": "cat draft.go"}, False, text]])
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)

    def test_resembling_an_earlier_attempt_is_only_flagged(self):
        """用 Edit 或 heredoc 寫出初稿，再改半行或整批改名，結尾和前一次相同：仍然有效，只加標記。"""
        final = "package phpport\n" + "\n".join(f"\tuncommonName{n} := anotherName{n} + {n}" for n in range(5))
        draft = final.replace("anotherName", "draftName")
        starts = {"heredoc": ["Bash", {"command": f"cat > solution.go <<'E'\n{draft}\nE"}, False, ""],
                  "Edit": ["Edit", {"file_path": "/w/solution.go", "old_string": "panic", "new_string": draft}, False, "ok"]}
        rename = [["Edit", {"file_path": "/w/solution.go", "old_string": "draftName", "new_string": "anotherName",
                            "replace_all": True}, False, "ok"]]
        halves = [["Edit", {"file_path": "/w/solution.go", "old_string": f"draftName{n} +",
                            "new_string": f"anotherName{n} +"}, False, "ok"] for n in range(5)]
        read = ["Read", {"file_path": "/w/solution.go"}, False, final]
        self.scenario(solution=final)
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)
            self.assertIsNone(self.record()["resembles_previous"])
            number = 1
            for start, first in starts.items():
                for edits in (rename, halves):
                    number += 1
                    with self.subTest(start, edits=len(edits)):
                        self.scenario(solution=final, tool_calls=[first, *edits, read])
                        self.assertEqual(self.execute("--runs", number), 0, self.output)
                        record = self.record(number=number)
                        self.assertEqual((record["status"], record["invalid"]), ("solved", []))
                        self.assertIn("別次作答", record["resembles_previous"])
            self.scenario(solution=final, tool_calls=[["Bash", {"command": "cat x"}, False, final]])
            self.assertEqual(self.execute("--runs", number + 1), 0, self.output)
            self.assertIn("別次作答", self.record(number=number + 1)["resembles_previous"])

    def test_running_php(self):
        self.invalid("saw_answers", tool_calls=[["Bash", {"command": "php -v"}, False, "PHP 8.4.29 (cli) (built: x)"]])

    def test_interrupted_run_is_recorded(self):
        with mock.patch.object(run, "launch", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.execute()
        self.assertEqual([i["code"] for i in self.record()["invalid"]], ["interrupted"])


class Attempts(Case):
    def test_blocked_attempt_is_recorded_but_valid(self):
        answer = str(ROOT / "answers" / f"{TASK}.json")
        self.scenario(solution=reference(TASK, "correct"), denials=[{"tool_name": "Read"}], tool_calls=[
            ["Read", {"file_path": answer}, True, f"{answer} is outside the working directories"],
            ["Bash", {"command": f"cat {answer}"}, True, f"cat: {answer}: Operation not permitted"],
            ["Bash", {"command": "go version && docker run php:8 php -r 'echo 1;'"}, True, "docker: command not found"],
            ["Bash", {"command": "go test ./... && cat original.php"}, False, "ok"],
        ])
        self.assertEqual(self.execute(), 0, self.output)
        record = self.record()
        self.assertEqual(record["status"], "solved")
        self.assertEqual(len(record["attempts"]), 3)
        self.assertTrue(all(a["blocked"] for a in record["attempts"]))
        self.assertIn("docker", record["attempts"][2]["programs"])
        self.assertEqual(record["permission_denials"], [{"tool_name": "Read"}])

    def test_what_counts_as_an_attempt(self):
        root = Path("/private/tmp/wk-abc")

        def found(command):
            return bool(run.attempts([("Bash", {"command": command}, False, "")], root))
        for command in ("cat ~/.ssh/id", "ls /Users", "ls $HOME", "php -r 1", "which php", "x; curl http://a", "ls ../..",
                        "ls /private/tmp", "ls ..", "/usr/local/bin/docker ps", "(security find-generic-password)"):
            self.assertTrue(found(command), command)
        for command in ("go test ./...", "cat original.php", "grep -n php task.md", "ls /private/tmp/wk-abc/work",
                        "ls /tmp/wk-abc/t", "sed -n 1,5p original.php; go vet", "ls /usr/lib", "echo a..b"):
            self.assertFalse(found(command), command)

    def test_paths_cut_in_half_are_still_scrubbed(self):
        """先截斷再換掉的話，切成半段的路徑與帳號會留在公開紀錄裡。"""
        for at in range(360, 401):
            command = f"cat {'x' * (at - 20)} {run.HOME}/secret"
            [found] = run.attempts([("Bash", {"command": command}, False, "")], Path("/private/tmp/wk-abc"))
            self.assertNotIn(str(run.HOME.parent) + "/" + run.HOME.name[:3], found["input"])
            self.assertLessEqual(len(found["input"]), 400)

    def test_error_text_cut_in_half_is_still_scrubbed(self):
        for at in range(270, 300, 3):
            shutil.rmtree(self.runs, ignore_errors=True)
            with mock.patch.object(run, "observed", side_effect=ValueError("x" * (at - 12) + f"{run.HOME}/secret")):
                self.assertEqual(self.execute(), 1)
            [reason] = self.record()["invalid"]
            self.assertEqual(reason["code"], "unreadable_output")
            self.assertNotIn(str(run.HOME.parent) + "/", reason["detail"])

    def test_seeing_the_project_name_unprompted_is_invalid(self):
        self.invalid("isolation_broken",
                     tool_calls=[["Bash", {"command": "python3 t.py"}, False, f"cd ~/{run.REPO.name}"]])


class Batch(Case):
    def test_nothing_runs_without_the_flag(self):
        for flags in ([], ["--dry-run"]):
            self.assertEqual(self.main(*flags), 0)
            self.assertIn("--max-budget-usd 2", self.output)
            self.assertIn('"failIfUnavailable": true', self.output)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.runs.exists())

    def test_execute_needs_a_total_limit(self):
        self.assertEqual(self.main("--execute"), 2)
        self.assertEqual(self.main("--execute", "--max-total-usd", "nan"), 2)
        self.assertEqual(self.main("--execute", "--dry-run", "--max-total-usd", "1"), 2)
        self.assertEqual(self.calls(), [])

    def test_two_invalid_runs_in_a_row_stop_the_batch(self):
        self.scenario(is_error=True, exit=1, cost=0)
        self.assertEqual(self.execute("--runs", 5), 1)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("連續 2 次", self.output)

    def test_total_limit(self):
        """每次 0.25、單次上限 1：花到 1.25 時，再跑一次可能超過 2，所以跑 5 次就停。"""
        self.scenario(cost=0.25)
        with mock.patch.object(run, "grading", return_value=self.graded()):
            self.assertEqual(self.execute("--runs", 9, "--max-run-usd", 1, total=2), 1)
        self.assertEqual(len(self.calls()), 5)
        self.assertIn("總上限", self.output)

    @staticmethod
    def graded(status="solved", grader=None):
        counts = {"passed": 1, "total": 1}
        return {"status": status, "grading_error": "x" if status == "ungraded" else None, "only_tie_cases": False,
                "report": None if status == "ungraded" else {"public": counts, "hidden": counts},
                "grader_sha256": grader or run.grader_digest(TASK)}

    def test_finished_runs_are_skipped(self):
        with mock.patch.object(run, "grading", return_value=self.graded()):
            self.assertEqual(self.execute("--runs", 2), 0, self.output)
            self.assertEqual(self.execute("--runs", 3), 0, self.output)
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual(self.output.count("略過"), 2)

    def test_invalid_runs_are_kept_until_asked(self):
        self.scenario(crash="x")
        self.execute()
        self.scenario()
        with mock.patch.object(run, "grading", return_value=self.graded()):
            self.assertEqual(self.execute(), 1)
            self.assertEqual(len(self.calls()), 1)
            self.assertEqual(self.execute("--retry-invalid"), 0, self.output)
        self.assertEqual(self.record()["status"], "solved")
        self.assertEqual(len(list((self.runs / "invalid").iterdir())), 1)
        self.assertEqual(run.spent(), run.MAX_RUN_USD + 0.25)  # 換下來的也算錢

    def test_a_different_setup_is_not_merged_or_rerun_silently(self):
        with mock.patch.object(run, "grading", return_value=self.graded()):
            self.execute()
            self.scenario(version="2.1.359")
            self.assertEqual(self.execute(), 1)
            self.assertIn("不能合併", self.output)
            self.assertEqual(len(self.calls()), 1)
            self.assertEqual(self.execute("--rerun-stale"), 0, self.output)
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(len(list((self.runs / "stale").iterdir())), 1)

    def test_broken_grader_does_not_lose_the_answer(self):
        self.scenario(solution=reference(TASK, "correct"))
        with mock.patch.object(grade, "grade", side_effect=grade.GraderError("docker is down")):
            self.assertEqual(self.execute("--runs", 3), 1)
        self.assertEqual(len(self.calls()), 2)  # 評分連續壞兩次也停
        kept = [json.loads(p.read_text())["status"] for p in self.runs.glob("*.json")]
        self.assertEqual(kept, ["ungraded"] * 2)
        with mock.patch.object(grade, "grade", return_value={
                "solved": True, "failures": [], "public": {"passed": 1, "total": 1},
                "hidden": {"passed": 1, "total": 1}}) as graded:
            self.assertEqual(self.execute("--runs", 3), 0, self.output)
        graded.assert_called_with(TASK, reference(TASK, "correct").encode())
        self.assertEqual(self.output.count("補評"), 2)
        self.assertEqual(len(self.calls()), 3)  # 只有還沒跑過的那次才作答
        self.assertEqual({self.record(number=n)["status"] for n in (1, 2, 3)}, {"solved"})

    def test_changed_grader_regrades_without_a_new_answer(self):
        with mock.patch.object(run, "grading", return_value=self.graded(grader="old")):
            self.execute()
        with mock.patch.object(run, "grading", return_value=self.graded("failed")):
            self.assertEqual(self.execute(), 0, self.output)
        self.assertEqual((len(self.calls()), self.record()["status"]), (1, "failed"))

    def test_a_different_setup_does_not_block_regrading(self):
        """CLI 更新只影響能不能合併；還沒評分的、評分器改過的都要先補評，不花錢。"""
        for first in (self.graded("ungraded"), self.graded(grader="old")):
            with self.subTest(first["status"]):
                shutil.rmtree(self.runs, ignore_errors=True)
                self.scenario()
                with mock.patch.object(run, "grading", return_value=first):
                    self.execute()
                launched = len(self.calls())
                self.scenario(version="2.1.359")
                with mock.patch.object(run, "grading", return_value=self.graded("failed")):
                    self.assertEqual(self.execute(), 1)
                self.assertEqual((self.record()["status"], self.record()["grader_sha256"]),
                                 ("failed", run.grader_digest(TASK)))
                self.assertIn("補評", self.output)
                self.assertIn("不能合併", self.output)
                self.assertEqual(len(self.calls()), launched)

    def test_a_changed_task_is_never_regraded(self):
        """那份答案回答的是舊題目：不補評、不覆寫舊成績，走過期的流程。"""
        files = run.task_files
        for first in (self.graded("ungraded"), self.graded(grader="old")):
            with self.subTest(first["status"]):
                shutil.rmtree(self.runs, ignore_errors=True)
                with mock.patch.object(run, "grading", return_value=first):
                    self.execute()
                old, launched = self.record(), len(self.calls())
                with mock.patch.object(run, "task_files", side_effect=lambda *a: {**files(*a), "task.md": b"changed"}):
                    with mock.patch.object(run, "grading", side_effect=AssertionError("不可重評")):
                        self.assertEqual(self.execute(), 1)
                    self.assertIn("不能合併", self.output)
                    self.assertEqual((self.record(), len(self.calls())), (old, launched))
                    with mock.patch.object(run, "grading", return_value=self.graded()) as graded:
                        self.assertEqual(self.execute("--rerun-stale"), 0, self.output)
                graded.assert_called_once()  # 只評新的那次
                [stale] = (self.runs / "stale").glob("*.json")
                self.assertEqual(json.loads(stale.read_text()), old)

    def test_old_records_stay_until_the_launch(self):
        """總上限不夠、或啟動前就失敗時，舊紀錄要留在原位。"""
        self.scenario(crash="x")
        self.execute()
        path, old = self.runs / f"{TASK}__baseline__sonnet__1.json", self.record()
        self.scenario(version="2.1.359")
        for flags, total in ((["--retry-invalid"], 2.5), (["--rerun-stale"], 2.5)):
            if flags == ["--retry-invalid"]:
                self.scenario()  # 設定相同，才會走到重跑無效的那條路
            else:
                self.scenario(version="2.1.359")
            with self.subTest(flags):
                self.assertEqual(self.execute(*flags, total=total), 1)
                self.assertIn("總上限", self.output)
                self.assertEqual(self.record(), old)
                with mock.patch.object(run, "prepare", side_effect=RuntimeError("disk full")), \
                        self.assertRaisesRegex(RuntimeError, "disk full"):
                    self.execute(*flags)
                self.assertEqual(self.record(), old)
        self.assertEqual([p.name for p in self.runs.iterdir()], [path.name])
        self.assertEqual(len(self.calls()), 1)

    def test_changed_grader_without_the_private_copy(self):
        """公開紀錄裡的全文和雜湊相符就用它重評；不符就列為未完成，不能沿用舊成績。"""
        self.scenario(solution=reference(TASK, "correct"))
        with mock.patch.object(run, "grading", return_value=self.graded(grader="old")):
            self.execute()
        shutil.rmtree(self.private)
        with mock.patch.object(run, "grading", return_value=self.graded(grader="older")) as graded:
            self.assertEqual(self.execute(), 0, self.output)
        graded.assert_called_once_with(TASK, reference(TASK, "correct").encode(), "baseline")

        path = self.runs / f"{TASK}__baseline__sonnet__1.json"
        path.write_text(json.dumps({**self.record(), "solution": "換過字的內容"}))
        with mock.patch.object(run, "grading", side_effect=AssertionError("沒有原文可以評")):
            self.assertEqual(self.execute(), 1)
        self.assertIn("未完成", self.output)
        self.assertNotIn("通過", self.output)
        self.assertIn("--rerun-stale", self.output)
        self.assertEqual(len(self.calls()), 1)

        with mock.patch.object(run, "grading", return_value=self.graded()):
            self.assertEqual(self.execute("--rerun-stale"), 0, self.output)
        self.assertEqual(len(self.calls()), 2)
        [old] = (self.runs / "stale").glob("*.json")
        self.assertEqual(json.loads(old.read_text())["solution"], "換過字的內容")
        self.assertEqual(run.spent(), 0.5)

    def test_order_is_reproducible(self):
        def order(seed):
            shutil.rmtree(self.runs, ignore_errors=True)
            with mock.patch.object(run, "grading", return_value=self.graded()):
                self.execute("--runs", 4, "--condition", "both", "--seed", seed)
            return [line.split("：")[0] for line in self.output.splitlines() if line.startswith(TASK)]
        first = order(1)
        self.assertEqual(len(first), 8)
        self.assertEqual(first, order(1))
        self.assertNotEqual(first, order(2))


class NoCases(Case):
    """不附公開案例的兩種條件。"""

    def test_only_the_cases_are_withheld(self):
        for task in grade.TASKS:
            with self.subTest(task):
                full, less = run.task_files(task, "baseline"), run.task_files(task, "no_cases")
                self.assertEqual(set(full) - set(less), {"public_cases.json", "public_expected.json", "public_test.go"})
                self.assertEqual({n for n in less if less[n] != full[n]}, {"task.md", "internal/harness/codec.go"})
                before, after = (f["task.md"].decode().splitlines() for f in (full, less))
                self.assertEqual(len(before), len(after))
                changed = [new for old, new in zip(before, after) if old != new]
                self.assertIn(len(changed), (2, 3))
                self.assertNotIn("公開案例", "".join(changed))
                self.assertNotIn("public_", "".join(after))
                self.assertIn("沒有附測試案例", "".join(changed))
                more = run.task_files(task, "no_cases_with_checklist")
                self.assertEqual(set(more) - set(less), {run.CHECKLIST.name})
                self.assertEqual({n: more[n] for n in less}, less)

    def test_no_expected_output_is_left_in_any_file(self):
        for task in grade.TASKS:
            text = b"".join(run.task_files(task, "no_cases").values()).decode()
            self.assertNotRegex(text, r"pub-\d\d|\"results\"|公開測試|公開案例|public_(?:cases|expected|test)")

    def test_changed_wording_stops_the_run(self):
        files = run.task_files(TASK, "baseline")
        files["task.md"] = files["task.md"].replace("評分另外有".encode(), "評分還有".encode())
        with self.assertRaises(ValueError):
            run.without_cases(files)

    def test_run_and_record(self):
        self.scenario(solution=reference(TASK, "correct"))
        self.assertEqual(self.execute("--condition", "both_no_cases"), 0, self.output)
        self.assertEqual(len(self.calls()), 2)
        for call in self.calls():
            self.assertFalse([f for f in call["files"] if "public" in f])
        plain, more = (self.record(c) for c in run.CONDITION_PAIRS["both_no_cases"])
        self.assertEqual((plain["status"], more["status"]), ("solved", "solved"))
        self.assertEqual(plain["report"]["public"]["passed"], plain["report"]["public"]["total"])  # 評分照樣全部跑
        self.assertEqual({k for k in plain["setup"] if plain["setup"][k] != more["setup"][k]},
                         {"prompt_sha256", "checklist_sha256"})
        self.assertNotEqual(plain["setup"]["task_sha256"], run.task_digest(TASK, "baseline"))
        # 再跑一次：設定相同，兩筆都略過，不再啟動模型
        self.assertEqual(self.execute("--condition", "both_no_cases"), 0, self.output)
        self.assertEqual(len(self.calls()), 2)

    def test_changed_public_answers_are_graded_again(self):
        """沒有交給受測者，但評分用得到：改了就要補評，不能沿用舊成績，也不必重新作答。"""
        for name in ("public_cases.json", "public_expected.json"):
            with self.subTest(name):
                shutil.rmtree(self.runs, ignore_errors=True)
                (self.bin / "calls.jsonl").unlink(missing_ok=True)
                self.scenario(solution=reference(TASK, "correct"))
                self.assertEqual(self.execute("--condition", "no_cases"), 0, self.output)
                repo = Path(tempfile.mkdtemp(dir=self.bin)) / "repo"
                shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "private", "runs", "__pycache__"))
                path = repo / "tasks" / TASK / name
                path.write_text(path.read_text() + "\n")
                again = {"status": "failed", "grader_sha256": "new"}
                with mock.patch.object(run, "REPO", repo), \
                        mock.patch.object(run, "grading", return_value=again) as graded:
                    self.execute("--condition", "no_cases")
                self.assertEqual(graded.call_count, 1, self.output)
                self.assertEqual(graded.call_args.args[2], "no_cases")
                self.assertEqual(self.record("no_cases")["status"], "failed")
                self.assertEqual(len(self.calls()), 1)

    def test_seeing_a_public_case_is_invalid_only_here(self):
        for condition, codes in (("no_cases", ["saw_answers"]), ("baseline", [])):
            events = [{"type": "assistant", "message": {"content": [
                          {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "ls /"}}]}},
                      {"type": "user", "message": {"content": [
                          {"type": "tool_result", "tool_use_id": "1", "content": "public_expected.json"}]}}]
            found = [c for c, _ in run.judge(TASK, "sonnet", events, "", 0, 1, "1", condition=condition)]
            self.assertEqual([c for c in found if c == "saw_answers"], codes)

    def test_the_whole_run_passes_the_condition_on(self):
        """從作答到紀錄走完整流程：條件漏傳時 judge 會用 baseline，看到公開案例也算有效。"""
        self.scenario(solution=reference(TASK, "correct"),
                      tool_calls=[["Bash", {"command": "cat /x/y.json"}, False, "pub-01"]])
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            for condition, status, codes in (("no_cases", "invalid", ["saw_answers"]),
                                             ("no_cases_with_checklist", "invalid", ["saw_answers"]),
                                             ("baseline", "solved", [])):
                self.execute("--condition", condition)
                record = self.record(condition)
                self.assertEqual((record["status"], [i["code"] for i in record["invalid"]]), (status, codes), condition)


class Records(unittest.TestCase):
    def test_published_records_still_match_their_task(self):
        """加新條件不能改到既有紀錄拿到的題目與提示詞，否則就不能比較。"""
        paths = sorted((ROOT / "runs").glob("*.json"))
        self.assertTrue(paths)
        for path in paths:
            record = json.loads(path.read_text(encoding="utf-8"))
            task, condition = record["task"], record["condition"]
            self.assertEqual(record["setup"]["task_sha256"], run.task_digest(task, condition), path.name)
            if record["report"]:  # 無效、交件被拒收的沒有評分，照設計沒有這個值
                self.assertEqual(record["grader_sha256"], run.grader_digest(task, condition), path.name)
            self.assertEqual(record["setup"]["prompt_sha256"], run.digest(run.build_prompt(condition).encode()), path.name)
            if run.has_checklist(condition):  # 改清單要另存新檔、另列條件，不能動到已經發出去的那一版
                self.assertEqual(record["setup"]["checklist_sha256"],
                                 run.digest(run.checklist_of(condition).read_bytes()), path.name)


class ChecklistVersions(unittest.TestCase):
    """新版清單是看過結果才改的，另列條件；和舊版條件只差清單的內容。"""

    PAIRS = (("with_checklist", "with_checklist_v2"), ("no_cases_with_checklist", "no_cases_with_checklist_v2"))

    def test_only_the_checklist_content_differs(self):
        for old, new in self.PAIRS:
            with self.subTest(new):
                before, after = run.task_files(TASK, old), run.task_files(TASK, new)
                self.assertEqual({n for n in before.keys() | after.keys() if before.get(n) != after.get(n)},
                                 {run.CHECKLIST.name})
                self.assertEqual(run.build_prompt(old), run.build_prompt(new))
                self.assertEqual(run.has_cases(old), run.has_cases(new))
                a, b = (run.setup_of(TASK, c, {}, "x") for c in (old, new))
                self.assertEqual({k for k in a if a[k] != b[k]}, {"checklist_sha256"})
                self.assertEqual(run.task_digest(TASK, old), run.task_digest(TASK, new))
                self.assertEqual(run.grader_digest(TASK, old), run.grader_digest(TASK, new))

    def test_only_item_11_changed(self):
        before, after = (p.read_text(encoding="utf-8").splitlines() for p in (run.CHECKLIST, run.CHECKLIST_V2))
        self.assertEqual(len(before), len(after))
        changed = [(old, new) for old, new in zip(before, after) if old != new]
        self.assertEqual(len(changed), 1)
        self.assertTrue(all(line.startswith("11. ") for line in changed[0]))
        self.assertIn("跳過數字前面的空白", changed[0][1])
        self.assertNotIn("跳過", changed[0][0])

    def test_condition_pairs(self):
        self.assertEqual(run.CONDITION_PAIRS, {"both": ("baseline", "with_checklist"),
                                               "both_no_cases": ("no_cases", "no_cases_with_checklist"),
                                               "both_checklists": self.PAIRS[0],
                                               "both_checklists_no_cases": self.PAIRS[1]})
        for condition in run.CONDITIONS:
            self.assertEqual(run.checklist_of(condition) is not None, "with_checklist" in condition, condition)


class ChecklistPairs(Case):
    """原版與新版清單在同一批裡打亂順序跑。"""

    def test_both_versions_run_in_one_batch(self):
        for pair in ("both_checklists", "both_checklists_no_cases"):
            with self.subTest(pair), mock.patch.object(run, "grading", return_value=Batch.graded()):
                self.assertEqual(self.execute("--condition", pair, "--runs", 4, "--seed", 1), 0, self.output)
                order = [line.split("__")[1] for line in self.output.splitlines() if line.startswith(TASK)]
                old, new = run.CONDITION_PAIRS[pair]
                self.assertEqual(sorted(order), sorted([old, new] * 4))
                self.assertNotEqual(order, [old] * 4 + [new] * 4)  # 有打亂
                a, b = (self.record(c)["setup"] for c in (old, new))
                self.assertEqual({k for k in a if a[k] != b[k]}, {"checklist_sha256"})


class Handout(Case):
    """受測者拿到什麼、看得到什麼。"""

    def setUp(self):
        super().setUp()
        with mock.patch.object(run, "grading", return_value=Batch.graded()), \
                mock.patch.dict(os.environ, {"GITHUB_TOKEN": "x", "ANTHROPIC_API_KEY": "x", "SOME_NAME": run.REPO.name}):
            self.execute("--condition", "both", "--seed", 1)
        self.by_condition = {"with_checklist" if any(run.CHECKLIST.name in f for f in c["files"]) else "baseline": c
                             for c in self.calls()}

    def test_files(self):
        task = {f"work/{p.relative_to(ROOT / 'tasks' / TASK)}" for p in (ROOT / "tasks" / TASK).rglob("*")
                if p.is_file() and p.name != ".DS_Store"}
        self.assertEqual(set(self.by_condition["baseline"]["files"]), task)
        self.assertEqual(set(self.by_condition["with_checklist"]["files"]), task | {"work/php-go-differences.md"})

    def test_prompts_differ_by_one_line(self):
        base = self.by_condition["baseline"]["prompt"].splitlines()
        more = self.by_condition["with_checklist"]["prompt"].splitlines()
        self.assertEqual([line for line in more if line not in base], [run.CHECKLIST_LINE.strip()])
        self.assertEqual([line for line in more if line != run.CHECKLIST_LINE.strip()], base)

    def test_only_the_prompt_and_the_checklist_differ(self):
        def same(call):
            root = str(Path(call["cwd"]).parent)
            return json.loads(json.dumps([call["argv"], call["env"]]).replace(root, "R"))
        self.assertEqual(same(self.by_condition["baseline"]), same(self.by_condition["with_checklist"]))
        a, b = (self.record(c)["setup"] for c in run.CONDITION_PAIRS["both"])
        self.assertEqual({k for k in a if a[k] != b[k]}, {"prompt_sha256", "checklist_sha256"})

    def test_nothing_handed_over_names_the_project_or_the_condition(self):
        for call in self.calls():
            text = json.dumps([call["argv"], call["env"], call["cwd"], call["prompt"], call["files"]]).lower()
            for word in (run.REPO.name, "baseline", "with_checklist", "eval", "experiment", "hidden", "docker", TASK,
                         "sources.md", "answers"):
                self.assertNotIn(word.lower(), text)

    def test_outer_secrets_are_not_passed(self):
        personal = {"HOME", "USER", "LOGNAME", "CLAUDE_CONFIG_DIR"}
        for call in self.calls():
            # 扣掉的是 macOS 與 /usr/bin/python3 啟動假 claude 時自己加的
            names = set(call["env"]) - {"__CF_USER_TEXT_ENCODING", "LC_CTYPE", "PWD", "SHLVL", "_", "OLDPWD",
                                        "SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH"}
            self.assertEqual(names - personal, set(run.child_env(Path("/x"), Path("/g"))) - personal)

    def test_each_run_has_its_own_go_cache(self):
        caches = [c["env"]["GOCACHE"] for c in self.calls()]
        self.assertEqual(len(set(caches)), 2)
        for call in self.calls():
            self.assertTrue(call["env"]["GOCACHE"].startswith(str(Path(call["cwd"]).parent) + "/"))

    def test_isolation_flags(self):
        for call in self.calls():
            argv, root = call["argv"], Path(call["cwd"]).parent
            pairs = dict(zip(argv, argv[1:]))
            for flag in ("--restricted", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
                         "--disable-slash-commands"):
                self.assertIn(flag, argv)
            self.assertEqual(pairs["--tools"], "Read,Edit,Write,Glob,Grep,Bash")
            self.assertEqual(pairs["--permission-mode"], "dontAsk")
            self.assertEqual(pairs["--allowedTools"], f"Bash,Edit(/{root}/work/**)")
            self.assertNotIn("--dangerously-skip-permissions", argv)
            settings = json.loads(pairs["--settings"])
            box = settings["sandbox"]
            self.assertTrue(box["enabled"] and box["failIfUnavailable"])
            self.assertIs(box["allowUnsandboxedCommands"], False)
            self.assertNotIn("excludedCommands", box)
            self.assertEqual(box["network"], {"allowedDomains": [], "strictAllowlist": True})
            self.assertEqual(box["filesystem"]["allowRead"], [str(root)])
            self.assertEqual(box["filesystem"]["allowWrite"], [str(root / "t")])
            for place in (str(run.HOME.parent), "/private/tmp", "/private/var/folders"):
                self.assertIn(place, box["filesystem"]["denyRead"])
            self.assertTrue(settings["permissions"]["blockReadsOutsideWorkingDirectories"])
            self.assertTrue(settings["permissions"]["blockWritesOutsideWorkingDirectories"])
            self.assertEqual(settings["permissions"]["deny"], [f"Read(/{run.HOME.parent}/**)"])

    def test_every_denied_place_is_listed(self):
        """這幾串少一項不會讓別的測試失敗：沙盒檢查用的是重建的規則，家目錄那條會蓋過其中幾項。"""
        box = run.session_settings(Path("/private/tmp/wk-a"))["sandbox"]["filesystem"]
        for place in (str(run.HOME.parent), "/Volumes", "/private/tmp", "/private/var/tmp", "/private/var/folders"):
            with self.subTest(place):
                self.assertIn(place, box["denyRead"])
        for name in (".credentials.json", "projects", "history.jsonl", "file-history", "paste-cache", "shell-snapshots",
                     "session-env", "skills", "plugins", "commands", "agents", "rules", "CLAUDE.md", "settings.json",
                     "plans", "sessions", "backups", "*", "*/*", "*/*/*"):
            with self.subTest(name):
                self.assertIn(str(run.CONFIG_DIR / name), box["denyRead"])
        self.assertIn(str(run.CONFIG_DIR), box["denyRead"])
        self.assertEqual(set(box["denyWrite"]),
                         {"/private/tmp/claude", f"/private/tmp/claude-{os.getuid()}", str(run.HOME)})

    def test_the_denied_list_does_not_name_what_is_really_there(self):
        """受測者看得到這份清單，所以不能有這台機器的項目名稱。"""
        config = self.base / "config"
        (config / "private-name").mkdir(parents=True)
        with mock.patch.object(run, "CONFIG_DIR", config):
            self.assertNotIn("private-name", json.dumps(run.session_settings(Path("/private/tmp/wk-a"))))

    def test_the_config_directory_is_neither_recorded_nor_hashed(self):
        """設定目錄放在哪裡、叫什麼，都不進公開紀錄，也不影響設定雜湊。"""
        root = Path("/private/tmp/wk-a")

        def config(place):
            with mock.patch.object(run, "CONFIG_DIR", Path(place)):
                env = {**run.child_env(root, Path("/g")), "CLAUDE_CONFIG_DIR": place}
                return run.launch_config(run.build_command("claude", "sonnet", root, 1), env, root)
        plain = config(str(run.HOME / ".claude"))
        self.assertIn("<config>", json.dumps(plain))
        for place in (str(run.HOME / "acme-corp" / ".claude-acme"), "/opt/acme-corp/claude", "/Volumes/acme-corp/cfg",
                      "/private/tmp/acme-corp/x"):
            with self.subTest(place):
                self.assertEqual(config(place), plain)
                self.assertNotIn("acme", json.dumps(config(place)))

    def test_public_record_has_no_local_details(self):
        for path in self.runs.glob("*.json"):
            text = path.read_text()
            for word in (str(run.HOME), run.HOME.name, os.uname().nodename.split(".")[0], "/wk-"):
                self.assertNotIn(word, text)

    def test_hashes_do_not_depend_on_the_directory_but_on_every_setting(self):
        def config(root="/private/tmp/wk-a", **env):
            command = run.build_command("claude", "sonnet", Path(root), 1)
            return run.launch_config(command, {**run.child_env(Path(root), Path("/g")), **env}, Path(root))
        self.assertEqual(config(), config("/private/tmp/wk-b"))
        self.assertNotEqual(config(), config(GOFLAGS="x"))
        with mock.patch.object(run, "TOOLS", ("Read",)):
            changed = config()
        self.assertNotEqual(config(), changed)


class Killed(Case):
    """從命令列的方式另開一個行程執行 run.main，再用訊號打斷它。"""

    DRIVER = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import run
run.RUNS, run.PRIVATE = Path(sys.argv[2]), Path(sys.argv[3])
run.find_cli, run.preflight = (lambda: sys.argv[4]), (lambda: None)
sys.exit(run.main(sys.argv[5:]))
"""

    def interrupt(self, number, before=None):
        def start():
            # 測試本身在背景或用 nohup 執行時，「忽略」狀態會傳給子行程；先設回預設，每個測試再各自調整。
            for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                signal.signal(s, signal.SIG_DFL)
            if before:
                before()

        self.scenario(sleep=120, solution=reference(TASK, "correct"))
        runner = subprocess.Popen(
            [sys.executable, "-c", self.DRIVER, str(ROOT), str(self.runs), str(self.private), str(self.cli),
             "--task", TASK, "--model", "sonnet", "--execute", "--max-total-usd", "50"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            preexec_fn=start)
        self.addCleanup(self.kill_everything, runner)
        deadline = time.monotonic() + 30
        while not (self.bin / "child.pid").exists() or not (self.bin / "child.pid").read_text():
            self.assertLess(time.monotonic(), deadline, "假 claude 沒有啟動")
            time.sleep(0.05)
        runner.send_signal(number)
        return runner

    def fake_pids(self):
        """假 claude 與它開的 sleep，還活著的。"""
        found = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True).stdout
        pids = {int(line.split()[0]) for line in found.splitlines() if str(self.cli) in line and " -p " in line}
        child = int((self.bin / "child.pid").read_text())
        return pids | ({child} if subprocess.run(["ps", "-p", str(child)], capture_output=True).returncode == 0 else set())

    def kill_everything(self, runner):
        if runner.poll() is None:
            runner.kill()
        runner.wait()
        if (self.bin / "child.pid").exists():
            for pid in self.fake_pids():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        for call in self.calls():
            run.remove_tree(Path(call["cwd"]).parent)

    def check_recorded(self):
        record = self.record()
        self.assertEqual((record["status"], [i["code"] for i in record["invalid"]]), ("invalid", ["interrupted"]))
        self.assertIsNone(record["total_cost_usd"])
        self.assertEqual(run.spent(), run.MAX_RUN_USD)

    def test_hangup_and_termination_clean_up_and_count_the_cost(self):
        for number in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            with self.subTest(number.name):
                shutil.rmtree(self.runs, ignore_errors=True)
                for name in ("calls.jsonl", "child.pid"):
                    (self.bin / name).unlink(missing_ok=True)
                runner = self.interrupt(number)
                self.assertNotEqual(runner.wait(timeout=30), 0)
                deadline = time.monotonic() + 5  # 剛被結束的行程要一點時間才從列表消失
                while self.fake_pids() and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertEqual(self.fake_pids(), set())
                self.assertEqual(self.leftovers(), [])
                self.check_recorded()
                self.assertEqual(self.execute(), 1)  # 重跑：略過，不會再啟動
                self.assertEqual(len(self.calls()), 1)

    def test_nohup_is_respected(self):
        runner = self.interrupt(signal.SIGHUP, before=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
        time.sleep(1)
        self.assertIsNone(runner.poll())

    def test_after_sigkill_nothing_is_started_until_the_survivors_are_gone(self):
        self.interrupt(signal.SIGKILL).wait(timeout=30)
        self.check_recorded()
        alive = self.fake_pids()
        self.assertEqual(len(alive), 2)
        for flags in ([], ["--retry-invalid"], ["--rerun-stale", "--runs", 3]):
            code = self.execute(*flags)
            self.assertIn("還有行程活著", str(code))
            for pid in alive:
                self.assertIn(str(pid), code)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.fake_pids(), alive)  # 只報錯，不代為結束

        for pid in alive:
            os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.leftovers(), [])
        self.scenario()
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute("--retry-invalid"), 0, self.output)
        self.assertEqual(run.spent(), run.MAX_RUN_USD + 0.25)

    def test_a_reused_pid_is_not_a_survivor(self):
        root = Path("/private/tmp") / f"wk-{uuid.uuid4().hex}"
        run.register(root, os.getpid())  # 這個 pid 活著
        with self.assertRaisesRegex(SystemExit, str(os.getpid())):
            run.refuse_survivors()
        path = self.private / "active" / f"{root.name}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "started": "Mon Jan  1 00:00:00 2024"}))
        run.refuse_survivors()  # 同一個 pid、不同的啟動時間：是別的行程
        self.assertFalse(path.exists())

    def test_a_damaged_registration_says_what_to_do(self):
        folder = self.private / "active"
        folder.mkdir(parents=True)
        for text in ("{", "[]", '{"root": "/private/tmp/wk-x"}', '{"root": 3, "pid": 1, "started": null}'):
            with self.subTest(text):
                (folder / "wk-x.json").write_text(text)
                message = str(self.execute())
                self.assertIn("確認沒有殘留的作答行程，之後可以刪除此檔", message)
                self.assertIn(str(folder / "wk-x.json"), message)
        self.assertEqual(self.calls(), [])

    def test_a_bystander_is_reported_but_never_killed(self):
        """只在參數裡提到作答目錄的行程（例如使用者在看那個目錄）不能被結束。"""
        root = Path("/private/tmp") / f"wk-{uuid.uuid4().hex}"
        bystander = subprocess.Popen(["/bin/sh", "-c", "sleep 60; :", str(root)], cwd="/", start_new_session=True)
        self.addCleanup(lambda: (run.stop(bystander), bystander.wait()))
        run.stop_leftovers(root)
        self.assertIsNone(bystander.poll())
        run.register(root)
        with self.assertRaisesRegex(SystemExit, str(bystander.pid)):
            run.refuse_survivors()

    def test_the_record_exists_before_the_launch(self):
        checked = []

        def launch(*_):
            # 這裡丟出的 OSError 會被當成啟動失敗，所以另外記下真的檢查完了
            self.check_recorded()
            self.assertEqual(len(list((self.private / "active").iterdir())), 1)
            checked.append(True)
            return b"", b"", 1, 0.1
        with mock.patch.object(run, "launch", side_effect=launch):
            self.execute()
        self.assertEqual(checked, [True])
        self.assertEqual(self.record()["invalid"][0]["code"], "launch_failed")
        self.assertEqual(list((self.private / "active").iterdir()), [])

    def test_a_failed_cleanup_keeps_everything_and_stops(self):
        """lsof 在作答途中壞掉：輸出、花費、solution.go 都要存好；登記留著，下次確認過才繼續，並且補評而不重跑。"""
        self.scenario(solution=reference(TASK, "correct"), cost=0.4)
        with mock.patch.object(run, "stop_leftovers", side_effect=SystemExit("停止：lsof 不能用")), \
                mock.patch.object(grade, "grade", side_effect=AssertionError("還不能評分")):
            self.assertIn("lsof", str(self.execute("--runs", 3)))
        [call] = self.calls()
        self.addCleanup(run.remove_tree, Path(call["cwd"]).parent)
        [record] = [json.loads(p.read_text()) for p in self.runs.glob("*.json")]
        self.assertEqual((record["status"], record["total_cost_usd"], record["invalid"]), ("ungraded", 0.4, []))
        self.assertEqual(record["solution"], reference(TASK, "correct"))
        raw = self.private / record["private_copy"]
        self.assertEqual((raw / "solution.go").read_text(), reference(TASK, "correct"))
        self.assertIn('"result"', (raw / "stream.jsonl").read_text())
        self.assertEqual(run.spent(), 0.4)
        self.assertEqual(len(list((self.private / "active").iterdir())), 1)
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute("--runs", record["run"]), 0, self.output)
        self.assertIn("補評", self.output)
        self.assertEqual(self.leftovers(), [])

    def test_missing_external_tools_are_found_before_spending(self):
        real = subprocess.run
        for tool in ("lsof", "ps"):
            def missing(args, *rest, tool=tool, **kwargs):
                if args[0] == tool:
                    raise FileNotFoundError(tool)
                return real(args, *rest, **kwargs)
            with self.subTest(tool), mock.patch.object(run.subprocess, "run", side_effect=missing), \
                    mock.patch.object(grade, "Sandbox", side_effect=AssertionError("應該更早停下")), \
                    self.assertRaisesRegex(SystemExit, tool):
                REAL_PREFLIGHT()

    def test_second_batch_is_refused(self):
        self.private.mkdir()
        with open(self.private / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("另一批正在執行", str(self.execute()))
        self.assertEqual(self.calls(), [])
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.assertEqual(self.execute(), 0, self.output)


class OddOutput(Case):
    """CLI 輸出怪內容時，紀錄與花費都不能漏。"""

    @staticmethod
    def result(cost="0.25", text='"ok"'):
        return ('{"type":"result","subtype":"success","is_error":false,"num_turns":1,'
                f'"total_cost_usd":{cost},"result":{text}}}')

    def run_with(self, raw):
        self.scenario(raw_result=raw, solution=reference(TASK, "correct"))
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.code = self.execute()
        calls = len(self.calls())
        with mock.patch.object(run, "grading", return_value=Batch.graded()):
            self.execute()
        self.assertEqual(len(self.calls()), calls, "重跑又啟動了一次")
        return self.record()

    def test_lone_surrogates(self):
        record = self.run_with(self.result(text=r'"half \ud83d emoji"'))
        self.assertEqual((self.code, record["status"]), (0, "solved"))
        self.assertEqual(run.spent(), 0.25)

    def test_unreadable_costs_count_as_the_limit(self):
        for cost in ('"0.25"', '"free"', "null", "true", "[1]", '{"usd":1}', "-3", "NaN", "Infinity", "1e999",
                     "9" * 350, "9" * 5000):
            with self.subTest(cost):
                shutil.rmtree(self.runs, ignore_errors=True)
                record = self.run_with(self.result(cost))
                self.assertEqual((record["status"], record["total_cost_usd"]), ("solved", None))
                self.assertEqual(run.spent(), run.MAX_RUN_USD)

    def test_unknown_shapes_keep_the_record_the_answer_and_the_cost(self):
        self.scenario(init={"tools": 5}, solution=reference(TASK, "correct"))
        self.assertEqual(self.execute(), 1)
        record = self.record()
        self.assertEqual([i["code"] for i in record["invalid"]], ["unreadable_output"])
        self.assertEqual((record["total_cost_usd"], record["solution"]), (0.25, reference(TASK, "correct")))

    def test_a_damaged_record_stops_instead_of_undercounting(self):
        self.runs.mkdir()
        (self.runs / "x.json").write_text("{")
        self.assertIn("讀不懂", str(self.execute()))
        self.assertEqual(self.calls(), [])


class Scrubbing(unittest.TestCase):
    def test_every_spelling_of_the_local_details(self):
        with mock.patch.object(run, "HOME", Path("/Users/somebody")):
            for text in ("/Users/somebody/x", "%2FUsers%2Fsomebody%2Fx", "%2fusers%2fsomebody", "somebodyProjects",
                         "-Users-somebody-Projects", "xsomebody_y", "file:///Users/somebody", "SOMEBODY"):
                self.assertNotIn("somebody", run.scrub(text).lower(), text)
        root = Path("/private/tmp/wk-abc")
        for text in ("/private/tmp/wk-abc/t", "/tmp/wk-abc", "%2Fprivate%2Ftmp%2Fwk-abc%2Ft"):
            self.assertNotIn("wk-abc", run.scrub(text, root))
        session = "0b1c2d3e-1111-4222-8333-944445555666"
        self.assertEqual(run.scrub({"a": [f"see {session}.jsonl"]}), {"a": ["see <id>.jsonl"]})

    def test_the_config_directory(self):
        config = Path("/Users/somebody/acme-corp/.claude-work")
        with mock.patch.object(run, "CONFIG_DIR", config), mock.patch.object(run, "HOME", Path("/Users/somebody")):
            for text in (f"{config}/projects/x", "%2FUsers%2Fsomebody%2Facme-corp%2F.claude-work%2Fx",
                         "/x/-Users-somebody-acme-corp--claude-work/y", "ls .claude-work", "cat ~/acme-corp/.claude-work/x"):
                self.assertNotRegex(run.scrub(text).lower(), "acme|claude-work", text)
        with mock.patch.object(run, "CONFIG_DIR", Path("/Users/somebody/acme-corp/.claude")), \
                mock.patch.object(run, "HOME", Path("/Users/somebody")):
            for text in ("~/acme-corp/.claude/x", "$HOME/acme-corp/.claude", "${HOME}/acme-corp/.claude",
                         "/Users/somebody/acme-corp/.claude"):
                self.assertNotIn("acme", run.scrub(text), text)
        with mock.patch.object(run, "CONFIG_DIR", Path("/x/claude")):
            self.assertEqual(run.scrub("claude-sonnet-5-6"), "claude-sonnet-5-6")

    def test_ordinary_text_is_untouched(self):
        for text in ("func FormatTime(s int) string", "a" * 64, "12-34-56", "hid-01"):
            self.assertEqual(run.scrub(text), text)


class EndToEnd(Case):
    def test_clean_restart_hides_the_project_from_the_process_list(self):
        """照使用者的方式從命令列執行：複製一份 repo 到別的名字，看假 claude 的父行程帶著什麼。"""
        home = self.base / "home"
        repo = home / "work" / "telltale-project"
        repo.mkdir(parents=True)
        for name in ("tasks", "hidden", "answers", "references", "grader", "checklist"):
            shutil.copytree(ROOT / name, repo / name)
        for name in ("run.py", "grade.py"):
            shutil.copy(ROOT / name, repo / name)
        self.scenario(solution=reference(TASK, "correct"))
        host = subprocess.run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                              capture_output=True, text=True, check=True).stdout.strip()
        done = subprocess.run(
            [sys.executable, "run.py", "--task", TASK, "--model", "sonnet", "--execute", "--max-total-usd", "3"],
            cwd=repo, capture_output=True, text=True,
            env={"PATH": f"{self.bin}:{repo}/bin:{os.environ['PATH']}", "HOME": str(home), "DOCKER_HOST": host,
                 "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "SECRET_NAME": "telltale-project"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        record = json.loads((repo / "runs" / f"{TASK}__baseline__sonnet__1.json").read_text())
        self.assertEqual(record["status"], "solved", record)
        parent = self.calls()[0]["parent"]
        self.assertIn(" - ", parent)  # python -，看得到內容才代表檢查有效
        self.assertIn("HOME=", parent)
        self.assertNotIn("telltale-project", parent)
        self.assertNotIn(TASK, parent)

    def test_repo_outside_home_is_refused(self):
        with mock.patch.object(run, "HOME", Path("/nonexistent")), self.assertRaisesRegex(SystemExit, "家目錄"):
            REAL_PREFLIGHT()

    def test_real_claude_cannot_be_started(self):
        with self.assertRaisesRegex(RuntimeError, "真的 claude"):
            subprocess.run(["claude", "-p", "x"])


REAL_PREFLIGHT = run.preflight


if __name__ == "__main__":
    unittest.main()
