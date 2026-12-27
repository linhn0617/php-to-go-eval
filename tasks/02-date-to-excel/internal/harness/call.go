package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.FormattedPHPToExcel(args[0].(int64), args[1].(int64), args[2].(int64),
		args[3].(int64), args[4].(int64), args[5], args[6])
}
