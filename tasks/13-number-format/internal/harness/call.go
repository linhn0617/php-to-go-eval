package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.Format(args[0], args[1].(string))
}
