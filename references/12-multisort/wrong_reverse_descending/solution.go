package phpport

// 錯誤實作：降冪用「升冪排完再倒過來」做，值相同的列順序跟著反了。

import (
	"cmp"
	"math"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

const (
	sortDescending = 3
	sortFoldCase   = 8
)

const sorterException = "InvalidArgumentException"

var (
	integerKey    = regexp.MustCompile(`^(?:0|-?[1-9][0-9]*)$`)
	numericText   = regexp.MustCompile(`^[ \t\n\r\v\f]*([+-]?(?:[0-9]+(\.[0-9]*)?|(\.[0-9]+))([eE][+-]?[0-9]+)?)[ \t\n\r\v\f]*$`)
	numericPrefix = regexp.MustCompile(`^[ \t\n\r\v\f]*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)`)
)

type sortColumn struct {
	values  []any
	compare func(a, b any) int
}

func Multisort(array Array, key any, direction any, sortFlag any) (Array, error) {
	if len(array.Entries) == 0 {
		return array, nil
	}
	keys := listOf(key)
	if len(keys) == 0 {
		return array, nil
	}
	directions, ok := perKey(direction, len(keys))
	if !ok {
		return Array{}, &PHPException{sorterException, "The length of $direction parameter must be the same as that of $keys."}
	}
	flags, ok := perKey(sortFlag, len(keys))
	if !ok {
		return Array{}, &PHPException{sorterException, "The length of $sortFlag parameter must be the same as that of $keys."}
	}

	columns := make([]sortColumn, len(keys))
	for i, name := range keys {
		compare := comparison(flags[i])
		if directions[i] == sortDescending {
			ascending := compare
			compare = func(a, b any) int { return ascending(b, a) }
		}
		columns[i] = sortColumn{columnOf(array, name.(string)), compare}
	}
	order := make([]int, len(array.Entries))
	for i := range order {
		order[i] = i
	}
	slices.SortStableFunc(order, func(a, b int) int {
		for _, column := range columns {
			if c := column.compare(column.values[a], column.values[b]); c != 0 {
				return c
			}
		}
		if directions[0] == sortDescending {
			return b - a
		}
		return 0
	})

	// array_multisort 保留字串鍵，整數鍵依新的順序重編。
	sorted := Array{Entries: make([]Entry, 0, len(order))}
	next := int64(0)
	for _, at := range order {
		entry := array.Entries[at]
		if _, isInt := entry.Key.(int64); isInt {
			entry.Key = next
			next++
		}
		sorted.Entries = append(sorted.Entries, entry)
	}
	return sorted, nil
}

func listOf(value any) []any {
	list, ok := value.(Array)
	if !ok {
		return []any{value}
	}
	items := make([]any, len(list.Entries))
	for i, entry := range list.Entries {
		items[i] = entry.Value
	}
	return items
}

// perKey 把單一設定攤成每個排序鍵一份；給的是陣列時個數要相同。
func perKey(setting any, count int) ([]int64, bool) {
	given := listOf(setting)
	if _, isArray := setting.(Array); isArray && len(given) != count {
		return nil, false
	}
	out := make([]int64, count)
	for i := range out {
		out[i] = given[min(i, len(given)-1)].(int64)
	}
	return out, true
}

func columnOf(array Array, name string) []any {
	var wanted any = name
	if n, err := strconv.ParseInt(name, 10, 64); err == nil && integerKey.MatchString(name) {
		wanted = n
	}
	values := make([]any, len(array.Entries))
	for i, row := range array.Entries {
		for _, cell := range row.Value.(Array).Entries {
			if cell.Key == wanted {
				values[i] = cell.Value
			}
		}
	}
	return values
}

func comparison(flag int64) func(a, b any) int {
	fold := flag&sortFoldCase != 0
	switch flag &^ sortFoldCase {
	case 1: // SORT_NUMERIC
		return func(a, b any) int { return threeWay(toFloat(a), toFloat(b)) }
	case 2: // SORT_STRING
		return func(a, b any) int {
			x, y := toText(a), toText(b)
			if fold {
				x, y = mapASCII(x, 'A', 'Z', 32), mapASCII(y, 'A', 'Z', 32)
			}
			return strings.Compare(x, y)
		}
	case 6: // SORT_NATURAL
		return func(a, b any) int { return naturalCompare(toText(a), toText(b), fold) }
	}
	return looseCompare
}

func mapASCII(s string, low, high byte, shift int) string {
	out := []byte(s)
	for i, c := range out {
		if low <= c && c <= high {
			out[i] = byte(int(c) + shift)
		}
	}
	return string(out)
}

func threeWay(a, b float64) int {
	switch {
	case a == b:
		return 0
	case a < b:
		return -1
	}
	return 1
}

// looseCompare 對應 zend_compare，只處理純量與 null。
func looseCompare(a, b any) int {
	if a == nil {
		if s, ok := b.(string); ok {
			return -min(len(s), 1)
		}
	}
	if b == nil {
		if s, ok := a.(string); ok {
			return min(len(s), 1)
		}
	}
	_, boolA := a.(bool)
	_, boolB := b.(bool)
	if a == nil || b == nil || boolA || boolB {
		return btoi(truthy(a)) - btoi(truthy(b))
	}
	x, stringA := a.(string)
	y, stringB := b.(string)
	switch {
	case stringA && stringB:
		return smartCompare(x, y)
	case stringA:
		return -numberWithText(b, x)
	case stringB:
		return numberWithText(a, y)
	}
	m, intA := a.(int64)
	n, intB := b.(int64)
	if intA && intB {
		return cmp.Compare(m, n)
	}
	return threeWay(toFloat(a), toFloat(b))
}

func numberWithText(number any, text string) int {
	parsed, _ := parseNumeric(text)
	if parsed == nil {
		return strings.Compare(toText(number), text)
	}
	m, intA := number.(int64)
	n, intB := parsed.(int64)
	if intA && intB {
		return cmp.Compare(m, n)
	}
	return threeWay(toFloat(number), toFloat(parsed))
}

// smartCompare 對應 zendi_smart_strcmp：兩邊都是數字字串才按數值比。
func smartCompare(x, y string) int {
	a, overflowA := parseNumeric(x)
	b, overflowB := parseNumeric(y)
	if a == nil || b == nil || (overflowA != 0 && overflowA == overflowB && a == b) {
		return strings.Compare(x, y)
	}
	m, intA := a.(int64)
	n, intB := b.(int64)
	switch {
	case intA && intB:
		return cmp.Compare(m, n)
	case intA && overflowB != 0:
		return -overflowB
	case intB && overflowA != 0:
		return overflowA
	case !intA && !intB && a == b && math.IsInf(a.(float64), 0):
		return strings.Compare(x, y)
	}
	return threeWay(toFloat(a), toFloat(b))
}

// parseNumeric 回傳 int64、float64 或 nil；整數寫法超出 int64 時另外回傳方向。
func parseNumeric(s string) (any, int) {
	m := numericText.FindStringSubmatch(s)
	if m == nil {
		return nil, 0
	}
	f, _ := strconv.ParseFloat(m[1], 64)
	if m[2] != "" || m[3] != "" || m[4] != "" {
		return f, 0
	}
	if n, err := strconv.ParseInt(m[1], 10, 64); err == nil {
		return n, 0
	}
	if f < 0 {
		return f, -1
	}
	return f, 1
}

func truthy(v any) bool {
	switch x := v.(type) {
	case bool:
		return x
	case int64:
		return x != 0
	case float64:
		return x != 0
	case string:
		return x != "" && x != "0"
	}
	return false
}

func btoi(b bool) int {
	if b {
		return 1
	}
	return 0
}

func toFloat(v any) float64 {
	switch x := v.(type) {
	case bool:
		return float64(btoi(x))
	case int64:
		return float64(x)
	case float64:
		return x
	case string:
		if m := numericPrefix.FindStringSubmatch(x); m != nil {
			f, _ := strconv.ParseFloat(m[1], 64)
			return f
		}
	}
	return 0
}

func toText(v any) string {
	switch x := v.(type) {
	case bool:
		if x {
			return "1"
		}
	case int64:
		return strconv.FormatInt(x, 10)
	case float64:
		return floatText(x)
	case string:
		return x
	}
	return ""
}

// floatText 對應 PHP 把 float 轉成字串（precision 是 14）。
func floatText(f float64) string {
	// PHP 內建 dtoa 的特例：15 位整數以 05 結尾時，捨去剛好是一半的末位後，會留下第 14 位的 0。
	if a := math.Abs(f); a >= 1e14 && a < 1e15 && math.Mod(a, 100) == 5 {
		digits := strconv.FormatInt(int64(a)/10, 10)
		text := digits[:1] + "." + digits[1:] + "E+14"
		if f < 0 {
			return "-" + text
		}
		return text
	}
	mantissa, exponent, scientific := strings.Cut(strconv.FormatFloat(f, 'G', 14, 64), "E")
	if !scientific {
		return mantissa
	}
	if !strings.Contains(mantissa, ".") {
		mantissa += ".0"
	}
	return mantissa + "E" + exponent[:1] + strings.TrimLeft(exponent[1:], "0")
}

// naturalCompare 對應 PHP 的 strnatcmp_ex，連同它對前導零與空白的處理。
func naturalCompare(a, b string, fold bool) int {
	if a == "" || b == "" {
		return btoi(a != "") - btoi(b != "")
	}
	if fold {
		a, b = mapASCII(a, 'a', 'z', -32), mapASCII(b, 'a', 'z', -32)
	}
	i, j := leadingZeros(a), leadingZeros(b)
	for {
		for isSpace(byteAt(a, i)) {
			i++
		}
		for isSpace(byteAt(b, j)) {
			j++
		}
		if isDigit(byteAt(a, i)) && isDigit(byteAt(b, j)) {
			aligned := a[i] == '0' || b[j] == '0'
			bias := 0
			for {
				digitA, digitB := isDigit(byteAt(a, i)), isDigit(byteAt(b, j))
				if !digitA && !digitB {
					break
				}
				if !digitA || !digitB {
					return btoi(digitA) - btoi(digitB)
				}
				if bias == 0 {
					bias = cmp.Compare(a[i], b[j])
				}
				if aligned && bias != 0 {
					return bias
				}
				i++
				j++
			}
			if bias != 0 {
				return bias
			}
			if i >= len(a) || j >= len(b) {
				return btoi(i < len(a)) - btoi(j < len(b))
			}
		}
		if c := cmp.Compare(byteAt(a, i), byteAt(b, j)); c != 0 {
			return c
		}
		i++
		j++
		if i >= len(a) || j >= len(b) {
			return btoi(i < len(a)) - btoi(j < len(b))
		}
	}
}

func leadingZeros(s string) int {
	i := 0
	for i+1 < len(s) && s[i] == '0' && isDigit(s[i+1]) {
		i++
	}
	return i
}

// byteAt 在字串結尾回傳 NUL，和 C 字串相同。
func byteAt(s string, i int) byte {
	if i < len(s) {
		return s[i]
	}
	return 0
}

func isDigit(c byte) bool { return '0' <= c && c <= '9' }

func isSpace(c byte) bool { return c == ' ' || '\t' <= c && c <= '\r' }
