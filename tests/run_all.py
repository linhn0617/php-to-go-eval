#!/usr/bin/env python3
"""把全部測試分給幾個行程同時跑。每個測試方法各自一個行程，內容和 unittest 逐一跑完全相同。

    python3 tests/run_all.py            # 4 個同時
    python3 tests/run_all.py --jobs 1   # 逐一
    python3 tests/run_all.py test_tasks test_grade   # 只跑這幾個檔案

測試之間沒有共用的可寫檔案：暫存目錄各自建立，容器用各自的 run id 分辨。
執行途中不要改 repo 的檔案，有些測試會比對前後的雜湊。
"""
import argparse
import concurrent.futures
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def names(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from names(item)
        else:
            yield item.id()


def run_one(name):
    start = time.monotonic()
    done = subprocess.run([sys.executable, "-m", "unittest", name], cwd=ROOT, capture_output=True, text=True)
    ran = "\nRan 1 test in" in done.stderr
    return name, done.returncode == 0 and ran, "skipped=" in done.stderr, time.monotonic() - start, done.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--jobs", type=int, default=4, choices=range(1, 5))
    files = [p.stem for p in sorted((ROOT / "tests").glob("test_*.py"))]
    parser.add_argument("files", nargs="*", metavar="測試檔", help="不寫就是全部：" + "、".join(files))
    options = parser.parse_args()
    if unknown := set(options.files) - set(files):
        parser.error(f"沒有這個測試檔：{'、'.join(sorted(unknown))}")
    jobs, modules = options.jobs, [f"tests.{name}" for name in options.files or files]
    tests = list(names(unittest.defaultTestLoader.loadTestsFromNames(modules)))
    start, failed, skipped, slowest = time.monotonic(), [], [], []
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for name, passed, skip, seconds, output in pool.map(run_one, tests):
            slowest.append((seconds, name))
            skipped += [name] if skip else []
            if not passed:
                failed.append(name)
                print(f"失敗 {name}\n{output}", flush=True)
    for seconds, name in sorted(slowest, reverse=True)[:5]:
        print(f"{seconds:6.1f} 秒  {name}")
    print(f"{len(tests)} 個測試，失敗 {len(failed)}，略過 {len(skipped)}，共 {time.monotonic() - start:.0f} 秒")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
