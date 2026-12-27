package phpport

// FormattedPHPToExcel 對應 PhpOffice\PhpSpreadsheet\Shared\Date::formattedPHPToExcel。
// seconds 只會是 int64（PHP int）或 float64（PHP float）；calendar 只會是 nil 或 int64。
func FormattedPHPToExcel(year, month, day, hours, minutes int64, seconds, calendar any) (float64, error) {
	panic("not implemented")
}
