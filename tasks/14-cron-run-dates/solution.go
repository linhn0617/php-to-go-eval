package phpport

// RunDates 對應 task.md 裡的 runDates：建立 Cron\CronExpression，再呼叫 getMultipleRunDates。
func RunDates(expression, currentTime, timeZone string, total int64, invert, allowCurrentDate bool) (Array, error) {
	panic("not implemented")
}
