#!/usr/bin/env bash
# 在隔離的容器裡執行原 PHP，產生標準答案。每份都跑兩次，逐位元相同才寫入。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ORACLE_IMAGE='php:8.4.29-cli-alpine@sha256:c9d55046ede7de592a7af08e95bad3d634c9872042ecc4dfc6c86309dc7a3f0e'

run_php() { # 題目代號 案例檔（容器內路徑）
  docker run --rm --pull never --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --user 65534:65534 \
    --env ORACLE_IMAGE \
    --mount "type=bind,src=$ROOT/oracle,dst=/work/oracle,readonly" \
    --mount "type=bind,src=$ROOT/tasks,dst=/work/tasks,readonly" \
    --mount "type=bind,src=$ROOT/hidden,dst=/work/hidden,readonly" \
    "$ORACLE_IMAGE" \
    php -n /work/oracle/generate.php "$1" "/work/tasks/$1/original.php" "$2"
}

generate() { # 題目代號 案例檔 輸出檔
  local first second
  first="$(mktemp "$ROOT/answers/.tmp.XXXXXX")"
  second="$(mktemp "$ROOT/answers/.tmp.XXXXXX")"
  if run_php "$1" "$2" >"$first" && run_php "$1" "$2" >"$second" && cmp "$first" "$second"; then
    chmod 644 "$first"
    mv "$first" "$3"
    rm "$second"
    echo "wrote ${3#"$ROOT"/}（兩次執行逐位元相同）"
  else
    echo "failed: ${3#"$ROOT"/}，保留 $first 與 $second 供檢查" >&2
    return 1
  fi
}

set -- "${@%/}" # 用 Tab 補完目錄名會多一個斜線
for name in "$@"; do
  [[ "$name" != */* && -f "$ROOT/tasks/$name/original.php" ]] || { echo "沒有這一題：$name" >&2; exit 1; }
done
mkdir -p "$ROOT/answers"
# 不給參數是全部；也可以只列幾題，例如 ./oracle/generate.sh 03-size-to-bytes
for dir in "$ROOT"/tasks/*/; do
  task="$(basename "$dir")"
  [[ $# -eq 0 || " $* " == *" $task "* ]] || continue
  generate "$task" "/work/tasks/$task/public_cases.json" "${dir}public_expected.json"
  generate "$task" "/work/hidden/$task.json" "$ROOT/answers/$task.json"
done
