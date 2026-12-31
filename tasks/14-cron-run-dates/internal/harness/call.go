package harness

import (
	"phpport"
	_ "time/tzdata" // 評分的環境沒有時區資料，把它編進程式
)

func call(args []any) (any, error) {
	return phpport.RunDates(args[0].(string), args[1].(string), args[2].(string), args[3].(int64), args[4].(bool), args[5].(bool))
}
