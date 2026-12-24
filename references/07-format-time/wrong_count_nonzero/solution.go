package phpport

import (
	"fmt"
	"strings"
)

var units = []struct {
	ms   int64
	name string
}{{1, "ms"}, {1000, "s"}, {60000, "min"}, {3600000, "h"}, {86400000, "d"}}

func FormatTime(secs any, precision int64) (string, error) {
	var ms int64
	switch s := secs.(type) {
	case int64:
		ms = s * 1000
	case float64:
		ms = int64(s * 1000)
	}
	if ms == 0 {
		return "< 1 ms", nil
	}
	// 錯誤：把精度當成「最多列出幾個非零單位」。
	var parts []string
	for i := len(units) - 1; i >= 0; i-- {
		if int64(len(parts)) >= precision {
			break
		}
		if n := ms / units[i].ms; n != 0 {
			parts = append(parts, fmt.Sprintf("%d %s", n, units[i].name))
			ms %= units[i].ms
		}
	}
	return strings.Join(parts, ", "), nil
}
