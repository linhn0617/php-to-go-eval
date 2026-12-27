package phpport

import "fmt"

// Merge 對應 Yiisoft\Arrays\ArrayHelper::merge。
// 錯在：比較兩個值時轉成文字，1、"1"、1.0 和 true 的型別差異不見了。
func Merge(arrays ...Array) (Array, error) {
	return doMerge(arrays), nil
}

// phpArray 是保留插入順序的陣列；next 是 $result[] 會拿到的整數鍵（最大整數鍵加一，可以是負數）。
type phpArray struct {
	entries []Entry
	at      map[any]int
	next    int64
	hasInt  bool
}

func (p *phpArray) set(key, value any) {
	if i, ok := p.at[key]; ok {
		p.entries[i].Value = value
		return
	}
	p.at[key] = len(p.entries)
	p.entries = append(p.entries, Entry{Key: key, Value: value})
	if n, ok := key.(int64); ok && (!p.hasInt || n >= p.next) {
		p.next, p.hasInt = n+1, true
	}
}

func doMerge(arrays []Array) Array {
	result := &phpArray{at: map[any]int{}}
	for n, array := range arrays {
		for _, entry := range array.Entries {
			if n == 0 {
				result.set(entry.Key, entry.Value)
				continue
			}
			i, exists := result.at[entry.Key]
			if _, integer := entry.Key.(int64); integer {
				if !exists {
					result.set(entry.Key, entry.Value)
				} else if !identical(result.entries[i].Value, entry.Value) {
					result.set(result.next, entry.Value)
				}
				continue
			}
			if exists {
				old, oldIsArray := result.entries[i].Value.(Array)
				added, addedIsArray := entry.Value.(Array)
				if oldIsArray && addedIsArray {
					result.set(entry.Key, doMerge([]Array{old, added}))
					continue
				}
			}
			result.set(entry.Key, entry.Value)
		}
	}
	return Array{Entries: result.entries}
}

// identical 用文字表示比較兩個值。
func identical(a, b any) bool {
	return fmt.Sprint(a) == fmt.Sprint(b)
}
