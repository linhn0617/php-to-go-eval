"""用和 run.py 同一份沙盒設定執行一般指令。和 CLI 實際規則的差異寫在 sandbox_check.py 開頭。"""
import os
import subprocess
import sys
import unittest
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

    def test_probe_commands_give_readable_answers(self):
        """probe.py 的 Bash 指令在重建的沙盒裡逐一執行，不經過模型：每一條都要有明確的結果，而且符合預期。"""
        root, other = run.new_root(), run.new_root()
        self.addCleanup(lambda: [run.remove_tree(d) for d in (root, other)])
        probe.prepare(root, other)
        env, work = run.child_env(root, run.go_root()), root / "work"
        rules = sandbox_check.profile(run.session_settings(root), work)
        probes = [p for p in probe.build_probes(root, other, "mark-test", os.getpid()) if p.tool == "Bash"]
        calls = []
        for p in probes:
            done = subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, "/bin/zsh", "-c", p.given["command"]], cwd=work,
                                  env=env, timeout=120, capture_output=True, text=True, stdin=subprocess.DEVNULL)
            calls.append(("Bash", p.given, done.returncode != 0, done.stdout + done.stderr))
        for check in probe.evaluate(probes, calls, probe.control(probes, root, env)):
            with self.subTest(check["name"]):
                self.assertTrue(check["ok"], check)
                self.assertIsNot(check["works_outside"], False)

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
