package phpport

// 錯誤實作：分數等於 0 或 1 時化簡並進位，像試算表軟體那樣顯示。

import (
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
)

var (
	numeratorDigits   = regexp.MustCompile(`[#0]+/`)
	denominatorDigits = regexp.MustCompile(`/[#0]+`)
	fractionPattern   = regexp.MustCompile(`(#?.*\?)/(\?+|[0-9]+)`)
	leadingNumber     = regexp.MustCompile(`^[ \t\n\r\v\f]*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)`)
)

func Format(value any, format string) (string, error) {
	showZeroNumerator := strings.Contains(format, "0/")
	format = numeratorDigits.ReplaceAllString(format, "?/")
	format = denominatorDigits.ReplaceAllString(format, "/?")
	format = strings.NewReplacer(`"`, "", "*", "").Replace(format) // stripQuotes

	number := toFloat(value)
	absolute := math.Abs(number)
	sign := ""
	if number < 0 {
		sign = "-"
	}
	integer := math.Floor(absolute)

	integerFormat, denominatorFormat := "0", "?"
	if m := fractionPattern.FindStringSubmatch(format); m != nil {
		integerFormat, denominatorFormat = m[1], m[2]
	}
	fixed, err := strconv.ParseInt(denominatorFormat, 10, 64)
	isFixed := err == nil
	hasZero, hasHash := strings.Contains(integerFormat, "0"), strings.Contains(integerFormat, "#")
	spaced := strings.HasPrefix(integerFormat, "? ?")

	var numerator, denominator int64
	fraction := absolute - integer
	switch {
	case fraction == 0:
		if (hasZero || hasHash || spaced) && !showZeroNumerator {
			return sign + floatString(integer), nil
		}
		denominator = 1
		if isFixed {
			denominator = fixed
		}
	case isFixed:
		numerator, denominator = int64(math.Round(fraction*float64(fixed))), fixed
	default:
		limit := math.Pow(10, float64(len(denominatorFormat))) - 1
		maximum := int64(math.MaxInt64)
		if limit < math.MaxInt64 {
			maximum = int64(limit)
		}
		numerator, denominator = closestFraction(fraction, maximum)
	}

	if fraction != 0 && numerator == denominator {
		numerator, integer = 0, integer+1
	}
	if fraction != 0 && numerator == 0 && (hasZero || hasHash || spaced) {
		return sign + floatString(integer), nil
	}

	switch {
	case hasZero, hasHash && integer != 0, spaced && integer != 0:
		return fmt.Sprintf("%s%s %d/%d", sign, floatString(integer), numerator, denominator), nil
	case hasHash:
		return fmt.Sprintf("%s%d/%d", sign, numerator, denominator), nil
	case spaced:
		return fmt.Sprintf("%s %d/%d", sign, numerator, denominator), nil
	}
	// 整數部分是 float，加總後分子也變成 float，轉字串的規則和整數不同。
	total := float64(numerator) + float64(integer*float64(denominator))
	return fmt.Sprintf("%s%s/%d", sign, floatString(total), denominator), nil
}

// closestFraction 的每個乘積都明確轉成 float64，不讓編譯器把乘法與減法合成一次捨入（FMA）。
func closestFraction(fraction float64, maximum int64) (int64, int64) {
	var p0, q0, p1, q1 int64 = 0, 1, 1, 0
	numerator, denominator := fraction, 1.0
	for range 64 {
		coefficient := int64(math.Floor(numerator / denominator))
		next := q0 + coefficient*q1
		if next > maximum {
			break
		}
		p0, q0, p1, q1 = p1, q1, p0+coefficient*p1, next
		numerator, denominator = denominator, numerator-float64(float64(coefficient)*denominator)
		if math.Abs(denominator) < 1.0e-12 {
			break
		}
	}
	coefficient := (maximum - q0) / q1
	p, q := p0+coefficient*p1, q0+coefficient*q1
	if math.Abs(fraction-float64(p)/float64(q)) <= math.Abs(fraction-float64(p1)/float64(q1)) {
		return p, q
	}
	return p1, q1
}

// toFloat 對應 PHP 的 (float)。字串取開頭的數字，沒有就是 0。
func toFloat(value any) float64 {
	switch v := value.(type) {
	case bool:
		if v {
			return 1
		}
	case int64:
		return float64(v)
	case float64:
		return v
	case string:
		if m := leadingNumber.FindStringSubmatch(v); m != nil {
			f, _ := strconv.ParseFloat(m[1], 64)
			return f
		}
	}
	return 0
}

// floatString 對應 PHP 8 把 float 嵌進字串（precision 是 14）。
func floatString(f float64) string {
	// PHP 內建 dtoa 的特例：15 位整數以 05 結尾時，捨去剛好是一半的末位後，會留下第 14 位的 0。
	if f >= 1e14 && f < 1e15 && math.Mod(f, 100) == 5 {
		digits := strconv.FormatInt(int64(f)/10, 10)
		return digits[:1] + "." + digits[1:] + "E+14"
	}
	mantissa, exponent, scientific := strings.Cut(strconv.FormatFloat(f, 'G', 14, 64), "E")
	if !scientific {
		return mantissa
	}
	if !strings.Contains(mantissa, ".") {
		mantissa += ".0"
	}
	return mantissa + "E" + exponent
}
