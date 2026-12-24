package harness

import "phpport"

func call(args []any) (any, error) {
	return phpport.ConvertHumanReadableSizeToBytes(args[0].(string))
}
