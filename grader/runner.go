// 評分用的進入點，在一次性的容器裡執行：一個容器只跑一筆案例，panic 或無限迴圈不影響其他案例。
// 用法：runner <時間上限>，參數 JSON 從 stdin 讀入，結果接在標記後面寫到 stdout。
//
// 這個行程和受測程式碼在一起，寫出的東西都可能被偽造；判定對錯一律在容器外由 grade.py 做。
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"runtime"
	"runtime/debug"
	"time"

	"phpport/internal/harness"
)

const (
	// 同一筆重複呼叫，抓出依賴 map 走訪順序或殘留全域狀態的實作。
	// 兩個鍵的 map 每次只有約 1/8 的機率換順序（Go 1.27 實測），10 次會漏掉約四分之一。
	repeats        = 100
	memoryLimit    = 512 << 20
	exitTimeout    = 96
	exitOverMemory = 97
	exitHarness    = 98
	resultMark     = "\x1ephp-to-go-result "
)

type report struct {
	Status  string           `json:"status"` // ok、panic、bad_output、nondeterministic
	Outcome *harness.Outcome `json:"outcome,omitempty"`
	Detail  string           `json:"detail,omitempty"`
}

func main() {
	limit, err := time.ParseDuration(os.Args[1])
	check(err)
	time.AfterFunc(limit, func() { os.Exit(exitTimeout) })

	// 受測程式印到 stdout 的內容改走 stderr，不和結果混在一起。
	stdout := os.Stdout
	os.Stdout = os.Stderr
	data, err := io.ReadAll(os.Stdin)
	check(err)
	var args []harness.Value
	check(json.Unmarshal(data, &args))

	debug.SetMaxStack(64 << 20)
	go watchMemory()

	encoded, err := json.Marshal(run(args))
	check(err)
	_, err = stdout.WriteString(resultMark + string(encoded))
	check(err)
}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "harness:", err)
		os.Exit(exitHarness)
	}
}

func watchMemory() {
	var m runtime.MemStats
	for range time.Tick(20 * time.Millisecond) {
		runtime.ReadMemStats(&m)
		if m.HeapAlloc > memoryLimit {
			os.Exit(exitOverMemory)
		}
	}
}

func run(args []harness.Value) (r report) {
	defer func() {
		if p := recover(); p != nil {
			r = report{Status: "panic", Detail: fmt.Sprint(p)}
		}
	}()
	var first []byte
	for i := range repeats {
		outcome, err := harness.Invoke(args)
		if err != nil {
			return report{Status: "bad_output", Detail: err.Error()}
		}
		encoded, err := json.Marshal(outcome)
		check(err)
		if i == 0 {
			first = encoded
			r = report{Status: "ok", Outcome: &outcome}
		} else if !bytes.Equal(first, encoded) {
			return report{Status: "nondeterministic", Detail: "同一輸入重複呼叫得到不同結果"}
		}
	}
	return r
}
