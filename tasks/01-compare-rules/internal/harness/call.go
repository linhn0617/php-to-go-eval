package harness

import (
	"fmt"

	"phpport"
)

// args 依序是規則名稱、要檢查的值、規則參數；依名稱分派到對應的函式。
func call(args []any) (any, error) {
	value, param := args[1], args[2].(string)
	switch rule := args[0].(string); rule {
	case "greater_than":
		return phpport.GreaterThan(value, param)
	case "greater_than_equal_to":
		return phpport.GreaterThanEqualTo(value, param)
	case "less_than":
		return phpport.LessThan(value, param)
	case "less_than_equal_to":
		return phpport.LessThanEqualTo(value, param)
	case "in_list":
		return phpport.InList(value, param)
	default:
		return nil, fmt.Errorf("unknown rule %q", rule)
	}
}
