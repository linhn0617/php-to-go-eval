package phpport

// 錯誤實作：不存在的日期（二月三十日）當成一般文字，沒有往後順延。

import (
	"encoding/base64"
	"fmt"
	"math"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

const (
	maxNesting        = 128
	maxAliases        = 128
	phpTrimmed        = " \n\r\t\v\x00"
	loneColon         = `(?<!:):(?!:)` // 原函式拿來當分隔的正規表示式，錯誤訊息裡會原樣印出
	mappingValueStops = ",}\n"
)

var (
	doubleQuoted  = regexp.MustCompile(`^"(?:[^"\\]|\\[^\n])*"`)
	builtInTag    = regexp.MustCompile(`^![^ \t\n\[\]{},]+[ \t]+`)
	anchorName    = regexp.MustCompile(`^&([^ \t,\[\]{}\n]+)[ \t\n\r\v\f]*`)
	constantKey   = regexp.MustCompile(`^!php/(?:const|enum) `)
	tagSpacing    = regexp.MustCompile(`^(![^ \t]*)[ \t]+`)
	octalNumber   = regexp.MustCompile(`^[+-]?0o([0-7_]+)$`)
	digitsOnly    = regexp.MustCompile(`^[+-]?[0-9][0-9_]*$`)
	plainInteger  = regexp.MustCompile(`^-?[0-9]+$`)
	hexNumber     = regexp.MustCompile(`^0x[0-9a-fA-F_]+$`)
	groupedFloat  = regexp.MustCompile(`^[+-]?[0-9][0-9_]*(?:\.[0-9_]+)?$`)
	numericScalar = regexp.MustCompile(`^[ \t\n\r\v\f]*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[ \t\n\r\v\f]*$`)
	floatPrefix   = regexp.MustCompile(`^[ \t\n\r\v\f]*([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)`)
	arrayIndex    = regexp.MustCompile(`^(?:0|-?[1-9][0-9]*)$`)
	base64Text    = regexp.MustCompile(`^[A-Za-z0-9+/]+={0,2}\n?$`)
	timestamp     = regexp.MustCompile(`^([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})(?:(?:[Tt]|[ \t]+)([0-9]{1,2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]*))?(?:[ \t]*(Z|([-+])([0-9]{1,2})(?::([0-9]{2}))?))?)?$`)
	escapeInText  = regexp.MustCompile(`\\(?:x[0-9a-fA-F]{2}|u[dD][89abAB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[^\n])`)
)

var simpleEscapes = map[byte]string{
	'0': "\x00", 'a': "\a", 'b': "\b", 't': "\t", '\t': "\t", 'n': "\n", 'v': "\v", 'f': "\f", 'r': "\r", 'e': "\x1b",
	' ': " ", '"': `"`, '/': "/", '\\': `\`, 'N': "\u0085", '_': "\u00a0", 'L': "\u2028", 'P': "\u2029",
}

// inlineParser 是一次 Parse 的狀態：巢狀層數、具名的值、陣列被別名引用的次數。
type inlineParser struct {
	depth, aliases int
	anchors        map[string]any
}

func Parse(value string) (result any, err error) {
	defer func() {
		thrown := recover()
		if thrown == nil {
			return
		}
		exception, ok := thrown.(*PHPException)
		if !ok {
			panic(thrown)
		}
		result, err = nil, exception
	}()
	value = strings.Trim(value, phpTrimmed)
	if value == "" {
		return "", nil
	}
	p := &inlineParser{anchors: map[string]any{}}
	i := 0
	parseTag(value, &i)
	switch at(value, i) {
	case '[':
		result = p.sequence(value, &i)
		i++
	case '{':
		result = p.mapping(value, &i)
		i++
	default:
		result, _ = p.scalar(value, nil, &i, true)
	}
	rest := from(value, i)
	comment := strings.TrimLeft(rest, " \t\n\v\f\r")
	if rest != "" && (!strings.HasPrefix(comment, "#") || strings.Contains(comment, "\n")) {
		fail(fmt.Sprintf(`Unexpected characters near "%s".`, rest), value)
	}
	return result, nil
}

// fail 丟出 ParseException；行號固定是 1。snippet 是空字串或 "0" 時不印。
func fail(message, snippet string) { failAt(message, " at line 1", snippet) }

func failAt(message, line, snippet string) {
	body, dot := strings.CutSuffix(message, ".")
	body += line
	if snippet != "" && snippet != "0" {
		body += fmt.Sprintf(` (near "%s")`, snippet)
	}
	if dot {
		body += "."
	}
	panic(&PHPException{`Symfony\Component\Yaml\Exception\ParseException`, body})
}

func malformed(text string) { fail(fmt.Sprintf(`Malformed inline YAML string: "%s".`, text), "") }

// at 在範圍外回傳 -1，對應 !isset($s[$i])。
func at(s string, i int) int {
	if i < len(s) {
		return int(s[i])
	}
	return -1
}

func from(s string, i int) string { return s[min(i, len(s)):] }

func isOneOf(c int, set string) bool { return c >= 0 && strings.IndexByte(set, byte(c)) >= 0 }

// until 是 strcspn：從 i 起不含 stops 的長度。
func until(s, stops string, i int) int {
	if n := strings.IndexAny(from(s, i), stops); n >= 0 {
		return n
	}
	return len(from(s, i))
}

func spaces(s, set string, i int) int {
	rest := from(s, i)
	return len(rest) - len(strings.TrimLeft(rest, set))
}

func (p *inlineParser) enter() {
	if p.depth++; p.depth > maxNesting {
		fail(fmt.Sprintf("Maximum nesting depth of %d exceeded.", maxNesting), "")
	}
}

func (p *inlineParser) sequence(text string, i *int) Array {
	p.enter()
	defer func() { p.depth-- }()
	items := []any{}
	*i++
	previous := ""
	for *i < len(text) {
		switch text[*i] {
		case ']':
			return listArray(items)
		case ',':
			if previous == "value" {
				previous = "separator"
			} else {
				items = append(items, nil)
			}
			*i++
			continue
		case ' ':
			*i++
			continue
		}

		tagged := parseTag(text, i)
		anchor := parseAnchor(text, i)
		if anchor != "" && !tagged {
			tagged = parseTag(text, i)
		}
		next := at(text, *i)
		if anchor != "" && (next < 0 || next == ',' || next == ']') {
			p.anchors[anchor] = nil
			items = append(items, nil)
			previous = "value"
			continue
		}
		if next < 0 {
			break
		}

		var value any
		switch next {
		case '[':
			value = p.sequence(text, i)
		case '{':
			value = p.mapping(text, i)
		default:
			value = p.sequenceItem(text, i, tagged)
			*i--
		}
		if anchor != "" {
			p.anchors[anchor] = value
		}
		items = append(items, value)
		previous = "value"
		*i++
	}
	malformed(text)
	return Array{}
}

// sequenceItem 讀一個純量；寫成「鍵: 值」時改當成只有一組的對應表。
func (p *inlineParser) sequenceItem(text string, i *int, tagged bool) any {
	offset := *i
	quoted := isOneOf(at(text, offset), `"'`)
	evaluate := !tagged && !isConstantPair(text[offset:offset+until(text, ",]", offset)])
	stops := []string{",", "]"}
	if quoted {
		stops = append(stops, ":")
	}
	value, wasQuoted := p.scalar(text, stops, i, evaluate)

	if quoted && at(text, *i+spaces(text, " ", *i)) == ':' {
		*i = embeddedEnd(text, offset)
		start := 0
		value = p.mapping("{"+text[offset:min(*i, len(text))]+"}", &start)
	}
	if s, ok := value.(string); ok && !wasQuoted && strings.Contains(s, ": ") &&
		strings.Contains(text[offset:min(*i, len(text))], ": ") {
		if end := embeddedEnd(text, offset); *i < end {
			s += text[*i:min(end, len(text))]
			*i = end
		}
		start := 0
		value = p.mapping("{"+s+"}", &start)
	}
	return value
}

// isConstantPair 判斷 "!php/const X: y"：冒號前面至少一個字元、不是另一個冒號，後面有空白與內容。
func isConstantPair(text string) bool {
	prefix := constantKey.FindString(text)
	if prefix == "" {
		return false
	}
	rest := text[len(prefix):]
	for j := 0; j < len(rest) && rest[j] != ' '; j++ {
		if j == 0 || rest[j] != ':' || rest[j-1] == ':' {
			continue
		}
		if n := spaces(rest, " ", j+1); n > 0 && j+1+n < len(rest) {
			return true
		}
	}
	return false
}

// embeddedEnd 找出內嵌對應表結束的位置。
func embeddedEnd(text string, i int) int {
	var closing []byte
	start := i
	for i < len(text) {
		switch c := text[i]; c {
		case '[', '{':
			closing = append(closing, c+2) // ASCII 裡 [ 與 ]、{ 與 } 都差 2
			i++
			start = i
		case ',':
			if len(closing) == 0 {
				return i
			}
			i++
			start = i
		case ']', '}':
			if len(closing) == 0 || closing[len(closing)-1] != c {
				return i
			}
			closing = closing[:len(closing)-1]
			i++
			start = i
		case '"', '\'', '&', '*':
			end := i
			for i = start; i <= end && i < len(text); {
				i += tokenLength(text, i)
			}
			start = i
		default:
			i += until(text, `,[]{}"'&*`, i)
		}
	}
	return len(text)
}

// tokenLength 是一段空白與冒號、引號字串、錨點或別名，或一般文字的長度。沒有結尾的引號一路算到最後。
func tokenLength(text string, i int) int {
	switch c := text[i]; c {
	case ' ', '\t', ':':
		return spaces(text, " \t:", i)
	case '"', '\'':
		j := i + 1
		for ; j < len(text) && text[j] != c; j++ {
			if c == '"' && text[j] == '\\' {
				j++
			}
		}
		return j + 1 - i
	case '&', '*':
		return 1 + until(text, " \t,[]{}", i+1)
	}
	return until(text, ",:[]{}", i)
}

func (p *inlineParser) mapping(text string, i *int) Array {
	p.enter()
	defer func() { p.depth-- }()
	var output Array
	*i++
	overwrite := false
entries:
	for *i < len(text) {
		switch text[*i] {
		case ' ', ',', '\n':
			*i++
			continue
		case '}':
			return output
		}

		keyAnchor := parseAnchor(text, i)
		if *i >= len(text) {
			break
		}
		key, plain, ok := p.mappingKey(text, i)
		if !ok {
			break
		}
		if keyAnchor != "" {
			p.anchors[keyAnchor] = key
		}
		merge := plain && key == "<<"
		overwrite = overwrite || merge
		*i++

		for *i < len(text) {
			if text[*i] == ' ' || text[*i] == '\n' {
				*i++
				continue
			}
			tagged := parseTag(text, i)
			anchor := parseAnchor(text, i)
			if anchor != "" && !tagged {
				tagged = parseTag(text, i)
			}
			next := at(text, *i)
			if anchor != "" && (next < 0 || isOneOf(next, mappingValueStops)) {
				p.anchors[anchor] = nil
				if !merge {
					output.assign(key, nil, overwrite, text)
				}
				continue entries
			}
			if next < 0 {
				break
			}

			var value any
			switch next {
			case '[':
				value = p.sequence(text, i)
			case '{':
				value = p.mapping(text, i)
			default:
				value, _ = p.scalar(text, []string{",", "}", "\n"}, i, !tagged)
				*i--
			}
			if anchor != "" {
				p.anchors[anchor] = value
			}
			switch {
			case !merge:
				output.assign(key, value, overwrite, text)
			case next == '[':
				for _, item := range value.(Array).Entries {
					parent, ok := item.Value.(Array)
					if !ok {
						fail("Merge items must be arrays.", text)
					}
					output.union(parent)
				}
			default:
				parent, ok := value.(Array)
				if !ok {
					fail("YAML merge keys used with a scalar value instead of an array.", text)
				}
				output.union(parent)
			}
			*i++
			continue entries
		}
	}
	malformed(text)
	return Array{}
}

// mappingKey 讀到鍵後面的冒號為止。plain 表示沒加引號、也不是要先求值的鍵；找不到冒號時 ok 是 false。
func (p *inlineParser) mappingKey(text string, i *int) (key any, plain, ok bool) {
	first := at(text, *i)
	if first == '[' || first == '{' || first == '?' && isOneOf(at(text, *i+1), " \t") {
		fail("Complex mappings are not supported.", text)
	}
	begin := *i
	quoted := isOneOf(first, `"'`)
	stops := []string{":"}
	if quoted || constantKey.MatchString(text[*i:]) {
		stops = append(stops, " ")
	}
	raw, _ := p.scalar(text, stops, i, false)
	name := raw.(string)
	if *i == begin {
		fail("Missing mapping key.", text)
	}
	if !quoted && strings.Contains(name, ",") {
		malformed(text)
	}

	key = name
	constant := name == "!php/const" || name == "!php/enum"
	evaluated := !quoted && (constant || strings.HasPrefix(name, "*") || strings.HasPrefix(name, "!!binary "))
	if evaluated {
		if constant {
			more, _ := p.scalar(text, []string{loneColon}, i, false)
			name += " " + more.(string)
		}
		key, _ = p.evaluate(name)
		switch key.(type) {
		case string, int64:
		case float64:
			fail("Numeric keys are not supported. Quote your evaluable mapping keys instead.", text)
		default:
			fail("Non-string keys are not supported. Quote your evaluable mapping keys instead.", text)
		}
	}
	colon := strings.IndexByte(from(text, *i), ':')
	if colon < 0 {
		return nil, false, false
	}
	*i += colon
	if !quoted && !evaluated && name != "" {
		switch value, _ := p.evaluate(name); v := value.(type) {
		case int64:
		case string:
			if v != name && name[0] == '!' {
				implicitCast(text)
			}
		default:
			implicitCast(text)
		}
	}
	if !quoted && !isOneOf(at(text, *i+1), " ,[]{}\n") {
		fail(`Colons must be followed by a space or an indication character (i.e. " ", ",", "[", "]", "{", "}").`, text)
	}
	return key, !quoted && !evaluated, true
}

func implicitCast(text string) {
	fail("Implicit casting of incompatible mapping keys to strings is not supported. Quote your evaluable mapping keys instead.", text)
}

// find 回傳鍵的位置，並把看起來像整數的字串鍵換成整數。
func (a *Array) find(key any) (any, int) {
	if s, ok := key.(string); ok && arrayIndex.MatchString(s) {
		if n, err := strconv.ParseInt(s, 10, 64); err == nil {
			key = n
		}
	}
	return key, slices.IndexFunc(a.Entries, func(e Entry) bool { return e.Key == key })
}

// assign 對應 isset 的判斷：既有的值是 null 時不算重複，直接在原位置蓋過去。
func (a *Array) assign(key, value any, overwrite bool, text string) {
	key, index := a.find(key)
	switch {
	case index < 0:
		a.Entries = append(a.Entries, Entry{key, value})
	case overwrite || a.Entries[index].Value == nil:
		a.Entries[index].Value = value
	default:
		fail(fmt.Sprintf(`Duplicate key "%v" detected.`, key), text)
	}
}

func (a *Array) union(other Array) {
	for _, entry := range other.Entries {
		if _, index := a.find(entry.Key); index < 0 {
			a.Entries = append(a.Entries, entry)
		}
	}
}

func listArray(items []any) Array {
	var out Array
	for i, item := range items {
		out.Entries = append(out.Entries, Entry{int64(i), item})
	}
	return out
}

func parseAnchor(text string, i *int) string {
	m := anchorName.FindStringSubmatch(from(text, *i))
	if m == nil {
		return ""
	}
	*i += len(m[0])
	return m[1]
}

// parseTag 只有單獨的 "!" 會回傳 true；內建標籤留給 evaluate 處理，其他標籤沒有開啟。
func parseTag(text string, i *int) bool {
	if at(text, *i) != '!' {
		return false
	}
	length := until(text, " \t\n[]{},", *i+1)
	tag := text[*i+1 : *i+1+length]
	after := *i + 1 + length
	after += spaces(text, " \t", after)
	next := at(text, after)
	if tag == "" && (next < 0 || isOneOf(next, "]},")) {
		fail(`Using the unquoted scalar value "!" is not supported. You must quote it.`, text)
	}
	builtIn := strings.HasPrefix(tag, "!")
	if tag != "" && next != '[' && next != '{' &&
		(builtIn || slices.Contains([]string{"str", "php/const", "php/enum", "php/object"}, tag)) {
		return false
	}
	*i = after
	if builtIn {
		fail(fmt.Sprintf(`The built-in tag "!%s" is not implemented.`, tag), text)
	}
	if tag != "" {
		fail(fmt.Sprintf(`Tags support is not enabled. Enable the "Yaml::PARSE_CUSTOM_TAGS" flag to use "!%s".`, tag), text)
	}
	return true
}

// scalar 回傳值，以及這個值是不是加了引號。stops 是 nil 時讀到結尾。
func (p *inlineParser) scalar(text string, stops []string, i *int, evaluate bool) (any, bool) {
	first := at(text, *i)
	if isOneOf(first, `"'`) {
		output := quotedScalar(text, i)
		if stops != nil {
			next := at(text, *i+spaces(text, " \n", *i))
			if next < 0 {
				fail(fmt.Sprintf(`Unexpected end of line, expected one of "%s".`, strings.Join(stops, "")), text)
			}
			if !slices.Contains(stops, string(rune(next))) {
				fail(fmt.Sprintf("Unexpected characters (%s).", text[*i:]), text)
			}
		}
		return output, true
	}

	// 內建標籤後面的引號字串裡可以有分隔字元與註解符號
	protected := 0
	if evaluate && first == '!' {
		if tag := builtInTag.FindString(text[*i:]); tag != "" {
			protected = len(tag) + quotedLength(text[*i+len(tag):])
			if protected == len(tag) {
				protected = 0
			}
		}
	}
	var output string
	switch {
	case stops == nil:
		output = withoutComment(from(text, *i), protected)
		*i = max(*i, len(text))
	case stops[0] == loneColon:
		length := -1
		for j := *i; j < len(text) && text[j] != '\n'; j++ {
			if text[j] == ':' && at(text, j+1) != ':' && (j == 0 || text[j-1] != ':') {
				length = j - *i
				break
			}
		}
		if length < 0 {
			malformed(text)
		}
		output = strings.Trim(text[*i:*i+length], phpTrimmed)
		*i += length
	default:
		characters := strings.Join(stops, "")
		length := protected + until(text, characters+"\n", *i+protected)
		if !isOneOf(at(text, *i+length), characters) {
			malformed(text)
		}
		output = strings.Trim(text[*i:*i+length], phpTrimmed)
		*i += length
	}
	if output != "" && strings.IndexByte("@`|>%", output[0]) >= 0 {
		fail(fmt.Sprintf(`The reserved indicator "%c" cannot start a plain scalar; you need to quote the scalar.`, output[0]), output)
	}
	if evaluate {
		return p.evaluate(output)
	}
	return output, false
}

// withoutComment 去掉前面有空白的 # 之後的內容，連同那段空白；skip 之前的不看。
func withoutComment(text string, skip int) string {
	for j := skip; j < len(text); j++ {
		if text[j] != '#' || j == skip || !isOneOf(int(text[j-1]), " \t") {
			continue
		}
		begin := j
		for begin > 0 && isOneOf(int(text[begin-1]), " \t") {
			begin--
		}
		if begin >= skip {
			return text[:begin]
		}
	}
	return text
}

// quotedLength 回傳開頭那個引號字串的長度，不完整時是 0。原本的樣式不回溯，所以三個連續的單引號不算完整。
func quotedLength(text string) int {
	if !strings.HasPrefix(text, "'") {
		return len(doubleQuoted.FindString(text))
	}
	for i := 1; i < len(text); i++ {
		if text[i] != '\'' {
			continue
		}
		if at(text, i+1) != '\'' {
			return i + 1
		}
		i++
	}
	return 0
}

func quotedScalar(text string, i *int) string {
	length := quotedLength(text[*i:])
	if length == 0 {
		fail(fmt.Sprintf(`Malformed inline YAML string: "%s".`, text[*i:]), text)
	}
	double, body := text[*i] == '"', text[*i+1:*i+length-1]
	*i += length
	if double {
		return escapeInText.ReplaceAllStringFunc(body, unescape)
	}
	return strings.ReplaceAll(body, "''", "'")
}

func unescape(sequence string) string {
	if plain, ok := simpleEscapes[sequence[1]]; ok {
		return plain
	}
	hex := func(digits string) int64 {
		n, _ := strconv.ParseInt(digits, 16, 64)
		return n
	}
	var code int64
	switch {
	case !isOneOf(int(sequence[1]), "xuU"):
		failAt(fmt.Sprintf(`Found unknown escape character "%s".`, sequence), "", "")
	case len(sequence) == 12:
		code = 0x10000 + (hex(sequence[2:6])-0xD800)<<10 + hex(sequence[8:]) - 0xDC00
	default:
		code = hex(sequence[2:])
	}
	if code > utf8.MaxRune || !utf8.ValidRune(rune(code)) {
		failAt(fmt.Sprintf(`Found invalid Unicode escape "%s".`, sequence), "", "")
	}
	return string(rune(code))
}

func (p *inlineParser) evaluate(scalar string) (value any, quoted bool) {
	scalar = strings.Trim(scalar, phpTrimmed)
	if name, ok := strings.CutPrefix(scalar, "*"); ok {
		return p.alias(withoutComment(name, 0)), false
	}
	lower := lowerASCII(scalar)
	switch lower {
	case "null", "", "~":
		return nil, false
	case "true", "false":
		return lower == "true", false
	}
	if scalar[0] == '!' {
		return evaluateTag(tagSpacing.ReplaceAllString(scalar, "$1 "))
	}
	if m := octalNumber.FindStringSubmatch(scalar); m != nil {
		n := fromBase(m[1], 8)
		if scalar[0] == '-' {
			if whole, ok := n.(int64); ok {
				return -whole, false
			}
			return -n.(float64), false
		}
		return n, false
	}
	if !isOneOf(int(scalar[0]), "+-.0123456789") {
		return scalar, false
	}

	if digitsOnly.MatchString(scalar) {
		scalar = strings.TrimPrefix(strings.ReplaceAll(scalar, "_", ""), "+")
	}
	switch {
	case plainInteger.MatchString(scalar):
		// 前面補零、負零、超出範圍的整數都維持字串
		if n, err := strconv.ParseInt(scalar, 10, 64); err == nil && strconv.FormatInt(n, 10) == scalar {
			return n, false
		}
		return scalar, false
	case numericScalar.MatchString(scalar):
		return floatOf(scalar), false
	case hexNumber.MatchString(scalar):
		return fromBase(scalar[2:], 16), false
	case lower == ".inf", scalar == "+.inf", scalar == "+.Inf", scalar == "+.INF":
		return math.Inf(1), false
	case lower == ".nan":
		nan := math.NaN()
		return nan, false
	case lower == "-.inf":
		return math.Inf(-1), false
	case groupedFloat.MatchString(scalar):
		return floatOf(strings.ReplaceAll(scalar, "_", "")), false
	}
	if m := timestamp.FindStringSubmatch(scalar); m != nil && realDate(m) {
		return unixTime(m), false
	}
	return scalar, false
}

func (p *inlineParser) alias(name string) any {
	if name == "" {
		fail("A reference must contain at least one character.", "")
	}
	value, ok := p.anchors[name]
	if !ok {
		fail(fmt.Sprintf(`Reference "%s" does not exist.`, name), name)
	}
	if _, isArray := value.(Array); isArray {
		if p.aliases++; p.aliases > maxAliases {
			fail(fmt.Sprintf("Maximum number of collection aliases (%d) exceeded. This limit can be increased via the Parser constructor.", maxAliases), "")
		}
	}
	return value
}

func evaluateTag(scalar string) (any, bool) {
	tag, rest, spaced := strings.Cut(scalar, " ")
	switch {
	case scalar == "!!str", scalar == "!!binary":
		return "", false
	case tag == "!!str" && spaced:
		if rest == "" || !isOneOf(int(rest[0]), `"'`) {
			return rest, false
		}
		i := len("!!str ")
		text := quotedScalar(scalar, &i)
		if i < len(scalar) {
			fail(fmt.Sprintf(`Unexpected characters near "%s".`, scalar[i:]), scalar)
		}
		return text, true
	case tag == "!" && spaced:
		return rest, false
	case strings.HasPrefix(scalar, "!php/object"), strings.HasPrefix(scalar, "!php/const"), strings.HasPrefix(scalar, "!php/enum"):
		return nil, false
	case tag == "!!float" && spaced:
		return floatOf(rest), false
	case tag == "!!binary" && spaced:
		return binary(rest), false
	}
	failAt(fmt.Sprintf(`The string "%s" could not be parsed as it uses an unsupported built-in tag.`, scalar), " at line 0", scalar)
	return nil, false
}

func binary(scalar string) string {
	data := strings.Map(func(r rune) rune {
		if r == ' ' || '\t' <= r && r <= '\r' {
			return -1
		}
		return r
	}, scalar)
	if data != "" && isOneOf(int(data[0]), `"'`) {
		quoted, i := data, 0
		data = quotedScalar(quoted, &i)
		if i < len(quoted) {
			fail(fmt.Sprintf(`Unexpected characters near "%s".`, quoted[i:]), scalar)
		}
	}
	if data == "" {
		return ""
	}
	if len(data)%4 != 0 {
		fail(fmt.Sprintf("The normalized base64 encoded data (data without whitespace characters) length must be a multiple of four (%d bytes given).", len(data)), scalar)
	}
	if !base64Text.MatchString(data) {
		fail(fmt.Sprintf("The base64 encoded data (%s) contains invalid characters.", data), scalar)
	}
	decoded, err := base64.RawStdEncoding.DecodeString(strings.TrimRight(data, "=\n"))
	if err != nil {
		return ""
	}
	return string(decoded)
}

func floatOf(text string) float64 {
	m := floatPrefix.FindStringSubmatch(text)
	if m == nil {
		return 0
	}
	f, _ := strconv.ParseFloat(m[1], 64)
	return f
}

// fromBase 對應 octdec 與 hexdec：忽略底線，超出 int64 後改用 float 逐位累加。
func fromBase(digits string, base int64) any {
	var whole int64
	var large float64
	overflow := false
	for _, r := range digits {
		if r == '_' {
			continue
		}
		digit, _ := strconv.ParseInt(string(r), 16, 64)
		if !overflow && whole <= (math.MaxInt64-digit)/base {
			whole = whole*base + digit
			continue
		}
		if !overflow {
			overflow, large = true, float64(whole)
		}
		large = float64(large*float64(base)) + float64(digit)
	}
	if overflow {
		return large
	}
	return whole
}

// unixTime 沒寫時區就當成 UTC；有小數秒時回傳 float，只到微秒。日期超出當月時順延。
func unixTime(m []string) any {
	number := func(k int) int {
		n, _ := strconv.Atoi(m[k])
		return n
	}
	seconds := time.Date(number(1), time.Month(number(2)), number(3), number(4), number(5), number(6), 0, time.UTC).Unix()
	offset := int64(number(10)*3600 + number(11)*60)
	if m[9] == "-" {
		offset = -offset
	}
	seconds -= offset
	micros, _ := strconv.Atoi((m[7] + "000000")[:6])
	if micros == 0 {
		return seconds
	}
	return float64(seconds) + float64(micros)/1e6
}

func realDate(m []string) bool {
	_, err := time.Parse("2006-1-2", m[1]+"-"+m[2]+"-"+m[3])
	return err == nil
}

func lowerASCII(s string) string {
	out := []byte(s)
	for i, c := range out {
		if 'A' <= c && c <= 'Z' {
			out[i] = c + 32
		}
	}
	return string(out)
}
