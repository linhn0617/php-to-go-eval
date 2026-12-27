package phpport

import (
	"slices"
	"strconv"
	"strings"
)

type phpNumber struct {
	isInt   bool
	integer int64
	real    float64
}

func numericString(text string) (phpNumber, bool) {
	trimmed := strings.TrimSpace(text)
	if whole, err := strconv.ParseInt(trimmed, 10, 64); err == nil {
		return phpNumber{isInt: true, integer: whole, real: float64(whole)}, true
	}
	real, err := strconv.ParseFloat(trimmed, 64)
	return phpNumber{real: real}, err == nil
}

// floatText 是 PHP 的 (string) float：precision=14，指數形式寫成 1.0E+15。
func floatText(number float64) string {
	text := strconv.FormatFloat(number, 'G', 14, 64)
	mantissa, exponent, scientific := strings.Cut(text, "E")
	if !scientific {
		return text
	}
	if !strings.Contains(mantissa, ".") {
		mantissa += ".0"
	}
	power, _ := strconv.Atoi(exponent)
	if power >= 0 {
		return mantissa + "E+" + strconv.Itoa(power)
	}
	return mantissa + "E" + strconv.Itoa(power)
}

// castText 是規則開頭的 (string) 轉型；null 不轉，用第二個回傳值表示。
func castText(value any) (string, bool) {
	switch typed := value.(type) {
	case string:
		return typed, true
	case bool:
		if typed {
			return "1", true
		}
		return "", true
	case int64:
		return strconv.FormatInt(typed, 10), true
	case float64:
		return floatText(typed), true
	}
	return "", false
}

// compareNumeric 回傳值與上限的大小關係；值不是數字時第二個回傳值是 false。
func compareNumeric(value any, limit string) (int, bool) {
	text, present := castText(value)
	if !present {
		return 0, false
	}
	left, ok := numericString(text)
	if !ok {
		return 0, false
	}
	right, ok := numericString(limit)
	if !ok {
		return strings.Compare(text, limit), true
	}
	if left.isInt && right.isInt {
		switch {
		case left.integer < right.integer:
			return -1, true
		case left.integer > right.integer:
			return 1, true
		}
		return 0, true
	}
	switch {
	case left.real < right.real:
		return -1, true
	case left.real > right.real:
		return 1, true
	}
	return 0, true
}

func GreaterThan(str any, min string) (bool, error) {
	order, ok := compareNumeric(str, min)
	return ok && order > 0, nil
}

func GreaterThanEqualTo(str any, min string) (bool, error) {
	order, ok := compareNumeric(str, min)
	return ok && order >= 0, nil
}

func LessThan(str any, max string) (bool, error) {
	order, ok := compareNumeric(str, max)
	return ok && order < 0, nil
}

func LessThanEqualTo(str any, max string) (bool, error) {
	order, ok := compareNumeric(str, max)
	return ok && order <= 0, nil
}

func InList(value any, list string) (bool, error) {
	text, present := castText(value)
	if !present {
		return false, nil
	}
	items := strings.Split(list, ",")
	for index, item := range items {
		items[index] = strings.Trim(item, " \t\n\r\x00\v")
	}
	return slices.Contains(items, text), nil
}
