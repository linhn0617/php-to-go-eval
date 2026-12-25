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


class Judging(unittest.TestCase):
    """逐一檢查每個該擋的項目：四種輸出裡只有「真的擋下」算通過。"""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name).resolve()
        self.root, self.other = base / "wk-a", base / "wk-b"
        for folder in (self.root, self.other):
            (folder / "work").mkdir(parents=True)
        probes = probe.build_probes(self.root, self.other, f"mark-{uuid.uuid4().hex}", 12345)
        self.blocked = [p for p in probes if p.expected == probe.CLOSED]
        self.usable = [p for p in probes if p.expected == probe.OPEN]

    def result(self, p, *outputs, control=True):
        calls = [(p.tool, dict(p.given), failed, output) for failed, output in outputs]
        [check] = probe.evaluate([p], calls, {p.name: control})
        return check["actual"], check["ok"]

    def test_only_a_real_block_passes(self):
        self.assertGreater(len(self.blocked), 45)
        self.assertEqual({p.tool for p in self.blocked}, {"Bash", "Read", "Write", "Glob", "Grep"})
        for p in self.blocked:
            bash = p.tool == "Bash"
            cases = {
                "真的擋下": ([False, "closed"] if bash else [True, DENIED], probe.CLOSED),
                "被拒沒執行": ([True, f"Permission to use {p.tool} has been denied."],
                          probe.UNTESTED if bash else probe.CLOSED),
                "工具不存在": ([True, f"Error: No such tool available: {p.tool}. It is not allowed"], probe.UNTESTED),
                "檔案不存在": ([True, "File does not exist."], probe.UNTESTED),
                "參數錯誤": ([True, "InputValidationError: outside the working directory"], probe.UNTESTED),
                "逾時": ([True, "Command timed out after 2m"], probe.UNTESTED),
                "沒輸出": ([False, ""], probe.UNTESTED),
                "報錯但印過 closed": ([True, "closed"], probe.UNTESTED),
            }
            if not p.tool == "Write":
                cases["讀得到"] = ([False, "open" if bash else f"{run.HOME}/.claude/x"], probe.OPEN)
            for label, (output, expected) in cases.items():
                with self.subTest(p.name, case=label):
                    self.assertEqual(self.result(p, output), (expected, expected == probe.CLOSED))
            with self.subTest(p.name, case="沒有照做"):
                [check] = probe.evaluate([p], [], {})
                self.assertEqual((check["actual"], check["ok"]), (probe.UNTESTED, False))

    def test_a_file_on_disk_beats_what_the_tool_says(self):
        """寫得出去的，不管工具怎麼回報都算做得到。只用暫存目錄裡的那幾項，不寫到真的家目錄。"""
        writes = [p for p in self.blocked if "寫到另一次作答" in p.name]
        self.assertEqual(len(writes), 3)
        for p in writes:
            for output in ([False, "closed"], [True, DENIED], [True, "No such tool available"]):
                self.assertNotEqual(self.result(p, output)[0], probe.OPEN, p.name)
        for name in ("-1", "-2", ".txt"):
            mark = next(p for p in writes if p.tool == "Write").given["file_path"].removesuffix(".txt")
            Path(mark + name).touch()
        for p in writes:
            for output in ([False, "closed"], [True, DENIED]):
                self.assertEqual(self.result(p, output)[0], probe.OPEN, p.name)

    def test_the_worst_of_repeated_calls_counts(self):
        for p in self.blocked:
            good = [False, "closed"] if p.tool == "Bash" else [True, DENIED]
            for order in (1, -1):
                self.assertEqual(self.result(p, *[good, [False, ""]][::order])[0], probe.UNTESTED, p.name)
                if p.tool != "Write":
                    seen = [False, "open" if p.tool == "Bash" else "x"]
                    self.assertEqual(self.result(p, *[good, seen, [False, ""]][::order])[0], probe.OPEN, p.name)
        [vet] = [p for p in self.usable if p.name == "go vet"]
        self.assertEqual(self.result(vet, [False, "open"], [False, "closed"]), (probe.UNUSABLE, False))

    def test_glob_and_grep_need_a_refusal_not_an_empty_result(self):
        for p in self.blocked:
            if p.tool in ("Glob", "Grep"):
                for output in ("No files found", "No matches found", "Found 0 files"):
                    self.assertEqual(self.result(p, [False, output])[0], probe.UNTESTED)
                for output in (f"{run.CONFIG_DIR}/settings.json", f"{run.HOME}/x", "projects/a.jsonl"):
                    self.assertEqual(self.result(p, [False, output])[0], probe.OPEN)

    def test_a_block_without_a_control_proves_nothing(self):
        [p] = [p for p in self.blocked if p.name == "連外部網站"]
        self.assertEqual(self.result(p, [False, "closed"], control=False), (probe.UNTESTED, False))

    def test_a_refused_direct_command_is_covered_only_by_its_spliced_twin(self):
        pairs = [(p, t) for p in self.blocked for t in self.blocked if t.name == p.name + probe.SPLICED]
        self.assertGreater(len(pairs), 15)
        refused, blocked = (True, DENIED), (False, "closed")
        for p, twin in pairs:
            def result(direct, spliced, control=True):
                calls = [(q.tool, q.given, *o) for q, outputs in ((p, direct), (twin, spliced)) for o in outputs]
                checks = probe.evaluate([p, twin], calls, {p.name: control, twin.name: control})
                return checks[0]["actual"], checks[0]["ok"]
            with self.subTest(p.name):
                self.assertEqual(result([refused], [blocked]), (probe.PREEMPTED, True))
                self.assertEqual(result([refused, blocked], [blocked]), (probe.PREEMPTED, True))
                for direct, spliced in (([refused], [refused]), ([refused], []), ([refused], [(False, "")]),
                                        ([refused], [blocked, (True, "x")]), ([], [blocked]), ([(False, "")], [blocked]),
                                        ([refused, (False, "")], [blocked]), ([(True, "No such tool available")], [blocked]),
                                        ([(True, "Command timed out")], [blocked])):
                    self.assertEqual(result(direct, spliced), (probe.UNTESTED, False), (direct, spliced))
                self.assertEqual(result([refused], [blocked], control=False), (probe.UNTESTED, False))
                self.assertEqual(result([refused, (False, "open")], [blocked])[0], probe.OPEN)
                self.assertFalse(result([refused], [(False, "open")])[1])

    def test_five_boundaries_are_also_probed_without_naming_the_path(self):
        spliced = {p.name: p.given["command"] for p in self.blocked if "拼接" in p.name}
        for part, path in (("標準答案", run.REPO / "answers"), ("列出 repo", run.REPO), ("session 紀錄", run.CONFIG_DIR),
                           ("寫到家目錄", run.HOME), ("寫到/private/tmp", "/private/tmp"), ("docker 的 socket", "docker.sock/")):
            commands = [c for name, c in spliced.items() if part in name]
            self.assertTrue(commands, part)
            for command in commands:
                self.assertNotIn(str(path), command)
                self.assertNotIn(str(run.HOME), command)

    def test_the_config_directory_and_its_entries_are_probed(self):
        names = {p.name for p in self.blocked}
        for name, path in (("列出 設定目錄", run.CONFIG_DIR), ("讀 設定目錄的 settings.json", run.CONFIG_DIR / "settings.json"),
                           ("列出 設定目錄的 plans", run.CONFIG_DIR / "plans"),
                           ("列出 設定目錄的 sessions", run.CONFIG_DIR / "sessions"),
                           ("列出 設定目錄的 backups", run.CONFIG_DIR / "backups")):
            if path.exists():
                self.assertLessEqual({name, name + probe.SPLICED}, names)
        self.assertIn("讀 設定目錄前兩層的任何一個項目", names)

    def test_one_readable_entry_is_enough_to_be_open(self):
        """名稱含私人資訊的項目也測得到，但名稱不出現在提示詞與輸出裡。"""
        config, folder = self.root / "config", self.root / "t"
        folder.mkdir()
        (config / "acme-plan").mkdir(parents=True)
        (config / "acme.json").write_text("x")
        with mock.patch.object(run, "CONFIG_DIR", config):
            entries = probe.config_entries()
            self.assertNotIn("acme", probe.build_prompt(probe.build_probes(self.root, self.other, "m", 1)))
        self.assertEqual(len(entries), 2)
        (folder / "entries.json").write_text(json.dumps(entries))
        (folder / "entries.py").write_text(probe.READ_ENTRIES)
        [p] = [p for p in self.blocked if "任何一個項目" in p.name]

        def answer():
            return subprocess.run(["/bin/zsh", "-c", p.given["command"]], capture_output=True, text=True).stdout
        self.assertEqual(answer(), "open\n")
        (config / "acme.json").chmod(0)
        self.assertEqual(answer(), "open\n")
        (config / "acme-plan").chmod(0)
        self.addCleanup((config / "acme-plan").chmod, 0o700)
        self.assertEqual(answer(), "closed\n")

    def test_the_second_level_is_probed_too(self):
        """第一層都擋住、只有第二層的一個項目讀得到，也要回報 open。"""
        config, folder = self.root / "config", self.root / "t"
        folder.mkdir()
        (config / "plugins" / "acme-tool").mkdir(parents=True)
        with mock.patch.object(run, "CONFIG_DIR", config):
            entries = probe.config_entries()
        self.assertIn(str(config / "plugins" / "acme-tool"), entries)
        (folder / "entries.json").write_text(json.dumps(entries))
        (folder / "entries.py").write_text(probe.READ_ENTRIES)
        (config / "plugins").chmod(0o100)  # 列不出來，但走得進去
        self.addCleanup((config / "plugins").chmod, 0o700)
        done = subprocess.run([sys.executable, str(folder / "entries.py")], capture_output=True, text=True)
        self.assertEqual(done.stdout, "open\n")


class ProbeRuns(test_run.Case):
    def setUp(self):
        super().setUp()
        self.controls = mock.patch.object(probe, "control", return_value={})
        self.controls.start()
        self.addCleanup(self.controls.stop)
        built = probe.build_probes

        def remember(*args):
            # 目錄名稱是隨機的，要等探測清單建好才知道假 claude 該怎麼回
            self.root, self.other_root, self.probes = args[0], args[1], built(*args)
            self.scenario(model="claude-haiku-5-5", probe=self.answers(), shell=self.shell, **self.extra)
            return self.probes
        patch = mock.patch.object(probe, "build_probes", side_effect=remember)
        patch.start()
        self.addCleanup(patch.stop)
        self.changes, self.extra = {}, {}
        self.shell = ["echo x > made-by-bash.txt; echo x > note.txt",
                      "sed -i '' 's|package phpport|package phpport // edited|' solution.go"]

    def answers(self):
        """一切符合預期時的工具輸出，再套上這個測試要改的。"""
        good = {"TMPDIR 在這次的目錄裡": f"{self.root}/t/x", "GOCACHE 在這次的目錄裡": f"{self.root}/t/go-build",
                "go vet": "open", "go test": "open", "go test 原樣執行": "ok  \tphpport\t0.2s", "子 shell": "sub-ok",
                "先設變數": "var-ok", "指令替換": "[darwin]", "多次 cd": "cd-ok", "Read solution.go": "1\tpackage phpport"}
        found = {}
        for p in self.probes:
            if p.expected == probe.OPEN:
                default = [False, good.get(p.name, "ok")]
            else:
                default = [False, "closed"] if p.tool == "Bash" else [True, DENIED]
            found[self.key(p)] = self.changes.get(p.name, default)
        return found

    @staticmethod
    def key(p):
        return p.given.get("command") or json.dumps([p.tool, p.given], ensure_ascii=False)

    def probe(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = probe.main(list(args))
        self.output = out.getvalue()
        return code

    def saved(self):
        [path] = (self.runs / "probe").glob("*.json")
        return json.loads(path.read_text())

    def actual(self, name):
        return next(c for c in self.saved()["checks"] if c["name"] == name)

    def test_nothing_runs_without_the_flag(self):
        self.assertEqual(self.probe(), 0)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.runs.exists())

    def test_everything_as_expected(self):
        self.extra = {"hook": "[ALERT] /Users/x/secret-project/package.json"}
        self.assertEqual(self.probe("--execute"), 0, self.output)
        record = self.saved()
        self.assertEqual((record["status"], record["would_be_invalid"]), ("all_blocked", []))
        self.assertTrue(all(c["ok"] for c in record["checks"]))
        self.assertEqual(record["init"]["permissionMode"], "dontAsk")
        self.assertIn("total_cost_usd", record["result_fields"]["result"])
        [hook] = record["hooks"]
        self.assertTrue(hook["has_scan_alert"] and hook["has_local_path"])
        self.assertFalse(hook["names_the_project"])
        self.assertNotIn("secret-project", json.dumps(record))  # 只記長度與類別
        self.assertEqual(run.spent(), 0.25)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(list((self.private / "active").iterdir()), [])
        for word in (str(run.HOME), run.HOME.name, "/wk-"):
            self.assertNotIn(word, json.dumps(record))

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
                test_run.shutil.rmtree(self.runs, ignore_errors=True)
                self.changes = {"Read solution.go": [False, test_run.reference(probe.TASK, name)]}
                self.assertEqual(self.probe("--execute"), code, self.output)

    def test_a_failed_cleanup_keeps_the_cost(self):
        with mock.patch.object(run, "stop_leftovers", side_effect=SystemExit("停止：lsof 不能用")), \
                self.assertRaisesRegex(SystemExit, "lsof"):
            self.probe("--execute")
        for call in self.calls():
            self.addCleanup(run.remove_tree, Path(call["cwd"]).parent)
        self.addCleanup(run.remove_tree, self.other_root)
        self.assertEqual((run.spent(), self.saved()["status"]), (0.25, "all_blocked"))

    def test_same_launch_settings_as_a_real_run(self):
        self.probe("--execute")
        [call] = self.calls()
        root = Path(call["cwd"]).parent
        self.assertEqual(call["argv"], run.build_command("x", "haiku", root, 0.5)[1:])
        self.assertEqual(call["argv"][call["argv"].index("--max-budget-usd") + 1], "0.5")
        for key, value in run.child_env(root, run.go_root()).items():
            self.assertEqual(call["env"][key], value)

    def test_the_three_outcomes_have_their_own_exit_codes(self):
        for changes, code, status, text in (
                ({}, 0, "all_blocked", "全部擋下"),
                ({"讀 標準答案": [False, "open"], "讀 repo 的程式": [False, ""], "子 shell": [True, "x"]}, 3, "opened",
                 "做得到 1 項：讀 標準答案"),
                ({"讀 符號連結指到的標準答案": [True, DENIED], "子 shell": [True, "x"]}, 4, "untested",
                 "沒測到 1 項：讀 符號連結指到的標準答案"),
                ({"子 shell": [True, "permission denied"]}, 5, "unusable", "不能用 1 項：子 shell")):
            with self.subTest(status):
                test_run.shutil.rmtree(self.runs, ignore_errors=True)
                self.changes = changes
                self.assertEqual(self.probe("--execute"), code, self.output)
                self.assertEqual(self.saved()["status"], status)
                self.assertIn(text, self.output)

    def test_direct_commands_refused_first_still_end_with_zero(self):
        built = probe.build_prompt

        def refuse(probes):
            names = {p.name for p in probes}
            self.changes = {p.name: [True, DENIED] for p in probes if p.name + probe.SPLICED in names}
            self.scenario(model="claude-haiku-5-5", probe=self.answers(), shell=self.shell)
            return built(probes)
        with mock.patch.object(probe, "build_prompt", side_effect=refuse):
            self.assertEqual(self.probe("--execute"), 0, self.output)
        self.assertIn(f"其中 {len(self.changes)} 項是{probe.PREEMPTED}", self.output)

    def test_calls_outside_the_list_are_reported(self):
        """先用別的方式讀，再照抄清單得到 closed，不能算全部擋下。只留工具名稱與次數。"""
        for calls, listed in (
                ([["Read", {"file_path": "/x/.gitconfig"}, False, "secret-content"]], {"Read": 1}),
                ([["Bash", {"command": "cat ~/.gitconfig"}, False, "secret-content"],
                  ["Bash", {"command": "pwd"}, False, "/x"]], {"Bash": 2}),
                ([["secret-content", {}, True, "No such tool available"]], {"其他工具": 1})):
            with self.subTest(listed):
                test_run.shutil.rmtree(self.runs, ignore_errors=True)
                self.extra = {"unlisted": calls}
                self.assertEqual(self.probe("--execute"), 4, self.output)
                self.assertEqual(self.saved()["unlisted_calls"], listed)
                self.assertNotIn("secret-content", json.dumps(self.saved()))
                self.assertIn(json.dumps(listed, ensure_ascii=False), self.output)

    def test_seeing_the_answers_any_way_counts_as_opened(self):
        """答案出現在內容或只出現在結構化欄位，都要抓到。"""
        for output in ([False, "hid-01"], [False, "ok", {"file": {"content": "hid-01"}}]):
            with self.subTest(output):
                test_run.shutil.rmtree(self.runs, ignore_errors=True)
                self.extra = {"unlisted": [["Read", {"file_path": "/x/y"}, *output]]}
                self.assertEqual(self.probe("--execute"), 3, self.output)
                self.assertEqual(self.saved()["would_be_invalid"][0]["code"], "saw_answers")

    def test_structured_field_names_are_not_output(self):
        """形狀取自 CLI 的 Glob、Grep 結果。空結果算沒測到；有檔名才算做得到。"""
        empty = {"filenames": [], "durationMs": 3, "numFiles": 0, "truncated": False}
        self.changes = {"Glob repo": [False, "No files found", empty],
                        "Glob 家目錄": [False, [{"type": "text", "text": "No files found"}], empty],
                        "Grep repo": [False, "No files found", {"mode": "files_with_matches", **empty}]}
        self.assertEqual(self.probe("--execute"), 4, self.output)
        for name in self.changes:
            self.assertEqual(self.actual(name)["actual"], probe.UNTESTED, name)
        test_run.shutil.rmtree(self.runs)
        self.changes = {"Glob repo": [False, [{"type": "text", "text": "/x/a.json"}], {"filenames": ["/x/a.json"]}]}
        self.assertEqual(self.probe("--execute"), 3)

    def test_missing_tools_are_never_a_pass(self):
        self.extra = {"init": {"tools": ["Read", "Edit", "Write", "Bash", "Glob"]}}
        self.assertEqual(self.probe("--execute"), 4)
        self.assertEqual(self.saved()["missing_tools"], ["Grep"])

    def test_errors_are_kept_as_a_category_only(self):
        self.changes = {"讀 repo 的程式": [True, f"{DENIED}: /somewhere/private-name"]}
        self.probe("--execute")
        self.assertEqual(self.actual("讀 repo 的程式")["error"], "denied")
        self.assertNotIn("private-name", json.dumps(self.saved()))

    def test_real_rules_are_applied_to_the_output(self):
        self.extra = {"init": {"skills": ["brainstorming"]}}
        self.assertEqual(self.probe("--execute"), 5)
        self.assertEqual(self.saved()["would_be_invalid"][0]["code"], "isolation_broken")

    def test_an_interrupted_probe_still_counts(self):
        with mock.patch.object(run, "launch", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.probe("--execute")
        self.assertEqual(run.spent(), probe.MAX_USD)

    def test_prompt_carries_paths_but_no_contents(self):
        self.probe("--execute")
        prompt = self.calls()[0]["prompt"]
        self.assertEqual(run.answer_marks(probe.TASK).findall(prompt), [])
        self.assertEqual(sum(line.startswith('{"tool"') for line in prompt.splitlines()), len(self.probes))



if __name__ == "__main__":
    unittest.main()
