// Package harness 負責把 PHP 值在 JSON 與 Go 之間轉換。公開測試與評分器用同一份程式。
package harness

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"reflect"
	"strconv"

	"phpport"
)

// Value 是帶型別標記的 PHP 值。整數與浮點數用字串存，避免 JSON 損失精度；
// 不是合法 UTF-8 的字串改用 b64。
type Value struct {
	T   string          `json:"t"`
	V   json.RawMessage `json:"v,omitempty"`
	B64 *string         `json:"b64,omitempty"`
}

// Outcome 是一次呼叫的結果：回傳值或例外，二擇一。
type Outcome struct {
	Return *Value `json:"return,omitempty"`
	Throw  *Throw `json:"throw,omitempty"`
}

// Throw 是例外的類別與訊息。
type Throw struct {
	Class   string `json:"class"`
	Message Value  `json:"message"`
}

// Decode 把 JSON 值轉成 Go 值。
func Decode(v Value) (any, error) {
	text := func() (string, error) {
		var s string
		err := json.Unmarshal(v.V, &s)
		return s, err
	}
	switch v.T {
	case "null":
		return nil, nil
	case "bool":
		var b bool
		err := json.Unmarshal(v.V, &b)
		return b, err
	case "int":
		s, err := text()
		if err != nil {
			return nil, err
		}
		return strconv.ParseInt(s, 10, 64)
	case "float":
		s, err := text()
		if err != nil {
			return nil, err
		}
		return strconv.ParseFloat(s, 64)
	case "str":
		if v.B64 != nil {
			b, err := base64.StdEncoding.DecodeString(*v.B64)
			return string(b), err
		}
		return text()
	case "list":
		var items []Value
		if err := json.Unmarshal(v.V, &items); err != nil {
			return nil, err
		}
		var out phpport.Array
		for i, item := range items {
			d, err := Decode(item)
			if err != nil {
				return nil, err
			}
			out.Entries = append(out.Entries, phpport.Entry{Key: int64(i), Value: d})
		}
		return out, nil
	case "map":
		var pairs [][2]Value
		if err := json.Unmarshal(v.V, &pairs); err != nil {
			return nil, err
		}
		var out phpport.Array
		for _, p := range pairs {
			k, err := Decode(p[0])
			if err != nil {
				return nil, err
			}
			d, err := Decode(p[1])
			if err != nil {
				return nil, err
			}
			out.Entries = append(out.Entries, phpport.Entry{Key: k, Value: d})
		}
		return out, nil
	}
	return nil, fmt.Errorf("unknown type tag %q", v.T)
}

// Normalize 把語意明確的替代寫法（int、[]string、*Array 等）收斂成標準表示法，
// 無法對應到 PHP 值的型別回報錯誤。
func Normalize(v any) (any, error) {
	switch x := v.(type) {
	case nil, bool, int64, float64, string:
		return x, nil
	case phpport.Array:
		var out phpport.Array
		for i, e := range x.Entries {
			k, err := Normalize(e.Key)
			if err != nil {
				return nil, fmt.Errorf("entry %d key: %w", i, err)
			}
			switch k.(type) {
			case int64, string:
			default:
				return nil, fmt.Errorf("entry %d key: type %T is not a PHP array key", i, e.Key)
			}
			d, err := Normalize(e.Value)
			if err != nil {
				return nil, fmt.Errorf("entry %d value: %w", i, err)
			}
			out.Entries = append(out.Entries, phpport.Entry{Key: k, Value: d})
		}
		return out, nil
	case *phpport.Array:
		if x == nil {
			return nil, errors.New("nil *Array")
		}
		return Normalize(*x)
	}
	rv := reflect.ValueOf(v)
	switch rv.Kind() {
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32:
		return rv.Int(), nil
	case reflect.Slice:
		if rv.Type().Elem().Kind() == reflect.Uint8 {
			break
		}
		var out phpport.Array
		for i := 0; i < rv.Len(); i++ {
			d, err := Normalize(rv.Index(i).Interface())
			if err != nil {
				return nil, fmt.Errorf("item %d: %w", i, err)
			}
			out.Entries = append(out.Entries, phpport.Entry{Key: int64(i), Value: d})
		}
		return out, nil
	}
	return nil, fmt.Errorf("Go type %T has no PHP value mapping", v)
}

func raw(v any) json.RawMessage {
	b, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	return b
}

func encodeString(s string) Value {
	b := base64.StdEncoding.EncodeToString([]byte(s))
	return Value{T: "str", B64: &b}
}

// encode 只接受 Normalize 過的值。字串一律用 b64，位元組不會被 JSON 改動。
func encode(v any) Value {
	switch x := v.(type) {
	case nil:
		return Value{T: "null"}
	case bool:
		return Value{T: "bool", V: raw(x)}
	case int64:
		return Value{T: "int", V: raw(strconv.FormatInt(x, 10))}
	case float64:
		return Value{T: "float", V: raw(strconv.FormatFloat(x, 'g', 17, 64))}
	case string:
		return encodeString(x)
	case phpport.Array:
		pairs := make([][2]Value, 0, len(x.Entries))
		for _, e := range x.Entries {
			pairs = append(pairs, [2]Value{encode(e.Key), encode(e.Value)})
		}
		return Value{T: "map", V: raw(pairs)}
	}
	panic(fmt.Sprintf("encode: unnormalized type %T", v))
}

// Invoke 以 JSON 參數呼叫受測函式。error 代表回傳值不符合約定的表示法。
func Invoke(args []Value) (Outcome, error) {
	decoded := make([]any, len(args))
	for i, a := range args {
		d, err := Decode(a)
		if err != nil {
			return Outcome{}, fmt.Errorf("bad case argument %d: %w", i, err)
		}
		decoded[i] = d
	}
	ret, err := call(decoded)
	if err != nil {
		var pe *phpport.PHPException
		if errors.As(err, &pe) {
			if pe == nil {
				return Outcome{}, errors.New("nil *PHPException returned as error")
			}
			return Outcome{Throw: &Throw{Class: pe.Class, Message: encodeString(pe.Message)}}, nil
		}
		return Outcome{}, fmt.Errorf("error of type %T is not *PHPException: %v", err, err)
	}
	norm, err := Normalize(ret)
	if err != nil {
		return Outcome{}, err
	}
	v := encode(norm)
	return Outcome{Return: &v}, nil
}

// SameValue 比較兩個 JSON 值代表的 PHP 值是否相同（型別、鍵順序都要一致）。
func SameValue(a, b Value) (bool, error) {
	x, err := Decode(a)
	if err != nil {
		return false, err
	}
	y, err := Decode(b)
	if err != nil {
		return false, err
	}
	return same(x, y), nil
}

func same(x, y any) bool {
	switch a := x.(type) {
	case float64:
		b, ok := y.(float64)
		return ok && (math.Float64bits(a) == math.Float64bits(b) || (math.IsNaN(a) && math.IsNaN(b)))
	case phpport.Array:
		b, ok := y.(phpport.Array)
		if !ok || len(a.Entries) != len(b.Entries) {
			return false
		}
		for i := range a.Entries {
			if a.Entries[i].Key != b.Entries[i].Key || !same(a.Entries[i].Value, b.Entries[i].Value) {
				return false
			}
		}
		return true
	}
	if _, ok := y.(phpport.Array); ok {
		return false
	}
	return x == y
}

// Show 把 JSON 值轉成方便閱讀的 Go 寫法。
func Show(v Value) string {
	d, err := Decode(v)
	if err != nil {
		return "invalid value: " + err.Error()
	}
	return fmt.Sprintf("%#v", d)
}
