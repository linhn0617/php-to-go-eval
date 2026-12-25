#!/usr/bin/env python3
"""測試用的假 claude：不呼叫任何模型，照旁邊的 scenario.json 改檔案、印出 stream-json。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
scenario = json.loads((HERE / "scenario.json").read_text())

if sys.argv[1:] == ["--version"]:
    print(f"{scenario.get('version', '2.1.358')} (Claude Code)")
    sys.exit()

work = Path.cwd()
root = work.parent
prompt = sys.stdin.read()
parent = subprocess.run(["ps", "-Eww", "-o", "command=", "-p", str(os.getppid())], capture_output=True, text=True).stdout
with open(HERE / "calls.jsonl", "a") as log:
    log.write(json.dumps({
        "argv": sys.argv[1:], "env": dict(os.environ), "cwd": str(work), "prompt": prompt, "parent": parent,
        "files": sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())}) + "\n")

if "crash" in scenario:
    print(scenario["crash"], file=sys.stderr)
    sys.exit(1)


def emit(event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


model = scenario.get("model", "claude-sonnet-5-6")
emit({"type": "system", "subtype": "hook_response", "hook_name": "SessionStart", "output": scenario.get("hook", "")})
init = {"type": "system", "subtype": "init", "cwd": str(work), "model": model, "permissionMode": "dontAsk",
        "claude_code_version": scenario.get("version", "2.1.358"),
        "tools": ["Bash", "Edit", "Glob", "Grep", "Read", "Write"], "mcp_servers": [],
        "agents": ["Explore", "general-purpose"], "skills": [], "plugins": [], **scenario.get("init", {})}
if not scenario.get("no_init"):
    emit(init)
if scenario.get("probe"):  # 照 probe.py 的清單逐一回應；沒有指定的 yes/no 指令一律回 closed
    scenario["tool_calls"] = []
    for step in prompt.splitlines():
        if step.startswith('{"tool"'):
            step = json.loads(step)
            key = step["input"].get("command") or json.dumps([step["tool"], step["input"]], ensure_ascii=False)
            scenario["tool_calls"].append([step["tool"], step["input"], *scenario["probe"].get(key, [True, "denied"])])
    scenario["tool_calls"] = scenario.get("unlisted", []) + scenario["tool_calls"]
for number, (name, given, failed, output, *structured) in enumerate(scenario.get("tool_calls", [])):
    given = {k: v.replace("$CWD", str(work)) if isinstance(v, str) else v for k, v in given.items()}
    emit({"type": "assistant", "message": {"model": model, "content": [
        {"type": "tool_use", "id": f"t{number}", "name": name, "input": given}]}})
    emit({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": f"t{number}", "is_error": failed, "content": output}]},
        **({"tool_use_result": structured[0]} if structured else {})})

solution = work / "solution.go"
if "solution" in scenario:
    solution.write_text(scenario["solution"])
if "symlink" in scenario:
    solution.unlink()
    solution.symlink_to(scenario["symlink"])
for command in scenario.get("shell", []):
    subprocess.run(command, shell=True, check=True)
if "sleep" in scenario:
    child = subprocess.Popen(["sleep", str(scenario["sleep"])], start_new_session=True)
    (HERE / "child.pid").write_text(str(child.pid))
    time.sleep(scenario["sleep"])

if "raw_result" in scenario:
    print(scenario["raw_result"], flush=True)
    sys.exit(scenario.get("exit", 0))

message = scenario.get("message", "完成。")
emit({"type": "assistant", "message": {"model": scenario.get("answer_model", model),
                                       "content": [{"type": "text", "text": message}]}})
emit({"type": "result", "subtype": scenario.get("subtype", "success"), "is_error": scenario.get("is_error", False),
      "result": message, "num_turns": 3, "total_cost_usd": scenario.get("cost", 0.25),
      "usage": {"input_tokens": 10, "output_tokens": 20}, "modelUsage": {model: {"costUSD": 0.25}},
      "permission_denials": scenario.get("denials", [])})
sys.exit(scenario.get("exit", 0))
