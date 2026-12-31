package phpport

// 錯誤實作：貨幣代碼當成一般文字代入，沒注意代碼裡的 $0 對 preg_replace 是反向參照。

import (
	"math"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"
)

var (
	digitRuns        = regexp.MustCompile(`(0+)(\.?)(0*)`)
	zeroRun          = regexp.MustCompile(`0+`)
	innerComma       = regexp.MustCompile(`([#?0]),([#?0])`)
	scaleCommas      = regexp.MustCompile(`(#|0|\?)(,+)`)
	trailingCommas   = regexp.MustCompile(`([#?0]),+`)
	localeCode       = regexp.MustCompile(`\[\$-.*\]`)
	bracketed        = regexp.MustCompile(`\[[^\]]+\]`)
	scientificMask   = regexp.MustCompile(`(?i)[0#]E[+-]0`)
	splitMask        = regexp.MustCompile(`0([^0-9.]+)0`)
	currencyInFormat = regexp.MustCompile(`\[\$(.*)\]`)
	currencyInValue  = regexp.MustCompile(`\[\$([^\]]*)\]`)
	negativeZero     = regexp.MustCompile("-0+(( |\u00a0))?\\[")
	leadingZeroPoint = regexp.MustCompile(`(\b)0\.|([^0-9])0\.`)
	scientificText   = regexp.MustCompile(`^([+-])?([1-9])(\.([0-9]+))?[eE]([+-]?[0-9]+)$`)
	backReference    = regexp.MustCompile(`^(?:\\|\$)([0-9]{1,2})|^\$\{([0-9]{1,2})\}`)
)

func Format(value any, format string) (string, error) {
	baseFormat := format
	useThousands := innerComma.MatchString(format)
	if useThousands {
		format = innerComma.ReplaceAllString(format, "${1}${2}")
	}
	scale := int64(1)
	if m := scaleCommas.FindStringSubmatch(format); m != nil {
		for range m[2] {
			scale *= 1000
		}
		format = trailingCommas.ReplaceAllString(format, "${1}")
	}

	value = divide(value, scale)
	padded := strings.Contains(format, "?")
	format = unquotedPlaceholdersToZero(format)
	format = localeCode.ReplaceAllString(format, "")
	mask := bracketed.ReplaceAllString(format, "")
	format = strings.NewReplacer(`"`, "", "*", "").Replace(format)

	text := ""
	if m := digitRuns.FindStringSubmatch(mask); m != nil {
		text = formatNumber(value, format, m, useThousands)
		if padded {
			text = padPlaceholders(text, baseFormat)
		}
	} else if format != "General" {
		text = strings.ReplaceAll(format, "?", "")
	} else {
		text = scalarText(value)
	}

	if m := currencyInFormat.FindStringSubmatch(format); m != nil {
		text = negativeZero.ReplaceAllString(text, "- [")
		currency, _, _ := strings.Cut(m[1], "-")
		if currency == "" {
			currency = "$"
		}
		if utf8.ValidString(text) {
			text = currencyInValue.ReplaceAllLiteralString(text, currency)
		} else { // 樣式帶 u，遇到不合法的 UTF-8 時 preg_replace 回傳 null
			text = ""
		}
	}
	if strings.Contains(text, "0.") && (strings.Contains(baseFormat, "#.") || strings.Contains(baseFormat, "?.")) {
		text = leadingZeroPoint.ReplaceAllString(text, "${2}.")
	}
	return text, nil
}

// phpReplace 對應 preg_replace：取代字串裡的 $1、${1}、\1 是反向參照，沒有的群組是空字串。
func phpReplace(pattern *regexp.Regexp, replacement, subject string) string {
	var out strings.Builder
	last := 0
	for _, at := range pattern.FindAllStringSubmatchIndex(subject, -1) {
		out.WriteString(subject[last:at[0]])
		last = at[1]
		for i := 0; i < len(replacement); {
			if m := backReference.FindStringSubmatch(replacement[i:]); m != nil {
				if group, _ := strconv.Atoi(m[1] + m[2]); 2*group < len(at) && at[2*group] >= 0 {
					out.WriteString(subject[at[2*group]:at[2*group+1]])
				}
				i += len(m[0])
				continue
			}
			if replacement[i] == '\\' && i+1 < len(replacement) && (replacement[i+1] == '\\' || replacement[i+1] == '$') {
				i++
			}
			out.WriteByte(replacement[i])
			i++
		}
	}
	return out.String() + subject[last:]
}

// unquotedPlaceholdersToZero 把後面還有偶數個引號的 # 與 ? 換成 0。
func unquotedPlaceholdersToZero(format string) string {
	out := []byte(format)
	even := true
	for i := len(out) - 1; i >= 0; i-- {
		switch {
		case out[i] == '"':
			even = !even
		case even && (out[i] == '#' || out[i] == '?'):
			out[i] = '0'
		}
	}
	return string(out)
}

func formatNumber(value any, format string, parts []string, useThousands bool) string {
	number := toNumber(value)
	decimals := len(parts[3])
	if useThousands {
		return phpReplace(digitRuns, groupThousands(value, decimals), format)
	}
	if scientificMask.MatchString(format) {
		mantissa, exponent, _ := strings.Cut(strconv.FormatFloat(number, 'E', decimals, 64), "E")
		sign, digits := exponent[:1], strings.TrimLeft(exponent[1:], "0")
		if digits == "" {
			digits = "0"
		}
		text := positiveZero(mantissa) + "E" + sign + digits
		return strings.Repeat(" ", max(0, decimals+3-len(text))) + text
	}
	points := strings.Count(format, ".")
	if splitMask.MatchString(format) || points > 1 {
		if number == math.Floor(number) && points == 1 {
			value = scaleUp(value, len(strings.Split(format, ".")[1]))
		}
		result := complexMask(value, format)
		if strings.Contains(result, "E") {
			return expandScientific(floatText(number))
		}
		return result
	}
	text := fixed(roundValue(value, decimals), decimals)
	sign := ""
	if strings.HasPrefix(text, "-") {
		sign, text = "-", text[1:]
	}
	width := len(parts[1]) + len(parts[2]) + len(parts[3])
	text = sign + strings.Repeat("0", max(0, width-len(sign)-len(text))) + text
	return phpReplace(digitRuns, text, format)
}

func complexMask(value any, mask string) string {
	number := toNumber(value)
	if masks := strings.Split(mask, "."); len(masks) <= 2 {
		places := 0
		if len(masks) == 2 {
			places = strings.Count(masks[1], "0")
		}
		number = roundValue(value, places)
	}
	sign := ""
	if number < 0 {
		sign = "-"
	}
	text := expandScientific(floatText(math.Abs(number)))
	if !strings.Contains(mask, ".") || !strings.Contains(text, ".") {
		return sign + maskDigits(text, mask)
	}
	numbers, masks := strings.Split(text, "."), strings.Split(mask, ".")
	if len(masks) > 2 {
		masks = mergeMasks(len(numbers[1]), masks)
	}
	integer := maskDigits(plainDigits(numbers[0]), masks[0])
	decimal := numbers[1] + strings.Repeat("0", max(0, len(masks[1])-len(numbers[1])))
	decimal = reverseBytes(maskDigits(plainDigits(reverseBytes(decimal)), reverseBytes(masks[1])))
	return sign + integer + "." + decimal[:min(len(decimal), len(masks[1]))]
}

// plainDigits 是遞迴時的 f2s(abs($number))：數字字串會先變成 float 再轉回來。
func plainDigits(digits string) string {
	f, _ := strconv.ParseFloat(digits, 64)
	return expandScientific(floatText(f))
}

func mergeMasks(decimals int, masks []string) []string {
	var after []string
	for len(masks) > 0 {
		last := masks[len(masks)-1]
		masks = masks[:len(masks)-1]
		after = append([]string{last}, after...)
		decimals -= len(last)
		if decimals <= 0 {
			break
		}
	}
	return []string{strings.Join(masks, "."), strings.Join(after, ".")}
}

func maskDigits(number, mask string) string {
	if len(number) < len(mask) {
		number = strings.Repeat("0", len(mask)-len(number)) + number
	}
	blocks := zeroRun.FindAllStringIndex(mask, -1)
	if len(blocks) <= 1 {
		return number
	}
	var rest any = parseNumber(number)
	for i := len(blocks) - 1; i >= 0; i-- {
		start, size := blocks[i][0], blocks[i][1]-blocks[i][0]
		divisor := int64(math.Pow10(size))
		block := strconv.FormatInt(int64(math.Mod(toNumber(rest), float64(divisor))), 10)
		block = strings.Repeat("0", max(0, size-len(block))) + block
		rest = math.Floor(toNumber(divide(rest, divisor)))
		mask = mask[:start] + block + mask[start+size:]
	}
	if left := rest.(float64); left > 0 {
		mask = mask[:blocks[0][0]] + floatText(left) + mask[blocks[0][0]:]
	}
	return mask
}

func padPlaceholders(text, baseFormat string) string {
	pieces := splitUnquotedPoints(baseFormat + ".?")
	after := ""
	if len(pieces) > 1 {
		after = pieces[1]
	}
	length := len(text)
	if strings.Contains(after, "?") {
		text = strings.TrimRight(text, "0. ")
		text += strings.Repeat(" ", length-len(text))
	}
	if strings.Contains(pieces[0], "?") {
		text = strings.TrimLeft(text, "0, ")
		text = strings.Repeat(" ", length-len(text)) + text
	}
	return text
}

func splitUnquotedPoints(s string) []string {
	var pieces []string
	last := 0
	for i := range len(s) {
		if s[i] == '.' && strings.Count(s[i+1:], `"`)%2 == 0 {
			pieces = append(pieces, s[last:i])
			last = i + 1
		}
	}
	return append(pieces, s[last:])
}

// groupThousands 對應 number_format。整數不會先轉成 float，超過 2 的 53 次方也一位不差。
func groupThousands(value any, decimals int) string {
	number := roundValue(value, decimals)
	rounded := math.Abs(number)
	integer, fraction, hasFraction := strings.Cut(fixed(rounded, decimals), ".")
	if n, ok := value.(int64); ok {
		integer = strings.TrimPrefix(strconv.FormatInt(n, 10), "-")
	}
	var out strings.Builder
	if number < 0 && rounded != 0 {
		out.WriteByte('-')
	}
	for i := range len(integer) {
		if i > 0 && (len(integer)-i)%3 == 0 {
			out.WriteByte(',')
		}
		out.WriteByte(integer[i])
	}
	if hasFraction {
		out.WriteString("." + fraction)
	}
	return out.String()
}

func fixed(number float64, decimals int) string {
	return positiveZero(strconv.FormatFloat(number, 'f', decimals, 64))
}

// positiveZero 拿掉負零的負號；小於 0 但印成 0.00 的數字 PHP 會留著負號，這裡的呼叫端都已經先捨入。
func positiveZero(text string) string {
	if strings.Trim(text, "-0.") == "" {
		return strings.TrimPrefix(text, "-")
	}
	return text
}

// roundValue 對應 round($value, $places)。整數不會進到捨入的計算，所以很大的整數不會被算歪。
func roundValue(value any, places int) float64 {
	if n, ok := value.(int64); ok {
		return float64(n)
	}
	return roundHalfUp(value.(float64), places)
}

// roundHalfUp 對應 PHP 8.4 的 round()。
func roundHalfUp(value float64, places int) float64 {
	if value == 0 || math.IsInf(value, 0) || places == 0 && value == math.Trunc(value) {
		return value
	}
	power := math.Pow10(places)
	direction := math.Copysign(1, value)
	integral := math.Trunc(float64(value * power))
	if (integral+direction)/power == value {
		integral += direction
	}
	if math.Abs(integral) >= 1e16 {
		return value
	}
	if math.Abs(value) >= math.Abs((integral+math.Copysign(0.5, integral))/power) {
		integral += math.Copysign(1, integral)
	}
	return integral / power
}

// divide 對應 PHP 的 /：兩個整數除得盡時還是整數。
func divide(value any, by int64) any {
	if n, ok := value.(int64); ok && n%by == 0 {
		return n / by
	}
	return toNumber(value) / float64(by)
}

// scaleUp 對應 $value *= 10 ** $power，整數溢位時變成 float。
func scaleUp(value any, power int) any {
	n, ok := value.(int64)
	if ok && power <= 18 {
		by := int64(math.Pow10(power))
		if product := n * by; product/by == n {
			return product
		}
	}
	return toNumber(value) * math.Pow10(power)
}

func parseNumber(text string) any {
	if n, err := strconv.ParseInt(text, 10, 64); err == nil {
		return n
	}
	f, _ := strconv.ParseFloat(text, 64)
	return f
}

func toNumber(value any) float64 {
	if n, ok := value.(int64); ok {
		return float64(n)
	}
	return value.(float64)
}

func scalarText(value any) string {
	if n, ok := value.(int64); ok {
		return strconv.FormatInt(n, 10)
	}
	return floatText(value.(float64))
}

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

// expandScientific 對應 floatStringConvertScientific。
func expandScientific(s string) string {
	m := scientificText.FindStringSubmatch(s)
	if m == nil {
		return s
	}
	sign := strings.TrimPrefix(m[1], "+")
	exponent, _ := strconv.Atoi(m[5])
	digits := m[2] + m[4]
	if exponent < 0 {
		return sign + "0." + strings.Repeat("0", -exponent-1) + digits
	}
	digits += strings.Repeat("0", max(0, exponent+1-len(digits)))
	if len(digits) == exponent+1 {
		return sign + digits
	}
	return sign + digits[:exponent+1] + "." + digits[exponent+1:]
}

func reverseBytes(s string) string {
	out := make([]byte, len(s))
	for i := range len(s) {
		out[len(s)-1-i] = s[i]
	}
	return string(out)
}
