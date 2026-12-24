package phpport

import (
	"fmt"
	"regexp"
	"strconv"
)

// 錯誤實作：用一條正則把數字與單位拆開，沒有照原本由長到短取後綴的順序。

var sizePattern = regexp.MustCompile(`^([+-]?[0-9]*\.?[0-9]+)\s*([a-zA-Z]*)$`)

var multipliers = map[string]float64{
	"": 1, "KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30, "TiB": 1 << 40, "PiB": 1 << 50,
	"kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "PB": 1e15,
	"k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40, "p": 1 << 50,
	"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40, "P": 1 << 50,
}

func ConvertHumanReadableSizeToBytes(str string) (int64, error) {
	if n, err := strconv.ParseInt(str, 10, 64); err == nil {
		return n, nil
	}
	m := sizePattern.FindStringSubmatch(str)
	if m == nil {
		return 0, &PHPException{Class: "InvalidArgumentException", Message: "Incorrect input string: " + str}
	}
	multiplier, ok := multipliers[m[2]]
	if !ok {
		return 0, &PHPException{
			Class:   "InvalidArgumentException",
			Message: fmt.Sprintf("Not supported postfix '%s' in input string: %s", m[2], str),
		}
	}
	number, _ := strconv.ParseFloat(m[1], 64)
	return int64(number * multiplier), nil
}
