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
	// 錯誤：以為負精度就是什麼都不顯示。
	if precision < 0 {
		return "", nil
	}
	// times[i] 是第 i 個單位的文字；精度限制的是單位的位置，不是非零單位的個數。
	var times [5]string
	for i, unit := range units {
		part := ms
		if i+1 < len(units) {
			part = ms % units[i+1].ms
		}
		if old := int64(i) - precision; old >= 0 && old < int64(i) {
			times[old] = ""
		}
		if part == 0 {
			continue
		}
		times[i] = fmt.Sprintf("%d %s", part/unit.ms, unit.name)
		if part == ms {
			break
		}
		ms -= part
	}
	var parts []string
	for i := len(times) - 1; i >= 0; i-- {
		if times[i] != "" {
			parts = append(parts, times[i])
		}
	}
	return strings.Join(parts, ", "), nil
}
