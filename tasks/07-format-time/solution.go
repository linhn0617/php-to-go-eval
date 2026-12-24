package phpport

// FormatTime 對應 Symfony\Component\Console\Helper\Helper::formatTime。
// secs 只會是 int64（PHP int）或 float64（PHP float）。
func FormatTime(secs any, precision int64) (string, error) {
	panic("not implemented")
}
