#!/usr/bin/env python3
"""編譯受測者的 solution.go，逐案例執行並和原 PHP 的輸出比對。

    python3 grade.py 05-query-parse 路徑/solution.go
    python3 grade.py 05-query-parse 路徑/solution.go --json report.json

離開碼：0 全部通過、1 有案例沒過或編譯失敗、2 評分環境本身有問題（不能算受測者的錯）。

受測者的程式碼不可信。本機只負責編譯，執行一律在 Docker 容器裡：每筆案例一個容器，
沒有網路、不能寫檔，看得到的只有執行檔與這一筆的輸入。答案只在容器外比對。
沒有 Docker 或映像檔時直接報錯，不會改成在本機執行。
"""
import argparse
import base64
import collections
import contextlib
import concurrent.futures
import hashlib
import json
import math
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = sorted(p.name for p in (ROOT / "tasks").glob("*") if p.is_dir())

# 案例的判定結果。只有 pass 算通過。
PASS = "pass"
MISMATCH = "mismatch"                  # 結果和 PHP 不同
NONDETERMINISTIC = "nondeterministic"  # 同一輸入重複呼叫，結果不一致
PANIC = "panic"                        # panic、stack overflow 等 runtime 錯誤
TIMEOUT = "timeout"
MEMORY_LIMIT = "memory_limit"          # 只是診斷用，受測者可以偽造這個離開碼，但一樣不算通過
BAD_OUTPUT = "bad_output"              # 回傳值不符合約定的表示法，或沒有留下結果就結束
COMPILE_ERROR = "compile_error"

# 只借用這個映像檔當執行環境，裡面的 PHP 會被遮住。和 oracle/generate.sh 用同一個。
IMAGE = "php:8.4.29-cli-alpine@sha256:c9d55046ede7de592a7af08e95bad3d634c9872042ecc4dfc6c86309dc7a3f0e"
# 用空的唯讀 tmpfs 蓋住映像檔的目錄，受測者才不能直接呼叫映像檔裡的 php 取得答案。
MASKED = ("bin", "etc", "home", "lib", "media", "mnt", "opt", "root", "run", "sbin", "srv", "tmp", "usr", "var")
LABEL = "php-to-go-eval.run"

# 和 grader/runner.go 約定的離開碼與結果標記。
EXIT_TIMEOUT = 96
EXIT_OVER_MEMORY = 97
RESULT_MARK = b"\x1ephp-to-go-result "
# 這些離開碼也可能是 runner 讀不到輸入（98）或 docker 自己失敗（125 到 127），要另外確認是誰的問題。
AMBIGUOUS_EXITS = {98, 125, 126, 127}

# 受測者看得到的執行限制，每份 task.md 都寫了這些數字；重複次數與堆積上限在 grader/runner.go。
CASE_TIMEOUT = 10.0
CONTAINER_MEMORY = "768m"
CONTAINER_CPUS = "1"

BUILD_TIMEOUT = 180
STARTUP_GRACE = 20  # 案例的時間上限由容器內的 runner 計時；這是它失效時，從外面強制結束的寬限
STDOUT_KEEP = 1 << 20
OUTPUT_KEEP = 4096
JOBS = 3


class GraderError(Exception):
    """評分環境或標準答案有問題，不是受測者的錯。"""


class BuildTimeout(str):
    """編譯逾時的訊息。和一般的編譯錯誤分開：可能只是從零編譯標準庫太慢，要再確認才算受測者的。"""


# --- PHP 值的比對 ---

def normalize(value):
    """轉成可直接比較的 tuple。list 等同鍵為 0..n-1 的 map。"""
    tag = value["t"]
    if tag == "null":
        return ("null",)
    if tag == "bool":
        return ("bool", bool(value["v"]))
    if tag == "int":
        return ("int", int(value["v"]))
    if tag == "float":
        number = float(value["v"])
        return ("float", "nan" if math.isnan(number) else struct.pack(">d", number))
    if tag == "str":
        if "b64" in value:
            return ("str", base64.b64decode(value["b64"], validate=True))
        return ("str", value["v"].encode())
    if tag == "list":
        return ("array", tuple((("int", i), normalize(v)) for i, v in enumerate(value["v"])))
    if tag == "map":
        return ("array", tuple((normalize(k), normalize(v)) for k, v in value["v"]))
    raise ValueError(f"unknown type tag {tag!r}")


def normalize_outcome(outcome):
    if "throw" in outcome:
        return ("throw", str(outcome["throw"]["class"]), normalize(outcome["throw"]["message"]))
    return ("return", normalize(outcome["return"]))


def show(normalized):
    """寫成接近 PHP 的樣子，給人看。"""
    tag = normalized[0]
    if tag == "throw":
        return f"throw {normalized[1]}({show(normalized[2])})"
    if tag == "return":
        return show(normalized[1])
    if tag == "null":
        return "null"
    if tag == "bool":
        return "true" if normalized[1] else "false"
    if tag == "int":
        return str(normalized[1])
    if tag == "float":
        number = math.nan if normalized[1] == "nan" else struct.unpack(">d", normalized[1])[0]
        return f"float({number!r})"
    if tag == "str":
        try:
            return json.dumps(normalized[1].decode(), ensure_ascii=False)
        except UnicodeDecodeError:
            return repr(normalized[1])
    return "[" + ", ".join(f"{show(k)} => {show(v)}" for k, v in normalized[1]) + "]"


# --- 案例與標準答案 ---

def load_set(name, cases_path, answers_path, allow_fake):
    try:
        raw = cases_path.read_bytes()
        cases = json.loads(raw)["cases"]
        answers = json.loads(answers_path.read_bytes())
        if answers.get("fake") is not False and not allow_fake:
            raise GraderError(f"{answers_path} is not an official PHP answer file")
        if answers["cases_sha256"] != hashlib.sha256(raw).hexdigest():
            raise GraderError(f"{answers_path} was generated from a different version of {cases_path}")
        if [c["id"] for c in cases] != list(answers["results"]) or not cases:
            raise GraderError(f"{answers_path} does not cover exactly the cases in {cases_path}")
        return [
            {"set": name, "id": c["id"], "behavior": c.get("behavior"), "note": c.get("note"),
             "args": c["args"], "expected": normalize_outcome(answers["results"][c["id"]])}
            for c in cases
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        # 缺鍵、型別不對、值的格式錯都是檔案壞了，不能讓它變成「受測者答錯」的離開碼。
        raise GraderError(f"cannot load {name} cases or answers: {type(error).__name__}: {error}") from error


def load_cases(task, answers_dir=None):
    """answers_dir 只給測試用：改讀 <answers_dir>/<題目>.public.fake.json 與 .hidden.fake.json。"""
    task_dir = ROOT / "tasks" / task
    if answers_dir is None:
        public, hidden = task_dir / "public_expected.json", ROOT / "answers" / f"{task}.json"
    else:
        public, hidden = (answers_dir / f"{task}.{name}.fake.json" for name in ("public", "hidden"))
    allow_fake = answers_dir is not None
    return (load_set("public", task_dir / "public_cases.json", public, allow_fake)
            + load_set("hidden", ROOT / "hidden" / f"{task}.json", hidden, allow_fake))


# --- 編譯 ---

def go_env(work, arch):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
    env.update(GOFLAGS="-mod=mod", GOPROXY="off", GOTOOLCHAIN="local", GOENV="off", GOWORK="off",
               CGO_ENABLED="0", GOOS="linux", GOARCH=arch)
    # 編譯快取與暫存檔都放在這次評分的暫存目錄，評完一起刪掉：受測者的程式每份都不同，寫進使用者的
    # 共用快取只會越積越多，也不讓一份程式留下的東西影響下一次。代價是每次從零編譯標準庫，多幾秒。
    env.update(GOCACHE=str(Path(work) / "gocache"), TMPDIR=str(work))
    try:
        subprocess.run(["go", "env", "GOROOT"], capture_output=True, check=True, cwd=work, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise GraderError(f"go toolchain is not usable: {error}") from error
    return env


def compile_solution(task, solution, module, binary, env):
    """在只有 harness 原始碼的暫存 module 裡編譯。成功回傳 None，失敗回傳錯誤訊息。

    CGO_ENABLED=0 使 import "C" 無法編譯；go:embed 只能取 module 內的檔案，裡面沒有答案。
    """
    task_dir = ROOT / "tasks" / task
    # 除了 solution.go，全部用 repo 裡的原檔，受測者改過的其他檔案不會生效。
    (module / "internal" / "runner").mkdir(parents=True)
    shutil.copytree(task_dir / "internal" / "harness", module / "internal" / "harness")
    for name in ("go.mod", "types.go"):
        shutil.copy(task_dir / name, module / name)
    shutil.copy(ROOT / "grader" / "runner.go", module / "internal" / "runner" / "main.go")
    (module / "solution.go").write_bytes(solution)
    process = subprocess.Popen(
        ["go", "build", "-trimpath", "-buildvcs=false", "-ldflags=-s -w", "-o", str(binary), "./internal/runner"],
        cwd=module, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True)
    output = Tail(process.stdout, OUTPUT_KEEP)
    try:
        code = process.wait(BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        code = None
    finally:
        kill_group(process)
        output.join(5)
    if code is None:
        return BuildTimeout(f"編譯超過 {BUILD_TIMEOUT} 秒")
    if code != 0:
        return output.text().strip() or f"go build 離開碼 {code}"
    binary.chmod(0o755)
    return None


def compile_starter(task, work, env):
    """編譯沒改過的起始檔，用來分辨是受測者還是環境的問題。"""
    binary = work / "starter"
    if binary.exists():  # 這次評分已經編過了
        return binary
    message = compile_solution(task, (ROOT / "tasks" / task / "solution.go").read_bytes(),
                               work / "starter-module", binary, env)
    if message is not None:
        raise GraderError(f"the untouched starter does not compile either:\n{message}")
    return binary


# --- 執行 ---

def kill_group(process):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


class Tail(threading.Thread):
    """持續讀完輸出但只留頭尾，受測程式狂印也不會塞滿記憶體或磁碟。"""

    def __init__(self, stream, keep):
        super().__init__(daemon=True)
        self.stream, self.keep, self.head, self.tail, self.size = stream, keep, b"", b"", 0
        self.start()

    def run(self):
        with self.stream:
            while chunk := self.stream.read1(65536):
                self.size += len(chunk)
                if len(self.head) < OUTPUT_KEEP:
                    self.head += chunk[:OUTPUT_KEEP - len(self.head)]
                self.tail = (self.tail + chunk)[-self.keep:]

    def text(self):
        data = self.tail if self.size <= self.keep else self.head + b"\n...\n" + self.tail
        return data.decode(errors="replace")


def new_run_id():
    return uuid.uuid4().hex


class Sandbox:
    """每筆案例開一個一次性容器。離開 with 時清掉自己啟動的容器，只認這次的 run id。"""

    def __init__(self):
        self.run_id = new_run_id()
        self.arch = self.docker("image", "inspect", "--format", "{{.Architecture}}", IMAGE).strip()

    @staticmethod
    def docker(*args):
        try:
            # 自己一個 session：終端機的 Ctrl-C 會送給整個前景行程群組，docker 指令就算繼承了「忽略」也照樣結束，
            # 清理列容器時會被打斷。
            done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60,
                                  start_new_session=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise GraderError(f"docker is not usable, refusing to run without isolation: {error}") from error
        if done.returncode != 0:
            raise GraderError(f"docker {args[0]} failed, refusing to run without isolation: {done.stderr.strip()}")
        return done.stdout

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for _ in range(3):
            left = self.docker("ps", "-aq", "--filter", f"label={LABEL}={self.run_id}").split()
            if not left:
                return
            with contextlib.suppress(GraderError):  # 可能剛好自己結束了，再列一次確認
                self.docker("rm", "-f", *left)
        raise GraderError(f"could not remove containers: {left}")

    def run(self, binary, args, timeout):
        """回傳 (離開碼, stdout, stderr)；從外面強制結束時離開碼是 None。"""
        name = f"php-to-go-{uuid.uuid4().hex}"
        command = [
            "docker", "run", "--rm", "--interactive", "--name", name, "--label", f"{LABEL}={self.run_id}",
            "--pull", "never", "--network", "none", "--ipc", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534", "--log-driver", "none",
            "--memory", CONTAINER_MEMORY, "--memory-swap", CONTAINER_MEMORY, "--pids-limit", "64",
            "--cpus", CONTAINER_CPUS,
            "--ulimit", "core=0", "--workdir", "/",
            # /etc 不能掛成唯讀：Docker 要在裡面放 hostname、hosts、resolv.conf，OrbStack 2.3.2 起掛唯讀會讓容器起不來。
            # 權限 555 加上非 root、沒有任何 capability，受測程式一樣寫不進去。
            *(part for d in MASKED for part in ("--tmpfs", f"/{d}:{'' if d == 'etc' else 'ro,'}size=4k,mode=555")),
            "--mount", f"type=bind,src={binary},dst=/runner,readonly",
            "--entrypoint", "/runner", IMAGE, f"{timeout:g}s",
        ]
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=True)
        except OSError as error:
            raise GraderError(f"docker is not usable, refusing to run without isolation: {error}") from error
        stdout, stderr = Tail(process.stdout, STDOUT_KEEP), Tail(process.stderr, OUTPUT_KEEP)
        code = None
        try:
            with contextlib.suppress(BrokenPipeError), process.stdin:
                process.stdin.write(json.dumps(args).encode())
            code = process.wait(timeout + STARTUP_GRACE)
        except subprocess.TimeoutExpired:
            pass
        finally:
            kill_group(process)
            if code is None:
                # 結束容器就會連同裡面的所有子行程一起結束。漏網的由 __exit__ 再清一次。
                with contextlib.suppress(GraderError):
                    self.docker("rm", "-f", name)
            stdout.join(5)
            stderr.join(5)
        return code, stdout, stderr


def encodable(text):
    """偽造的結果可以用 \\ud800 這類 JSON 跳脫帶進孤立代理字元，寫檔時會出錯，先換成問號。"""
    return text and text.encode("utf-8", "replace").decode()


def execute(sandbox, binary, case, timeout):
    """跑一筆案例，回傳 (判定, 實際結果, 說明, 是否印了多餘輸出, 離開碼)。

    容器送出的一切都可能是受測者偽造的，但它不知道期望值，偽造結果等於直接猜答案。
    """
    code, stdout, stderr = sandbox.run(binary, case["args"], timeout)
    printed, mark, result = stdout.tail.rpartition(RESULT_MARK)
    noisy = stderr.size > 0 or bool((printed if mark else result).strip())

    def verdict(status, actual=None, detail=None):
        return status, encodable(actual), encodable(detail), noisy, code

    if code is None or code == EXIT_TIMEOUT:
        return verdict(TIMEOUT, detail=f"超過 {timeout:g} 秒")
    if code in (EXIT_OVER_MEMORY, 128 + signal.SIGKILL):
        return verdict(MEMORY_LIMIT, detail=f"離開碼 {code}，多半是記憶體用量超過上限")
    if code != 0:
        text = stderr.text()
        crashed = code not in AMBIGUOUS_EXITS and (code >= 128 or "panic:" in text or "fatal error:" in text)
        return verdict(PANIC if crashed else BAD_OUTPUT, detail=f"離開碼 {code}\n{text}".strip())
    if not mark:
        return verdict(BAD_OUTPUT, detail="程式沒有留下結果就結束")
    try:
        report = json.loads(result)
        status = report["status"]
        if status in (PANIC, BAD_OUTPUT, NONDETERMINISTIC):
            return verdict(status, detail=str(report.get("detail"))[:OUTPUT_KEEP])
        if status != "ok":
            raise ValueError("unknown status")
        actual = normalize_outcome(report["outcome"])
        shown = show(actual)  # 先確定印得出來，偽造的結構在這裡就擋下
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as error:
        return verdict(BAD_OUTPUT, detail=f"結果無法解析：{type(error).__name__}")
    return verdict(PASS if actual == case["expected"] else MISMATCH, actual=shown)


def check_environment(sandbox, starter, cases):
    """起始檔應該正常回報「尚未實作」的 panic；做不到就是環境壞了。"""
    status, _, detail, _, code = execute(sandbox, starter, cases[0], 30)
    if status != PANIC or detail != "not implemented":
        raise GraderError(f"the untouched starter cannot run either: {status}, exit code {code}, {detail}")


def run_cases(sandbox, task, binary, cases, work, env, timeout):
    with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
        results = list(pool.map(lambda case: execute(sandbox, binary, case, timeout), cases))
    # 沒有正常結束的，先確認環境沒壞，才算在受測者頭上。
    if any(code != 0 for *_, code in results):
        check_environment(sandbox, compile_starter(task, work, env), cases)
        # docker 偶發失敗也是這些離開碼；None 是容器內的計時器沒有回報、從外面強制結束，
        # 可能是 docker 卡住。都重跑一次再定案。容器內計時器回報的逾時（96）不重跑。
        unclear = [i for i, (*_, code) in enumerate(results) if code is None or code in AMBIGUOUS_EXITS]
        with concurrent.futures.ThreadPoolExecutor(JOBS) as pool:
            again = pool.map(lambda i: execute(sandbox, binary, cases[i], timeout), unclear)
            for i, result in zip(unclear, again):
                results[i] = result
        if any(code is None or code in AMBIGUOUS_EXITS for *_, code in results):
            check_environment(sandbox, work / "starter", cases)
    return results


def grade(task, solution, timeout=CASE_TIMEOUT, answers_dir=None, only=None):
    """solution 是 solution.go 的內容（bytes）。回傳報告 dict。

    answers_dir 與 only（只跑這些案例代號）給測試用，報告的 official 會是 False。
    """
    cases = load_cases(task, answers_dir)
    if only is not None:
        cases = [c for c in cases if c["id"] in only]
    with tempfile.TemporaryDirectory(prefix="php-to-go-") as work, Sandbox() as sandbox:
        work = Path(work).resolve()
        env, binary = go_env(work, sandbox.arch), work / "runner"
        compile_message = compile_solution(task, solution, work / "module", binary, env)
        if compile_message is not None:
            compile_starter(task, work, env)
            if isinstance(compile_message, BuildTimeout):
                # 每次評分的快取是空的，第一次編譯要連標準庫一起編，機器忙的時候可能單純是慢。
                # 起始檔編得過（編不過上一行就當成環境問題了），快取也熱了，再編一次才定案。
                compile_message = compile_solution(task, solution, work / "module-again", binary, env)
        if compile_message is None:
            results = run_cases(sandbox, task, binary, cases, work, env, timeout)
        else:
            results = [(COMPILE_ERROR, None, None, False, None)] * len(cases)

    report = {
        "task": task,
        "official": answers_dir is None and only is None,
        "solved": all(r[0] == PASS for r in results),
        "compile_error": compile_message,
        "stray_output": any(r[3] for r in results),
    }
    for name in ("public", "hidden"):
        chosen = [r[0] for c, r in zip(cases, results) if c["set"] == name]
        report[name] = {"passed": chosen.count(PASS), "total": len(chosen)}
    report["statuses"] = dict(collections.Counter(r[0] for r in results))
    failed = [(c, r) for c, r in zip(cases, results) if r[0] != PASS]
    report["failed_behaviors"] = dict(collections.Counter(c["behavior"] for c, _ in failed if c["behavior"]))
    report["failures"] = [
        {"set": c["set"], "id": c["id"], "status": status, "behavior": c["behavior"], "note": c["note"],
         "args": [show(normalize(a)) for a in c["args"]], "expected": show(c["expected"]),
         "actual": actual, "detail": detail}
        for c, (status, actual, detail, _, _) in failed
    ] if compile_message is None else []
    return report


def write_report(path, report):
    """先寫暫存檔再換上，中途失敗時不會留下空的或寫到一半的報告。"""
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def printable(text):
    """受測者的輸出可能夾帶終端機控制碼，印出前換掉。"""
    return "".join(c if c.isprintable() or c == "\n" else "?" for c in text)


def print_report(report):
    print(f"題目 {report['task']}：{'通過' if report['solved'] else '未通過'}")
    if not report["official"]:
        print("注意：使用測試用的假標準答案或只跑部分案例，不是正式結果")
    for name, label in (("public", "公開"), ("hidden", "隱藏")):
        print(f"{label}案例 {report[name]['passed']}/{report[name]['total']}")
    if report["compile_error"] is not None:
        print("編譯失敗：\n" + printable(report["compile_error"]))
        return
    print("判定：" + "、".join(f"{k} {v}" for k, v in sorted(report["statuses"].items())))
    if report["stray_output"]:
        print("程式另外印了東西到 stdout 或 stderr（不影響判定）")
    if report["failed_behaviors"]:
        print("失敗的行為類別：" + "、".join(f"{k} {v}" for k, v in sorted(report["failed_behaviors"].items())))
    for f in report["failures"]:
        print(f"\n[{f['set']} {f['id']}] {f['status']}" + (f"（{f['behavior']}：{f['note']}）" if f["behavior"] else ""))
        print("  輸入 " + ", ".join(f["args"]))
        print("  PHP  " + f["expected"])
        if f["actual"]:
            print("  Go   " + printable(f["actual"]))
        if f["detail"]:
            print("  說明 " + printable(f["detail"]).replace("\n", "\n       "))


def exit_on_signals():
    """被要求結束、終端機關掉、Ctrl-C 都走例外流程，容器與暫存目錄才會清掉。清理途中不再被打斷。"""
    signals = [s for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
               if signal.getsignal(s) != signal.SIG_IGN]  # nohup 執行時照樣忽略 SIGHUP

    def leave(number, _):
        for s in signals:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt if number == signal.SIGINT else SystemExit(2)
    for s in signals:
        signal.signal(s, leave)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task", choices=TASKS)
    parser.add_argument("solution", type=Path, help="受測者的 solution.go")
    parser.add_argument("--timeout", type=float, default=CASE_TIMEOUT, help="每筆案例的秒數上限")
    parser.add_argument("--json", type=Path, help="把完整報告寫成 JSON")
    options = parser.parse_args()
    exit_on_signals()
    try:
        report = grade(options.task, options.solution.read_bytes(), options.timeout)
        if options.json:
            write_report(options.json, report)
        print_report(report)
        return 0 if report["solved"] else 1
    except (GraderError, OSError) as error:
        print(f"評分環境有問題：{error}", file=sys.stderr)
    except Exception as error:  # 沒預料到的錯也不能用離開碼 1，那代表受測者答錯
        traceback.print_exc()
        print(f"評分環境有問題：{type(error).__name__}: {error}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
