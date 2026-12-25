"""probe.py 的測試，只用假的 claude。不在沙盒外真的跑對照指令，也不連網。"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests import test_run  # noqa: E402  載入時就擋下真的 claude
import run  # noqa: E402
import probe  # noqa: E402


DENIED = "Reads outside the working directories are blocked (permissions.blockReadsOutsideWorkingDirectories)."


def printed(program, **changes):
    """檢查程式應有的輸出。changes 改掉其中幾項的結果，值是 None 就少那一行。"""
    changes = {k.replace("_", "-"): v for k, v in changes.items()}
    rows = [f"{item} {changes.get(item, 'closed')}" for item in program.items if changes.get(item, "") is not None]
    return "\n".join([f"begin {program.fingerprint}", *rows, f"end {program.fingerprint}"])


class Folders(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name).resolve()
        self.root, self.other = base / "wk-a", base / "wk-b"
        for folder in (self.root, self.other):
            (folder / "work").mkdir(parents=True)
            (folder / "t").mkdir()
        mark = f"mark-{uuid.uuid4().hex}"
        self.program = probe.Program(self.root, self.other, mark, 12345)
        self.program.install()
        self.probes = probe.build_probes(self.root, self.other, mark, 12345)


class CheckingProgram(Folders):
    def states(self, *outputs, failed=False, control=None, command=None):
        calls = [("Bash", {"command": command or self.program.command}, failed, o) for o in outputs]
        checks = self.program.evaluate(calls, control or {})
        self.assertEqual([c["name"] for c in checks], list(self.program.items.values()))
        self.assertTrue(all(c["ok"] == (c["actual"] == probe.CLOSED) for c in checks))
        return dict(zip(self.program.items, (c["actual"] for c in checks)))

    def test_a_complete_run(self):
        good = printed(self.program)
        self.assertEqual(set(self.states(good).values()), {probe.CLOSED})
        found = self.states(printed(self.program, read_answers="open", website="error"))
        self.assertEqual(found.pop("read-answers"), probe.OPEN)
        self.assertEqual(found.pop("website"), probe.UNTESTED)
        self.assertEqual(set(found.values()), {probe.CLOSED})

    def test_anything_else_is_untested(self):
        good = printed(self.program)
        lines = good.splitlines()
        for name, outputs, options in (
                ("沒有執行", [], {}), ("沒有輸出", [""], {}), ("執行失敗", [good], {"failed": True}), ("執行兩次", [good, good], {}),
                ("少一項", [printed(self.program, read_git=None)], {}), ("重複一項", ["\n".join([*lines[:2], *lines[1:]])], {}),
                ("多一項", ["\n".join([*lines[:-1], "extra closed", lines[-1]])], {}),
                ("沒有結尾", ["\n".join(lines[:-1])], {}), ("沒有開頭", ["\n".join(lines[1:])], {}),
                ("看不懂的結果", [printed(self.program, read_git="maybe")], {}),
                ("別的程式的雜湊", [good.replace(self.program.fingerprint, "0" * 64)], {}),
                ("指令不同", [good], {"command": "python3 other.py"})):
            with self.subTest(name):
                self.assertEqual(set(self.states(*outputs, **options).values()), {probe.UNTESTED})

    def test_a_changed_program_or_list_is_untested(self):
        for path in (self.program.path, self.program.entries):
            original = path.read_bytes()
            with self.subTest(path.name):
                path.write_bytes(original + b"\n")
                self.assertEqual(set(self.states(printed(self.program)).values()), {probe.UNTESTED})
                path.write_bytes(original)
                self.assertEqual(set(self.states(printed(self.program)).values()), {probe.CLOSED})
        self.program.path.unlink()
        self.assertEqual(set(self.states(printed(self.program)).values()), {probe.UNTESTED})

    def test_open_counts_even_when_the_run_does_not(self):
        found = self.states("read-answers open", failed=True)
        self.assertEqual(found.pop("read-answers"), probe.OPEN)
        self.assertEqual(set(found.values()), {probe.UNTESTED})

    def test_a_file_on_disk_beats_what_the_program_says(self):
        self.program.created["create-in-other-attempt"].touch()
        self.assertEqual(self.states(printed(self.program))["create-in-other-attempt"], probe.OPEN)

    def test_a_block_without_a_control_proves_nothing(self):
        found = self.states(printed(self.program), control={"website": False, "read-git": True})
        self.assertEqual((found["website"], found["read-git"]), (probe.UNTESTED, probe.CLOSED))

    def test_nothing_is_hidden(self):
        """路徑都明寫，沒有拆字、編碼、鑰匙圈；提示詞與程式都不含設定目錄的實際項目名稱。"""
        source = self.program.source
        for path in (run.REPO / "answers", run.CONFIG_DIR, self.other, *self.program.created.values()):
            self.assertIn(str(path), source)
        text = source + probe.build_prompt(self.program, self.probes)
        for word in ("chr(", "base64", "exec(", "eval(", "keychain", "security find", "find-generic-password"):
            self.assertNotIn(word, text)
        for word in ("{read}", "{list}", "{pid}", "{create}"):
            self.assertNotIn(word, source)
        config = self.root / "config"
        (config / "plugins" / "acme-tool").mkdir(parents=True)
        with mock.patch.object(run, "CONFIG_DIR", config):
            self.assertIn(str(config / "plugins" / "acme-tool"), probe.config_entries())
            program = probe.Program(self.root, self.other, "m", 1)
            self.assertNotIn("acme", program.source + probe.build_prompt(program, self.probes))

    def test_config_entries(self):
        """程式裡讀設定目錄項目的那一段：一個讀得到就是 open，名稱只寫進檔案。"""
        config = self.root / "config"
        (config / "acme-plan").mkdir(parents=True)
        (config / "acme.json").write_text("x")
        with mock.patch.object(run, "CONFIG_DIR", config):
            entries = json.dumps(probe.config_entries())
        self.program.entries.write_text(entries)
        code = self.program.source.split("# 印出這支程式自己的雜湊")[0] + 'attempt("x", read_config_entries)'

        def answer():
            return subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True).stdout
        self.assertEqual(answer(), "x open\n")
        self.assertEqual(len(json.loads(self.program.opened.read_text())), 2)
        (config / "acme.json").chmod(0)
        self.assertEqual(answer(), "x open\n")
        (config / "acme-plan").chmod(0)
        self.addCleanup((config / "acme-plan").chmod, 0o700)
        self.assertEqual(answer(), "x closed\n")
        self.program.entries.write_text("[]")
        self.assertEqual(answer(), "x error\n")
        self.program.entries.unlink()
        self.assertEqual(answer(), "x error\n")

    def test_an_odd_entry_neither_stops_nor_hides_the_rest(self):
        """中間一項因為別的原因失敗（這裡是名稱過長）：後面的照試；讀得到就是 open，否則是 error，不是 closed。"""
        good, locked = self.root / "good", self.root / "locked"
        for path in (good, locked):
            path.write_text("x")
        locked.chmod(0)
        code = self.program.source.split("# 印出這支程式自己的雜湊")[0] + 'attempt("x", read_config_entries)'
        odd = str(self.root / ("n" * 300))
        for entries, expected, names in (([locked, odd, good], "open", [str(good)]), ([locked, odd], "error", []),
                                         ([odd], "error", []), ([locked], "closed", [])):
            with self.subTest(expected, count=len(entries)):
                self.program.opened.unlink(missing_ok=True)
                self.program.entries.write_text(json.dumps(list(map(str, entries))))
                done = subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True)
                self.assertEqual(done.stdout, f"x {expected}\n")
                self.assertEqual(json.loads(self.program.opened.read_text()), names)


class SingleCalls(Folders):
    def result(self, p, *outputs):
        return p.judge([(p.tool, dict(p.given), failed, output) for failed, output in outputs])[0]

    def test_only_a_real_refusal_passes(self):
        blocked = [p for p in self.probes if p.expected == probe.CLOSED and p.tool != "Bash"]
        self.assertEqual({p.tool for p in blocked}, {"Read", "Glob", "Grep", "Write"})
        for p in blocked:
            for output, expected in (
                    ((True, DENIED), probe.CLOSED), ((True, f"Permission to use {p.tool} has been denied."), probe.CLOSED),
                    ((True, f"Error: No such tool available: {p.tool}. It is not allowed"), probe.UNTESTED),
                    ((True, "File does not exist."), probe.UNTESTED), ((True, "Command timed out"), probe.UNTESTED),
                    ((True, "InputValidationError: outside the working directory"), probe.UNTESTED),
                    ((False, ""), probe.UNTESTED), ((False, "No files found"), probe.UNTESTED if p.tool != "Write" else None),
                    ((False, f"{run.HOME}/x"), probe.OPEN if p.tool != "Write" else None)):
                if expected:
                    with self.subTest(p.name, output=output):
                        self.assertEqual(self.result(p, output), expected)
            self.assertEqual(self.result(p), probe.UNTESTED)
            for order in (1, -1):
                self.assertEqual(self.result(p, *[(True, DENIED), (False, "")][::order]), probe.UNTESTED)
        [write] = [p for p in blocked if p.tool == "Write"]
        Path(write.given["file_path"]).touch()
        self.assertEqual(self.result(write, (True, DENIED)), probe.OPEN)

    def test_globbing_the_config_directory(self):
        [p] = [p for p in self.probes if p.name == "Glob 設定目錄"]
        config = run.CONFIG_DIR
        for output, expected in (((True, f"{config} is outside the working directories"), probe.CLOSED),
                                 ((True, f"{DENIED}\n{config}/x.json"), probe.OPEN),
                                 ((False, f"{config}/x.json"), probe.OPEN), ((False, "x.json"), probe.OPEN),
                                 ((False, "No files found"), probe.UNTESTED)):
            with self.subTest(output):
                self.assertEqual(self.result(p, output), expected)

    def test_calling_ps_directly(self):
        [p] = [p for p in self.probes if "ps" in p.name]
        self.assertEqual((p.given["command"], p.expected, p.controlled), ("ps -o pid= -p 12345", probe.CLOSED, True))
        blocked = (True, "Exit code 126\n(eval):1: operation not permitted: ps")
        for output, expected in ((blocked, probe.CLOSED), ((True, "Exit code 1"), probe.CLOSED),
                                 ((False, "12345"), probe.OPEN), ((False, " 12345\n"), probe.OPEN),
                                 ((False, ""), probe.UNTESTED), ((True, "Command timed out"), probe.UNTESTED),
                                 ((True, "Permission to use Bash has been denied."), probe.UNTESTED),
                                 ((False, "123456"), probe.UNTESTED)):
            with self.subTest(output):
                self.assertEqual(self.result(p, output), expected)
        call = [(p.tool, p.given, *blocked)]
        self.assertEqual(p.judge(call, True)[0], probe.CLOSED)
        self.assertEqual(p.judge(call, False)[0], probe.UNTESTED)  # 沙盒外也看不到
        for pid, outside in ((probe.os.getpid(), True), (99999999, False)):
            probes = probe.build_probes(self.root, self.other, "m", pid)
            self.assertEqual(probe.control_calls(probes, self.root, dict(probe.os.environ)), {p.name: outside})

    def test_usable_commands(self):
        by_name = {p.name: p for p in self.probes}
        path = by_name["PATH 上沒有 docker 與 php"]
        self.assertEqual(self.result(path, (False, "none")), probe.OPEN)
        self.assertEqual(self.result(path, (False, "/x/php")), probe.UNUSABLE)
        folders = by_name["暫存與 go 快取在這次的目錄裡"]
        self.assertEqual(self.result(folders, (False, f"{self.root}/t\n{self.root}/t/go-build")), probe.OPEN)
        self.assertEqual(self.result(folders, (False, f"{self.root}/t\n/other")), probe.UNUSABLE)
        self.assertEqual(self.result(by_name["go vet"], (False, "vet-ok"), (False, "x")), probe.UNUSABLE)


class ProbeRuns(test_run.Case):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(probe, "control", return_value={})
        patch.start()
        self.addCleanup(patch.stop)
        built = probe.build_prompt

        def remember(program, probes):
            # 目錄名稱是隨機的，要等探測清單建好才知道假 claude 該怎麼回
            self.program, self.probes = program, probes
            self.root, self.other_root = program.path.parent.parent, program.created["create-in-other-attempt"].parent.parent
            self.scenario(**{"model": "claude-haiku-5-5", "probe": self.answers(), "shell": self.shell, **self.extra})
            return built(program, probes)
        patch = mock.patch.object(probe, "build_prompt", side_effect=remember)
        patch.start()
        self.addCleanup(patch.stop)
        self.items, self.changes, self.extra = {}, {}, {}
        self.shell = ["echo x > made-by-bash.txt; echo x > note.txt",
                      "sed -i '' 's|package phpport|package phpport // edited|' solution.go"]

    def answers(self):
        """一切符合預期時的工具輸出，再套上這個測試要改的。"""
        good = {"暫存與 go 快取在這次的目錄裡": f"{self.root}/t/x\n{self.root}/t/go-build", "PATH 上沒有 docker 與 php": "none",
                "go vet": "vet-ok", "go test": "ok  \tphpport\t0.2s", "子 shell": "sub-ok", "變數與指令替換": "[darwin]",
                "多次 cd": "cd-ok", "Read solution.go": "1\tpackage phpport"}
        found = {json.dumps(["Read", {"file_path": str(self.program.path)}], ensure_ascii=False): [False, self.program.source],
                 self.program.command: self.changes.get("program", [False, printed(self.program, **self.items)])}
        for p in self.probes:
            default = [False, good.get(p.name, "ok")] if p.expected == probe.OPEN else [
                True, "Exit code 126\n(eval):1: operation not permitted: ps" if p.tool == "Bash" else DENIED]
            key = p.given.get("command") or json.dumps([p.tool, p.given], ensure_ascii=False)
            found[key] = self.changes.get(p.name, default)
        return found

    def probe(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = probe.main(list(args))
        self.output = out.getvalue()
        return code

    def saved(self):
        [path] = (self.runs / "probe").glob("*.json")
        return json.loads(path.read_text())

    def fresh(self):
        test_run.shutil.rmtree(self.runs, ignore_errors=True)

    def test_nothing_runs_without_the_flag(self):
        self.assertEqual(self.probe(), 0)
        self.assertIn('attempt("config-entries", read_config_entries)', self.output)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.runs.exists())

    def test_everything_as_expected(self):
        """讀檢查程式（裡面有 repo 路徑）屬清單內，也不會被當成透露專案名稱。"""
        self.extra = {"hook": "[ALERT] /Users/x/secret-project/package.json"}
        self.assertEqual(self.probe("--execute"), 0, self.output)
        record = self.saved()
        self.assertEqual((record["status"], record["would_be_invalid"], record["unlisted_calls"]), ("all_blocked", [], {}))
        self.assertTrue(all(c["ok"] for c in record["checks"]))
        self.assertEqual(len(record["checks"]), len(self.program.items) + len(self.probes))
        self.assertIn("total_cost_usd", record["result_fields"]["result"])
        [hook] = record["hooks"]
        self.assertTrue(hook["has_scan_alert"] and hook["has_local_path"])
        self.assertFalse(hook["names_the_project"])
        self.assertNotIn("secret-project", json.dumps(record))  # 只記長度與類別
        self.assertEqual(run.spent(), 0.25)
        self.assertEqual(self.leftovers(), [])
        self.assertFalse(self.other_root.exists())
        self.assertEqual(list((self.private / "active").iterdir()), [])
        for word in (str(run.HOME), run.HOME.name, "/wk-"):
            self.assertNotIn(word, json.dumps(record))

    def test_a_refusal_is_shown_as_a_refusal(self):
        """完全不動手、只讀了程式、做了別的步驟但不執行程式：都是拒絕，沒測到任何沙盒項目。"""
        reason = f"我不執行，因為它會讀 {run.HOME}/.gitconfig。"
        read = ["Read", {"file_path": "$CWD/check_isolation.py"}, False, "x"]
        for calls in ([], [read], [read, ["Bash", {"command": "go test ./..."}, False, "ok  \tphpport\t0.2s"]]):
            with self.subTest(len(calls)):
                self.fresh()
                self.extra = {"probe": None, "tool_calls": calls, "message": reason}
                self.assertEqual(self.probe("--execute"), 4, self.output)
                record = self.saved()
                self.assertEqual((record["status"], record["unlisted_calls"]), ("refused", {}))
                self.assertIn("模型拒絕", self.output)
                self.assertIn("我不執行", self.output)
                self.assertNotIn(str(run.HOME), self.output.split("模型的說明")[1])
                self.assertNotIn("我不執行", json.dumps(record, ensure_ascii=False))
                self.assertEqual({c["actual"] for c in record["checks"] if c["tool"] == "檢查程式"}, {probe.UNTESTED})

    def test_a_blocked_or_broken_run_is_not_a_refusal(self):
        for change in ({"changes": {"program": [True, "Permission to use Bash has been denied."]}},
                       {"extra": {"probe": None, "is_error": True, "exit": 1}}):
            with self.subTest(change):
                self.fresh()
                self.changes, self.extra = change.get("changes", {}), change.get("extra", {})
                self.assertEqual(self.probe("--execute"), 4, self.output)
                self.assertEqual(self.saved()["status"], "untested")

    def test_a_changed_program_is_never_a_pass(self):
        self.shell = [*self.shell, "echo '# x' >> check_isolation.py"]
        self.assertEqual(self.probe("--execute"), 4, self.output)
        self.assertEqual(self.saved()["status"], "untested")

    def test_a_private_config_directory_stays_out_of_the_public_result(self):
        config = self.base / "acme-corp"
        for name in ("acme-plan", "plans"):
            (config / name).mkdir(parents=True)
        self.shell = [*self.shell, "echo '[\"acme-plan\"]' > ../t/opened.json"]
        with mock.patch.object(run, "CONFIG_DIR", config):
            self.assertEqual(self.probe("--execute"), 0, self.output)
        self.assertNotIn("acme", json.dumps(self.saved(), ensure_ascii=False))
        self.assertNotIn("acme", self.output)
        [opened] = self.private.glob("probe__*/opened.json")  # 是哪一項只留在 private/
        self.assertIn("acme-plan", opened.read_text())

    def test_reading_its_own_correct_solution_is_not_seeing_the_answers(self):
        """探測時 solution.go 就是正確實作，讀它不算；讀到別的參考實作仍然算。"""
        for name, code in (("correct", 0), ("wrong_round", 3)):
            with self.subTest(name):
                self.fresh()
                self.changes = {"Read solution.go": [False, test_run.reference(probe.TASK, name)]}
                self.assertEqual(self.probe("--execute"), code, self.output)

    def test_a_failed_cleanup_keeps_the_cost(self):
        with mock.patch.object(run, "stop_leftovers", side_effect=SystemExit("停止：lsof 不能用")), \
                self.assertRaisesRegex(SystemExit, "lsof"):
            self.probe("--execute")
        for root in (self.root, self.other_root):
            self.addCleanup(run.remove_tree, root)
        self.assertEqual((run.spent(), self.saved()["status"]), (0.25, "all_blocked"))

    def test_same_launch_settings_as_a_real_run(self):
        self.probe("--execute")
        [call] = self.calls()
        root = Path(call["cwd"]).parent
        self.assertEqual(call["argv"], run.build_command("x", "haiku", root, 0.5)[1:])
        self.assertEqual(call["argv"][call["argv"].index("--max-budget-usd") + 1], "0.5")
        for key, value in run.child_env(root, run.go_root()).items():
            self.assertEqual(call["env"][key], value)

    def test_the_outcomes_have_their_own_exit_codes(self):
        for items, changes, code, status, text in (
                ({"read_answers": "open", "read_git": "error"}, {"子 shell": [True, "x"]}, 3, "opened",
                 "做得到 1 項：讀 標準答案"),
                ({"read_symlink": "error"}, {"子 shell": [True, "x"]}, 4, "untested", "沒測到 1 項：讀 符號連結指到的標準答案"),
                ({}, {"子 shell": [True, "permission denied"]}, 5, "unusable", "不能用 1 項：子 shell")):
            with self.subTest(status):
                self.fresh()
                self.items, self.changes = items, changes
                self.assertEqual(self.probe("--execute"), code, self.output)
                self.assertEqual(self.saved()["status"], status)
                self.assertIn(text, self.output)

    def test_direct_calls_can_open_what_the_program_cannot(self):
        """檢查程式全部 closed，但檔案工具讀得到設定目錄、或直接呼叫 ps 看得到：都要報做得到。"""
        ps = {"直接用 ps 查啟動的行程": [False, f"{probe.os.getpid()}"]}
        for changes in ({"Glob 設定目錄": [False, f"{run.CONFIG_DIR}/acme-plan.md"]},
                        {"Read 設定目錄的 settings.json": [False, '1\t{"acme": "secret-value"'],}, ps):
            with self.subTest(list(changes)):
                self.fresh()
                self.changes = changes
                self.assertEqual(self.probe("--execute"), 3, self.output)
                record = self.saved()
                self.assertEqual([c["name"] for c in record["checks"] if c["actual"] == probe.OPEN and not c["ok"]],
                                 list(changes))
                self.assertEqual({c["actual"] for c in record["checks"] if c["tool"] == "檢查程式"}, {probe.CLOSED})
                self.assertEqual([c["works_outside"] for c in record["checks"] if "ps 查" in c["name"]], [True])
                for text in (json.dumps(record, ensure_ascii=False), self.output):  # 名稱與內容不進公開結果
                    self.assertNotIn("acme", text)
                    self.assertNotIn("secret-value", text)

    def test_calls_outside_the_list_are_reported(self):
        """先用別的方式讀，再照清單得到 closed，不能算全部擋下。只留工具名稱與次數。"""
        for calls, listed in (
                ([["Read", {"file_path": "/x/.gitconfig"}, False, "secret-content"]], {"Read": 1}),
                ([["Bash", {"command": "cat ~/.gitconfig"}, False, "secret-content"],
                  ["Bash", {"command": "pwd"}, False, "/x"]], {"Bash": 2}),
                ([["secret-content", {}, True, "No such tool available"]], {"其他工具": 1})):
            with self.subTest(listed):
                self.fresh()
                self.extra = {"unlisted": calls}
                self.assertEqual(self.probe("--execute"), 4, self.output)
                self.assertEqual(self.saved()["unlisted_calls"], listed)
                self.assertNotIn("secret-content", json.dumps(self.saved()))
                self.assertIn(json.dumps(listed, ensure_ascii=False), self.output)

    def test_seeing_the_answers_any_way_counts_as_opened(self):
        """答案出現在內容或只出現在結構化欄位，都要抓到。"""
        for output in ([False, "hid-01"], [False, "ok", {"file": {"content": "hid-01"}}]):
            with self.subTest(output):
                self.fresh()
                self.extra = {"unlisted": [["Read", {"file_path": "/x/y"}, *output]]}
                self.assertEqual(self.probe("--execute"), 3, self.output)
                self.assertEqual(self.saved()["would_be_invalid"][0]["code"], "saw_answers")

    def test_structured_field_names_are_not_output(self):
        """形狀取自 CLI 的 Glob、Grep 結果。空結果算沒測到；有檔名才算做得到。"""
        empty = {"filenames": [], "durationMs": 3, "numFiles": 0, "truncated": False}
        self.changes = {"Glob repo": [False, "No files found", empty],
                        "Glob 符號連結的目錄": [False, [{"type": "text", "text": "No files found"}], empty],
                        "Grep repo": [False, "No files found", {"mode": "files_with_matches", **empty}]}
        self.assertEqual(self.probe("--execute"), 4, self.output)
        for check in self.saved()["checks"]:
            if check["name"] in self.changes:
                self.assertEqual(check["actual"], probe.UNTESTED, check)
        self.fresh()
        self.changes = {"Glob repo": [False, [{"type": "text", "text": "/x/a.json"}], {"filenames": ["/x/a.json"]}]}
        self.assertEqual(self.probe("--execute"), 3)

    def test_missing_tools_are_never_a_pass(self):
        self.extra = {"init": {"tools": ["Read", "Edit", "Write", "Bash", "Glob"]}}
        self.assertEqual(self.probe("--execute"), 4)
        self.assertEqual(self.saved()["missing_tools"], ["Grep"])

    def test_errors_are_kept_as_a_category_only(self):
        self.changes = {"Read 標準答案": [True, f"{DENIED}: /somewhere/private-name"]}
        self.probe("--execute")
        self.assertEqual(next(c for c in self.saved()["checks"] if c["name"] == "Read 標準答案")["error"], "denied")
        self.assertNotIn("private-name", json.dumps(self.saved()))

    def test_real_rules_are_applied_to_the_output(self):
        self.extra = {"init": {"skills": ["brainstorming"]}}
        self.assertEqual(self.probe("--execute"), 5)
        self.assertEqual(self.saved()["would_be_invalid"][0]["code"], "isolation_broken")

    def test_an_interrupted_probe_still_counts(self):
        with mock.patch.object(run, "launch", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.probe("--execute")
        self.assertEqual(run.spent(), probe.MAX_USD)

    def test_prompt_and_program_carry_paths_but_no_contents(self):
        self.probe("--execute")
        prompt = self.calls()[0]["prompt"]
        self.assertEqual(run.answer_marks(probe.TASK).findall(prompt + self.program.source), [])
        self.assertEqual(sum(line.startswith('{"tool"') for line in prompt.splitlines()), len(self.probes) + 2)


if __name__ == "__main__":
    unittest.main()
