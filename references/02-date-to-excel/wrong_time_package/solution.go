package phpport

import "time"

// 故意寫錯：改用 time 套件算天數。time.Date 會把超出範圍的月份換算成年，也沒有原公式的字串切片。
func FormattedPHPToExcel(year, month, day, hours, minutes int64, seconds, calendar any) (float64, error) {
	date := time.Date(int(year), time.Month(month), int(day), 0, 0, 0, 0, time.UTC)
	epoch := time.Date(1904, 1, 1, 0, 0, 0, 0, time.UTC)
	windows := calendar == nil || calendar.(int64) == 1900
	if windows {
		epoch = time.Date(1899, 12, 30, 0, 0, 0, 0, time.UTC)
	}
	days := (date.Unix() - epoch.Unix()) / 86400
	if windows && date.Before(time.Date(1900, 3, 1, 0, 0, 0, 0, time.UTC)) {
		days--
	}

	var total float64
	switch s := seconds.(type) {
	case int64:
		total = float64(hours*3600 + minutes*60 + s)
	case float64:
		total = float64(hours*3600+minutes*60) + s
	}
	return float64(days) + total/86400, nil
}
