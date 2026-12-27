package phpport

import (
	"math"
	"strconv"
)

// PHP 的 substr：起點超過字串長度時得到空字串，長度不足時取到結尾。
func slice(s string, from, length int) string {
	if from >= len(s) {
		return ""
	}
	return s[from:min(from+length, len(s))]
}

// 這裡的片段只會是整數字串、單獨的 "-" 或空字串，後兩者 (int) 轉型得到 0。
func toInt(s string) int64 {
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0
	}
	return n
}

// 故意寫錯：先把超出範圍的月份正規化，原函式直接代入公式。
// FormattedPHPToExcel 對應 PhpOffice\PhpSpreadsheet\Shared\Date::formattedPHPToExcel。
func FormattedPHPToExcel(year, month, day, hours, minutes int64, seconds, calendar any) (float64, error) {
	// 先把月份整理到 1 到 12，多出來的部分換算成年。
	carry := (month - 1) / 12
	if (month-1)%12 < 0 {
		carry--
	}
	year, month = year+carry, month-carry*12
	base, leap := int64(2415020), int64(1)
	// 只有 null 與 Windows 常數走這一支，其他任何整數都當成 Mac 曆法。
	if calendar == nil || calendar.(int64) == 1900 {
		if year == 1900 && month <= 2 {
			leap = 0
		}
	} else {
		base, leap = 2416481, 0
	}

	if month > 2 {
		month -= 3
	} else {
		month += 9
		year--
	}

	digits := strconv.FormatInt(year, 10)
	century := toInt(slice(digits, 0, 2))
	decade := toInt(slice(digits, 2, 2))
	date := math.Floor(float64(146097*century)/4) + math.Floor(float64(1461*decade)/4) +
		math.Floor(float64(153*month+2)/5) + float64(day+1721119-base+leap)

	var total float64
	switch s := seconds.(type) {
	case int64:
		total = float64(hours*3600 + minutes*60 + s)
	case float64:
		total = float64(hours*3600+minutes*60) + s
	}
	return date + total/86400, nil
}
