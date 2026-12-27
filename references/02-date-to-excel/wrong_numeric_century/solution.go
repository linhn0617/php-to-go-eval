package phpport

import "math"

// 故意寫錯：世紀與年份用除法取，原函式是切字串。
// FormattedPHPToExcel 對應 PhpOffice\PhpSpreadsheet\Shared\Date::formattedPHPToExcel。
func FormattedPHPToExcel(year, month, day, hours, minutes int64, seconds, calendar any) (float64, error) {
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

	century := year / 100
	decade := year % 100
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
