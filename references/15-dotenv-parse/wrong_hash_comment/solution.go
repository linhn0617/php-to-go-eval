// 故意寫錯：等號後面的井字號一律當成註解。
package phpport

import (
	"fmt"
	"regexp"
	"strings"
)

// Parse 對應 Symfony\Component\Dotenv\Dotenv::parse，只有第一個參數，$path 用預設值 ".env"。
func Parse(data string) (out Array, err error) {
	p := &envParser{data: strings.NewReplacer("\r\n", "\n", "\r", "\n").Replace(data), line: 1}
	defer func() {
		if failure := recover(); failure != nil {
			thrown, ok := failure.(*PHPException)
			if !ok {
				panic(failure)
			}
			out, err = Array{}, thrown
		}
	}()
	p.skipEmptyLines()
	for p.at < len(p.data) {
		name := p.name()
		value := ""
		if p.at < len(p.data) {
			value = p.resolve(p.value())
		}
		p.assign(name, value)
	}
	return p.values, nil
}

// literalDollar 標記不會展開的 $，最後才換回來。
const literalDollar = "\x00"

type envParser struct {
	data   string
	at     int // 位元組位置
	line   int
	values Array
}

func (p *envParser) assign(name, value string) {
	for n := range p.values.Entries {
		if p.values.Entries[n].Key == name {
			p.values.Entries[n].Value = value
			return
		}
	}
	p.values.Entries = append(p.values.Entries, Entry{Key: name, Value: value})
}

func (p *envParser) lookup(name string) string {
	for _, entry := range p.values.Entries {
		if entry.Key == name {
			return entry.Value.(string)
		}
	}
	return ""
}

func (p *envParser) fail(message string) {
	before := strings.ReplaceAll(p.data[max(0, p.at-20):p.at], "\n", `\n`)
	after := strings.ReplaceAll(p.data[p.at:min(len(p.data), p.at+20)], "\n", `\n`)
	panic(&PHPException{
		Class: `Symfony\Component\Dotenv\Exception\FormatException`,
		Message: fmt.Sprintf("%s in \".env\" at line %d.\n...%s%s...\n%s^ line %d offset %d",
			message, p.line, before, after, strings.Repeat(" ", len(before)+2), p.line, p.at),
	})
}

// peek 回傳目前位置之後第 n 個位元組，超出結尾時是 0（輸入不含 NUL）。
func (p *envParser) peek(n int) byte {
	if p.at+n < len(p.data) {
		return p.data[p.at+n]
	}
	return 0
}

func (p *envParser) move(size int) {
	p.line += strings.Count(p.data[p.at:p.at+size], "\n")
	p.at += size
}

// skipEmptyLines 跳過空白、換行與註解。
func (p *envParser) skipEmptyLines() {
	for {
		size := spanOf(p.data[p.at:], " \t\n\r\v\f")
		if p.peek(size) == '#' {
			size += lineLength(p.data[p.at+size:])
		}
		if size == 0 {
			return
		}
		p.move(size)
	}
}

func spanOf(text, set string) int { return len(text) - len(strings.TrimLeft(text, set)) }

func lineLength(text string) int {
	if n := strings.IndexByte(text, '\n'); n >= 0 {
		return n
	}
	return len(text)
}

// 變數名只有 ASCII。Go 的 (?i) 會讓 k 也對上 U+212A，所以大小寫都寫出來。
const namePattern = `_*[A-Za-z][A-Za-z0-9_]*`

var (
	declaredName = regexp.MustCompile(`^(export[ \t]+)?(` + namePattern + `)`)
	leadingName  = regexp.MustCompile(`^` + namePattern)
	trailingName = regexp.MustCompile(`\$(` + namePattern + `)$`)
	nameAhead    = regexp.MustCompile(`^\$\{?` + namePattern)
	backslashed  = regexp.MustCompile(`\\+\$`)
	anySpace     = regexp.MustCompile(`[ \t\n\r\v\f]`)
)

func (p *envParser) name() string {
	m := declaredName.FindStringSubmatch(p.data[p.at:])
	if m == nil {
		p.fail("Invalid character in variable name")
	}
	p.move(len(m[0]))
	switch p.peek(0) {
	case 0, '\n', '#':
		if m[1] != "" {
			p.fail("Unable to unset an environment variable")
		}
		p.fail("Missing = in the environment variable declaration")
	case ' ', '\t':
		p.fail("Whitespace characters are not supported after the variable name")
	case '=':
	default:
		p.fail("Missing = in the environment variable declaration")
	}
	p.at++
	return m[2]
}

// emptyValue 判斷等號後面是不是只有空白與註解，回傳要跳過的長度。
// 沒有空白、後面也沒有其他字的 #xxx 不是註解，是值。
func emptyValue(rest string) (int, bool) {
	rest = rest[:lineLength(rest)]
	if strings.HasPrefix(rest, "#") {
		return len(rest), true // 錯在這裡
	}
	if strings.HasPrefix(rest, "#") {
		word := rest
		if n := strings.IndexAny(rest, " \t\r\v\f'\""); n >= 0 {
			word = rest[:n]
		}
		tail := strings.TrimLeft(rest[len(word):], " \t")
		if tail == "" || tail[0] == '#' {
			return 0, false
		}
	}
	trimmed := strings.TrimLeft(rest, " \t")
	return len(rest), trimmed == "" || trimmed[0] == '#'
}

func (p *envParser) value() string {
	if size, ok := emptyValue(p.data[p.at:]); ok {
		p.move(size)
		p.skipEmptyLines()
		return ""
	}
	if c := p.peek(0); c == ' ' || c == '\t' {
		p.fail("Whitespace are not supported before the value")
	}
	value := ""
	for {
		switch p.peek(0) {
		case '\'':
			value = join(value, p.singleQuoted())
		case '"':
			value = join(value, p.doubleQuoted())
		default:
			value = join(value, p.unquoted())
		}
		if c := p.peek(0); c == 0 || c == '\n' || c == '#' && p.data[p.at-1] != '\'' && p.data[p.at-1] != '"' {
			break
		}
	}
	p.skipEmptyLines()
	return value
}

func (p *envParser) singleQuoted() string {
	size := strings.IndexByte(p.data[p.at+1:], '\'')
	if size < 0 {
		p.at = len(p.data)
		p.fail("Missing quote to end the value")
	}
	text := p.data[p.at+1 : p.at+1+size]
	p.move(size + 2)
	return strings.NewReplacer(`\`, `\\`, "$", literalDollar).Replace(text)
}

func (p *envParser) doubleQuoted() string {
	p.at++
	size := 0
	for ; ; size++ {
		c := p.peek(size)
		if c == 0 {
			p.at = len(p.data) // 行號停在開頭那一行
			p.fail("Missing quote to end the value")
		}
		if c == '"' {
			break
		}
		if c == '\\' && p.peek(size+1) != 0 {
			size++
		}
	}
	text := p.data[p.at : p.at+size]
	p.move(size + 1)
	return protectDollars(strings.NewReplacer(`\\`, `\\`, `\"`, `"`, `\r`, "\r", `\n`, "\n").Replace(text))
}

func (p *envParser) unquoted() string {
	var b strings.Builder
	for {
		c := p.peek(0)
		if c == 0 || c == '\n' || c == '"' || c == '\'' {
			break
		}
		if last := p.data[p.at-1]; c == '#' && b.Len() > 0 && (last == ' ' || last == '\t') {
			break
		}
		if next := p.peek(1); c == '\\' && (next == '"' || next == '\'' || next == '\\') {
			p.at++
			if c = next; next == '\\' {
				b.WriteByte('\\')
			}
		}
		b.WriteByte(c)
		if c == '$' && p.peek(1) == '(' {
			p.at++
			b.WriteString("(" + p.nested() + ")")
		}
		p.at++
	}
	text := strings.TrimRight(b.String(), " \t\n\r\v")
	if anySpace.MatchString(text) && !strings.Contains(text, "$") {
		p.fail("A value containing spaces must be surrounded by quotes")
	}
	return protectDollars(text)
}

// nested 從左括號讀到對應的右括號，回傳中間的內容，停在右括號上。
func (p *envParser) nested() string {
	var b strings.Builder
	for p.at++; ; p.at++ {
		switch c := p.peek(0); c {
		case 0, '\n':
			p.fail("Missing closing parenthesis.")
		case ')':
			return b.String()
		case '(':
			b.WriteString("(" + p.nested() + ")")
		default:
			b.WriteByte(c)
		}
	}
}

// protectDollars 把前面有奇數個反斜線的 $ 標成不展開，並拿掉跳脫它的那一個。
func protectDollars(text string) string {
	return backslashed.ReplaceAllStringFunc(text, func(m string) string {
		if len(m)%2 == 0 {
			return m[:len(m)-2] + literalDollar
		}
		return m
	})
}

// join 接上下一段，並讓前一段結尾的變數名不會和後面的字連在一起。
func join(value, segment string) string {
	if segment == "" || !strings.Contains(value, "$") {
		return value + segment
	}
	for _, pair := range []string{"()", "{}"} {
		if at := strings.Index(value, "$"+pair[:1]); at >= 0 &&
			strings.Count(value[at:], pair[:1]) > strings.Count(value[at:], pair[1:]) {
			return value + segment
		}
	}
	value = trailingName.ReplaceAllString(value, "$${${1}}")
	if head, ok := strings.CutSuffix(value, "$"); ok {
		if c := segment[0] | 0x20; c >= 'a' && c <= 'z' || strings.IndexByte("_{(", segment[0]) >= 0 {
			value = head + literalDollar
		}
	}
	return value + segment
}

func (p *envParser) resolve(value string) string {
	value = strings.ReplaceAll(p.expand(unescapeCommands(value)), `\\`, `\`)
	return strings.ReplaceAll(value, literalDollar, "$")
}

// unescapeCommands 對應 resolveCommands：前面有奇數個反斜線的 $(...) 不執行，只去掉一個反斜線。
// 會真的執行的（偶數個反斜線）不在題目範圍內，原樣留著。
func unescapeCommands(value string) string {
	var b strings.Builder
	for at := 0; at < len(value); {
		slashes := spanOf(value[at:], `\`)
		rest := value[at+slashes:]
		if slashes%2 == 1 && strings.HasPrefix(rest, "$") {
			if size := parenthesized(rest[1:]); size > 0 {
				b.WriteString(value[at+1 : at+slashes+1+size])
				at += slashes + 1 + size
				continue
			}
		}
		size := max(slashes, 1)
		b.WriteString(value[at : at+size])
		at += size
	}
	return b.String()
}

// parenthesized 回傳開頭那組成對括號的長度；不成對、或有哪一層是空的，就是 0。
func parenthesized(text string) int {
	if !strings.HasPrefix(text, "(") {
		return 0
	}
	for at := 1; at < len(text); {
		size := 1
		switch text[at] {
		case ')':
			if at == 1 {
				return 0
			}
			return at + 1
		case '(':
			if size = parenthesized(text[at:]); size == 0 {
				return 0
			}
		}
		at += size
	}
	return 0
}

// expand 對應 resolveVariables：從左到右找 $，連同它前面整串反斜線一起處理。
func (p *envParser) expand(value string) string {
	var b strings.Builder
	for at := 0; at < len(value); {
		slashes := spanOf(value[at:], `\`)
		rest := value[at+slashes:]
		if !strings.HasPrefix(rest, "$") || strings.HasPrefix(rest, "$(") {
			size := max(slashes, 1)
			b.WriteString(value[at : at+size])
			at += size
			continue
		}
		size, text := p.reference(rest, slashes%2 == 1)
		if slashes%2 == 1 {
			b.WriteString(value[at+1 : at+slashes])
		} else {
			b.WriteString(value[at : at+slashes])
		}
		b.WriteString(text)
		at += slashes + size
	}
	return b.String()
}

// reference 處理開頭的 $，回傳用掉幾個位元組與換成什麼。
func (p *envParser) reference(text string, escaped bool) (int, string) {
	size := 1
	braced := strings.HasPrefix(text[size:], "{")
	if braced {
		size++
	}
	name := leadingName.FindString(text[size:])
	if name == "" {
		if !escaped && nameAhead.MatchString(text[size:]) {
			return size, literalDollar + text[1:size]
		}
		return size, text[:size]
	}
	size += len(name)
	fallback := defaultValue(text[size:])
	size += len(fallback)
	closed := strings.HasPrefix(text[size:], "}")
	if closed {
		size++
	}
	if escaped {
		return size, text[:size]
	}
	if braced && !closed {
		p.fail("Unclosed braces on variable expansion")
	}
	value := strings.NewReplacer(`\`, `\\`, "$", literalDollar).Replace(p.lookup(name))
	if value == "" && fallback != "" {
		if n := strings.IndexAny(fallback, `'"{$`); n >= 0 {
			p.fail(fmt.Sprintf("Unsupported character \"%c\" found in the default value of variable \"$%s\".", fallback[n], name))
		}
		value = fallback[2:]
		if fallback[1] == '=' {
			p.assign(name, strings.ReplaceAll(strings.ReplaceAll(value, literalDollar, "$"), `\\`, `\`))
		}
	}
	if closed && !braced {
		value += "}"
	}
	return size, value
}

// defaultValue 取出 :-xxx 或 :=xxx，到第一個不屬於內層 ${...} 的右大括號為止。
func defaultValue(text string) string {
	if !strings.HasPrefix(text, ":-") && !strings.HasPrefix(text, ":=") {
		return ""
	}
	at := 2
	for at < len(text) && text[at] != '}' {
		at += max(1, balanced(text[at:]))
	}
	return text[:at]
}

// balanced 回傳開頭那個 ${...} 的長度，裡面的 ${ 都要有對應的右大括號；不成對時回傳 0。
func balanced(text string) int {
	if !strings.HasPrefix(text, "${") {
		return 0
	}
	for at := 2; at < len(text); {
		if text[at] == '}' {
			return at + 1
		}
		if !strings.HasPrefix(text[at:], "${") {
			at++
			continue
		}
		inner := balanced(text[at:])
		if inner == 0 {
			return 0
		}
		at += inner
	}
	return 0
}
