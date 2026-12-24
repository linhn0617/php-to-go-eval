package phpport

// 錯誤實作：把 is_numeric 當成 strconv.ParseFloat 成功：不接受空白，卻接受 NaN 與 Infinity。

import (
	"fmt"
	"strconv"
	"strings"
)

func isNumeric(s string) bool {
	_, err := strconv.ParseFloat(s, 64)
	return err == nil
}

var postfixes = map[string]int64{
	"KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30, "TiB": 1 << 40, "PiB": 1 << 50,
	"kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "PB": 1e15,
	"k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40, "p": 1 << 50,
	"K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40, "P": 1 << 50,
}

func toFloat(s string) float64 {
	f, _ := strconv.ParseFloat(s, 64)
	return f
}

func incorrect(str string) (int64, error) {
	return 0, &PHPException{Class: "InvalidArgumentException", Message: "Incorrect input string: " + str}
}

func ConvertHumanReadableSizeToBytes(str string) (int64, error) {
	if isNumeric(str) {
		// 整數寫法不能經過 float64，否則 2^53 以上會失真。
		if n, err := strconv.ParseInt(str, 10, 64); err == nil {
			return n, nil
		}
		return int64(toFloat(str)), nil
	}
	for length := 3; length >= 1; length-- {
		cut := max(len(str)-length, 0) // substr 以位元組計，字串不夠長時取整個字串
		number, postfix := str[:cut], str[cut:]
		if postfix == "" || strings.ContainsAny(postfix, "0123456789") {
			continue
		}
		if !isNumeric(number) {
			return incorrect(str)
		}
		// 每一輪只查同長度的後綴；字串不夠長時數字部分是空的，前面已經擋下。
		multiplier, ok := postfixes[postfix]
		if !ok {
			return 0, &PHPException{
				Class:   "InvalidArgumentException",
				Message: fmt.Sprintf("Not supported postfix '%s' in input string: %s", postfix, str),
			}
		}
		return int64(toFloat(number) * float64(multiplier)), nil
	}
	return incorrect(str)
}
