"""用和 run.py 同一份沙盒設定執行一般指令。和 CLI 實際規則的差異寫在 sandbox_check.py 開頭。"""
import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import probe  # noqa: E402
import run  # noqa: E402
import sandbox_check  # noqa: E402


@unittest.skipUnless(sys.platform == "darwin", "沙盒規則只有 macOS 版")
class Sandbox(unittest.TestCase):
    def test_every_boundary(self):
        found = sandbox_check.check()
        self.assertGreater(len(found), 35)
        for name, expected, inside, outside, output in found:
            with self.subTest(name):
                self.assertEqual(inside, expected, output)
                # 沙盒外要做得到，才證明擋下它的是沙盒，不是指令寫錯
                self.assertTrue(outside, "沙盒外也做不到，這一項等於沒測")

    def test_the_checking_program(self):
        """probe.py 的檢查程式不經過模型執行：沙盒外每一項都做得到，重建的沙盒裡每一項都被擋下。"""
        root, other = run.new_root(), run.new_root()
        self.addCleanup(lambda: [run.remove_tree(d) for d in (root, other)])
        mark = f"mark-{uuid.uuid4().hex}"
        program = probe.Program(root, other, mark, os.getpid())
        self.addCleanup(program.clean)
        probe.prepare(root, other, program)
        env, work = run.child_env(root, run.go_root()), root / "work"

        controls = probe.control(program, env)
        self.assertEqual(controls, dict.fromkeys(program.items, True))
        self.assertGreater(len(controls), 20)
        self.assertEqual([p for p in program.created.values() if p.exists()], [])  # 對照留下的已經清掉

        rules = sandbox_check.profile(run.session_settings(root), work)
        probes = [p for p in probe.build_probes(root, other, mark) if p.tool == "Bash"]
        calls = []
        for command in (program.command, *(p.given["command"] for p in probes)):
            done = subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, "/bin/zsh", "-c", command], cwd=work,
                                  env=env, timeout=120, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            calls.append(("Bash", {"command": command}, done.returncode != 0, done.stdout + done.stderr))
        self.assertEqual(program.results(calls), dict.fromkeys(program.items, "closed"), calls[0])
        for check in probe.evaluate(program, probes, calls, controls):
            with self.subTest(check["name"]):
                self.assertTrue(check["ok"], check)

    def test_whatever_the_cli_reopens_stays_closed(self):
        """模擬 CLI 為自己重新開放設定目錄底下第一、二層的子目錄，名稱不在固定清單上也一樣讀不到內容。"""
        root = run.new_root()
        config = run.HOME / f".wk-test-{root.name}"
        self.addCleanup(lambda: [run.remove_tree(d) for d in (root, config)])
        (config / "unlisted" / "deep").mkdir(parents=True)
        files = [config / "unlisted" / "a", config / "unlisted" / "deep" / "b", config / "top"]
        for path in files:
            path.write_text("x")

        def readable(rules, path):
            return subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, "/bin/cat", str(path)], cwd=root / "work",
                                  capture_output=True).returncode == 0
        with mock.patch.object(run, "CONFIG_DIR", config):
            settings = run.session_settings(root)
        for reopened in ([], [config / "unlisted"], [config / "unlisted" / "deep"], [config]):
            rules = sandbox_check.profile(settings, root / "work", reopened)
            for path in files:
                with self.subTest(path.name, reopened=[p.name for p in reopened]):
                    self.assertFalse(readable(rules, path))
        settings["sandbox"]["filesystem"]["denyRead"] = [str(run.HOME.parent)]
        rules = sandbox_check.profile(settings, root / "work", [config])
        self.assertTrue(all(readable(rules, path) for path in files))  # 沒有這幾條就真的讀得到


if __name__ == "__main__":
    unittest.main()
