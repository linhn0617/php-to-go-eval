// 故意寫錯：找不到日期時把例外丟出去，而不是回傳目前找到的。
package phpport

import (
	"errors"
	"fmt"
	"math"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// RunDates 對應 task.md 裡的 runDates：建立 Cron\CronExpression，再呼叫 getMultipleRunDates。
func RunDates(expression, currentTime, timeZone string, total int64, invert, allowCurrentDate bool) (Array, error) {
	zone, err := time.LoadLocation(timeZone)
	if err != nil {
		return Array{}, err
	}
	now, err := time.Parse(dateLayout, currentTime)
	if err != nil {
		return Array{}, err
	}
	cron, err := newSchedule(expression, zone)
	if err != nil {
		return Array{}, err
	}
	found, err := cron.several(int(total), now.Unix(), invert, allowCurrentDate)
	if err != nil {
		return Array{}, err
	}
	var out Array
	for n, stamp := range found {
		out.Entries = append(out.Entries, Entry{Key: int64(n), Value: cron.clock.at(stamp).Format(dateLayout)})
	}
	return out, nil
}

const (
	dateLayout    = "2006-01-02 15:04:05-07:00"
	wallLayout    = "2006-01-02 15:04:05"
	maxIterations = 1000
)

// errGiveUp 代表 PHP 的 RuntimeException：getMultipleRunDates 會接住，回傳目前找到的。
var errGiveUp = errors.New("RuntimeException")

func invalid(message string) error {
	return &PHPException{Class: "InvalidArgumentException", Message: message}
}

// ---- PHP 的日期物件 ----
// DateTime 在這裡只是一個時間戳；時區固定，年月日時分與日光節約旗標都能從時間戳推回來。

type wallClock struct{ zone *time.Location }

func (c wallClock) at(stamp int64) time.Time { return time.Unix(stamp, 0).In(c.zone) }

// period 是某一刻適用的時差，以及這個時差從什麼時候開始。
func (c wallClock) period(stamp int64) (offset, since int64) {
	moment := c.at(stamp)
	_, seconds := moment.Zone()
	begin, _ := moment.ZoneBounds()
	if begin.IsZero() {
		return int64(seconds), math.MinInt64
	}
	return int64(seconds), begin.Unix()
}

// resolve 把「當地時間」換成時間戳，照 PHP 內建 timelib 的做法：不存在的時間往後推，
// 出現兩次的時間看原本的日期物件在不在日光節約時間。local 是把當地時間當成 UTC 算出的秒數。
func (c wallClock) resolve(previous, local int64) int64 {
	wasSummer := c.at(previous).IsDST()
	current, _ := c.period(local)
	currentSummer := c.at(local).IsDST()
	actual, since := c.period(local - current)
	if current == actual {
		if current >= 0 && wasSummer && !currentSummer {
			earlier, earlierSince := c.period(local - current - 7200)
			if earlier != actual && local-earlier < since {
				actual, since = earlier, earlierSince
			}
		} else if current <= 0 && currentSummer && !wasSummer {
			later, laterSince := c.period(local - current + 7200)
			if later != actual && local-later >= laterSince {
				actual, since = later, laterSince
			}
		}
	}
	inGap := since != math.MinInt64 && local-actual >= since+(current-actual) && local-actual < since
	if current != actual && !inGap {
		return local - actual
	}
	return local - current
}

// change 改掉年月日時分的其中幾項，超出範圍的會進位。
func (c wallClock) change(stamp int64, edit func(y, m, d, h, i, s *int)) int64 {
	t := c.at(stamp)
	y, month, d := t.Date()
	m, h, i, s := int(month), t.Hour(), t.Minute(), t.Second()
	edit(&y, &m, &d, &h, &i, &s)
	return c.resolve(stamp, time.Date(y, time.Month(m), d, h, i, s, 0, time.UTC).Unix())
}

func (c wallClock) setTime(stamp int64, hour, minute int) int64 {
	return c.change(stamp, func(_, _, _, h, i, s *int) { *h, *i, *s = hour, minute, 0 })
}

func (c wallClock) addDays(stamp int64, days int) int64 {
	return c.change(stamp, func(_, _, d, _, _, _ *int) { *d += days })
}

func daysInMonth(t time.Time) int {
	return time.Date(t.Year(), t.Month()+1, 0, 0, 0, 0, 0, time.UTC).Day()
}

// isoWeekday 是 PHP 的 format('N')：星期一是 1，星期日是 7。
func isoWeekday(t time.Time) int { return (int(t.Weekday())+6)%7 + 1 }

// ---- PHP 的字串與數字 ----

var (
	numericText    = regexp.MustCompile(`^[ \t\n\r\v\f]*[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?[ \t\n\r\v\f]*$`)
	leadingNumber  = regexp.MustCompile(`^[ \t\n\r\v\f]*([+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?)`)
	positiveNumber = regexp.MustCompile(`^[1-9][0-9]*$`)
)

func isNumeric(text string) bool { return numericText.MatchString(text) }

// toInt 是 (int) 轉型：取開頭的數字，沒有就是 0。
func toInt(text string) int {
	m := leadingNumber.FindStringSubmatch(text)
	if m == nil {
		return 0
	}
	if n, err := strconv.ParseInt(m[1], 10, 64); err == nil {
		return int(n)
	}
	f, _ := strconv.ParseFloat(m[1], 64)
	switch {
	case f >= math.MaxInt64:
		return math.MaxInt64
	case f <= math.MinInt64:
		return math.MinInt64
	}
	return int(f)
}

func toFloat(text string) float64 {
	f, _ := strconv.ParseFloat(strings.Trim(text, " \t\n\r\v\f"), 64)
	return f
}

// compareNumber 是整數 <=> 字串：字串不是數字時，改用字串比。
func compareNumber(number int, text string) int {
	if !isNumeric(text) {
		return strings.Compare(strconv.Itoa(number), text)
	}
	return compareFloats(float64(number), toFloat(text))
}

func compareFloats(a, b float64) int {
	switch {
	case a < b:
		return -1
	case a > b:
		return 1
	}
	return 0
}

// compareTexts 是字串 <=> 字串：兩邊都是數字才按數值比。
func compareTexts(a, b string) int {
	if isNumeric(a) && isNumeric(b) {
		return compareFloats(toFloat(a), toFloat(b))
	}
	order := strings.Compare(a, b)
	return order
}

// ---- 欄位 ----

const (
	minuteField = iota
	hourField
	dayField
	monthField
	weekdayField
)

type field struct {
	kind        int
	first, last int
	names       []string // 第 n 個名稱代表 n+1
}

var fields = [...]field{
	{kind: minuteField, first: 0, last: 59},
	{kind: hourField, first: 0, last: 23},
	{kind: dayField, first: 1, last: 31},
	{kind: monthField, first: 1, last: 12, names: strings.Fields("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC")},
	{kind: weekdayField, first: 0, last: 7, names: strings.Fields("MON TUE WED THU FRI SAT SUN")},
}

// literal 把整段剛好是名稱的文字換成數字，其他照舊。
func (f field) literal(text string) string {
	if n := slices.Index(f.names, strings.ToUpper(text)); n >= 0 {
		return strconv.Itoa(n + 1)
	}
	return text
}

// wrapped 是步長超過範圍時，上游用餘數取的那一個值。
func (f field) wrapped(step int) int { return f.first + step%(f.last-f.first+1) }

// validBasic 是 AbstractField::validate。遞迴時呼叫的是子類別的版本。
func (f field) validBasic(value string) bool {
	value = f.literal(value)
	if value == "*" {
		return true
	}
	if strings.Contains(value, ",") {
		for _, item := range strings.Split(value, ",") {
			if !f.valid(item) {
				return false
			}
		}
		return true
	}
	if head, step, ok := strings.Cut(value, "/"); ok {
		if isNumeric(head) || !f.valid(head) || !positiveNumber.MatchString(step) {
			return false
		}
		_, err := strconv.ParseInt(step, 10, 64)
		return err == nil
	}
	if low, high, ok := strings.Cut(value, "-"); ok {
		if strings.Contains(high, "-") {
			return false
		}
		low, high = f.literal(low), f.literal(high)
		return low != "*" && high != "*" && f.valid(low) && f.valid(high)
	}
	if !isNumeric(value) || strings.Contains(value, ".") {
		return false
	}
	n := toInt(value)
	return n >= f.first && n <= f.last
}

func (f field) valid(value string) bool {
	switch f.kind {
	case dayField:
		if strings.Contains(value, ",") && strings.ContainsAny(value, "WL") {
			return false
		}
		if f.validBasic(value) || value == "?" || value == "L" {
			return true
		}
		head, ok := strings.CutSuffix(value, "W")
		return ok && f.valid(head)
	case weekdayField:
		if f.validBasic(value) || value == "?" {
			return true
		}
		if chunks := strings.Split(value, "#"); len(chunks) > 1 {
			nth := toInt(chunks[1])
			if f.validBasic(f.literal(chunks[0])) && isNumeric(chunks[1]) && nth >= 1 && nth <= 5 {
				return true
			}
		}
		head, ok := strings.CutSuffix(value, "L")
		return ok && f.valid(head)
	}
	return f.validBasic(value)
}

// contains 是 AbstractField::isSatisfied。
func (f field) contains(number int, value string) (bool, error) {
	if head, step, ok := strings.Cut(value, "/"); ok {
		return f.containsStep(number, head, toInt(step))
	}
	if low, high, ok := strings.Cut(value, "-"); ok {
		return compareNumber(number, f.literal(low)) >= 0 && compareNumber(number, f.literal(high)) <= 0, nil
	}
	return value == "*" || number == toInt(value), nil
}

func (f field) containsStep(number int, span string, step int) (bool, error) {
	from, to := f.first, f.last
	if span != "*" { // 這裡不換名稱，所以 MON/2 的起點是 0
		low, high, ranged := strings.Cut(span, "-")
		from = toInt(low)
		to = from
		if ranged {
			to = toInt(high)
		}
	}
	if from < f.first || from > f.last || from > to {
		return false, &PHPException{Class: "OutOfRangeException", Message: "Invalid range start requested"}
	}
	if to > f.last {
		return false, &PHPException{Class: "OutOfRangeException", Message: "Invalid range end requested"}
	}
	if step > f.last {
		return number == f.wrapped(step), nil
	}
	return number >= from && number <= to && (number-from)%step == 0, nil
}

// expand 是 AbstractField::getRangeForExpression，只有分鐘與小時會用到，這兩欄沒有名稱。
func (f field) expand(value string) []string {
	span, stepText, stepped := strings.Cut(value, "/")
	low, high, ranged := strings.Cut(span, "-")
	if !stepped && !ranged {
		return []string{value}
	}
	from, to, step := f.first, f.last, 1
	if low != "*" {
		from = toInt(low)
	}
	if ranged {
		to = toInt(high)
	}
	if stepped {
		step = toInt(stepText)
	}
	if step >= f.last {
		return []string{strconv.Itoa(f.wrapped(step))}
	}
	var values []string
	for n := from; n <= to; n += step {
		values = append(values, strconv.Itoa(n))
	}
	return values
}

// target 依目前的數字選出清單裡的下一個（或上一個）值；清單沒有排序，照上游的找法。
func target(values []string, current int, invert bool) int {
	position := 0
	if invert {
		position = len(values) - 1
	}
	for n := 0; n+1 < len(values); n++ {
		low, high := compareNumber(current, values[n]), compareNumber(current, values[n+1])
		if !invert && low >= 0 && high < 0 {
			position = n + 1
			break
		}
		if invert && low > 0 && high <= 0 {
			position = n
			break
		}
	}
	return toInt(values[position])
}

// ---- 排程 ----

type schedule struct {
	clock wallClock
	parts []string
}

var aliases = map[string]string{
	"@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *", "@weekly": "0 0 * * 0",
	"@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *",
}

func newSchedule(expression string, zone *time.Location) (*schedule, error) {
	if full, ok := aliases[strings.ToLower(expression)]; ok {
		expression = full
	}
	parts := strings.FieldsFunc(expression, func(r rune) bool { return strings.ContainsRune(" \t\n\r\v\f", r) })
	if len(parts) < 5 || parts[0] == "?" || parts[1] == "?" || parts[3] == "?" || (parts[2] == "?" && parts[4] == "?") {
		return nil, invalid(expression + " is not a valid CRON expression")
	}
	for n, part := range parts {
		if n >= len(fields) {
			return nil, invalid(fmt.Sprintf("%d is not a valid position", n+1))
		}
		if !fields[n].valid(part) {
			return nil, invalid(fmt.Sprintf("Invalid CRON field value %s at position %d", part, n))
		}
	}
	return &schedule{clock: wallClock{zone}, parts: parts}, nil
}

func (s *schedule) several(total int, now int64, invert, allowCurrent bool) ([]int64, error) {
	var found []int64
	for range total {
		next, err := s.one(now, invert, allowCurrent)
		if err == errGiveUp { // 錯在這裡
			return nil, &PHPException{Class: "RuntimeException", Message: "Impossible CRON expression"}
		}
		if err != nil {
			return nil, err
		}
		allowCurrent, now = false, next
		found = append(found, next)
	}
	return found, nil
}

func (s *schedule) one(now int64, invert, allowCurrent bool) (int64, error) {
	now -= ((now % 60) + 60) % 60
	if s.parts[dayField] != "*" && s.parts[weekdayField] != "*" {
		return s.either(now, invert, allowCurrent)
	}
	next := now
search:
	for range maxIterations {
		for _, kind := range []int{monthField, dayField, weekdayField, hourField, minuteField} {
			part := s.parts[kind]
			if part == "*" {
				continue
			}
			ok, err := s.matches(kind, next, part, invert)
			if err != nil {
				return 0, err
			}
			if !ok {
				next = s.advance(kind, next, part, invert)
				continue search
			}
		}
		if allowCurrent || next != now {
			return next, nil
		}
		next = s.advance(minuteField, next, s.parts[minuteField], invert)
	}
	return 0, errGiveUp
}

// either 處理日與星期都有限制的情況：兩邊各找一次，取比較近的。比的是不含時差的當地時間。
func (s *schedule) either(now int64, invert, allowCurrent bool) (int64, error) {
	var found []int64
	for _, dropped := range []int{weekdayField, dayField} {
		parts := slices.Clone(s.parts)
		parts[dropped] = "*"
		dates, err := (&schedule{clock: s.clock, parts: parts}).several(1, now, invert, allowCurrent)
		if err != nil {
			return 0, err
		}
		kept := dayField + weekdayField - dropped
		if s.parts[kept] != "?" {
			found = append(found, dates...)
		}
	}
	slices.SortStableFunc(found, func(a, b int64) int {
		return strings.Compare(s.clock.at(a).Format(wallLayout), s.clock.at(b).Format(wallLayout))
	})
	if len(found) == 0 {
		return 0, errGiveUp
	}
	if invert {
		return found[len(found)-1], nil
	}
	return found[0], nil
}

func (s *schedule) matches(kind int, stamp int64, part string, invert bool) (bool, error) {
	for _, item := range strings.Split(part, ",") {
		ok, err := s.matchesItem(kind, stamp, item, invert)
		if ok || err != nil {
			return ok, err
		}
	}
	return false, nil
}

func (s *schedule) matchesItem(kind int, stamp int64, value string, invert bool) (bool, error) {
	if value == "?" {
		return true, nil
	}
	f, t := fields[kind], s.clock.at(stamp)
	switch kind {
	case minuteField:
		return f.contains(t.Minute(), value)
	case hourField:
		return s.matchesHour(stamp, value, invert)
	case monthField:
		return f.contains(int(t.Month()), f.literal(value))
	case weekdayField:
		return s.matchesWeekday(stamp, f.literal(value))
	}
	if value == "L" {
		return t.Day() == daysInMonth(t), nil
	}
	if at := strings.Index(value, "W"); at > 0 {
		day, ok := nearestWeekday(t.Year(), t.Month(), toInt(value[:at]))
		if !ok {
			return false, errGiveUp
		}
		return t.Day() == day, nil
	}
	return f.contains(t.Day(), value)
}

// nearestWeekday 回傳幾號。日期超出當月時 PHP 會進位到隔月，但外面只比「幾號」。
func nearestWeekday(year int, month time.Month, day int) (int, bool) {
	goal := time.Date(year, month, day, 0, 0, 0, 0, time.UTC)
	if isoWeekday(goal) < 6 {
		return goal.Day(), true
	}
	limit := daysInMonth(goal)
	for _, shift := range []int{-1, 1, -2, 2} {
		moved := day + shift
		if moved <= 0 || moved > limit {
			continue
		}
		if other := time.Date(year, month, moved, 0, 0, 0, 0, time.UTC); isoWeekday(other) < 6 && other.Month() == month {
			return other.Day(), true
		}
	}
	return 0, false
}

func (s *schedule) matchesWeekday(stamp int64, value string) (bool, error) {
	f, t := fields[weekdayField], s.clock.at(stamp)
	if at := strings.Index(value, "L"); at > 0 {
		wanted := toInt(f.literal(value[:at])) % 7
		return wanted == int(t.Weekday()) && daysInMonth(t)-t.Day() < 7, nil
	}
	if strings.Index(value, "#") > 0 {
		chunks := strings.Split(value, "#")
		if !isNumeric(chunks[1]) { // 後面又接步長或範圍，例如 1#2/2：檢查寫法時會過，執行時才丟例外
			return false, invalid("Hashed weekdays must be numeric, " + chunks[1] + " given")
		}
		if chunks[0] == "0" {
			chunks[0] = "7"
		}
		wanted, nth := toInt(f.literal(chunks[0])), toInt(chunks[1])
		if isoWeekday(t) != wanted {
			return false, nil
		}
		day, count := 1, 0
		for last := daysInMonth(t); day <= last; day++ {
			moved := s.clock.change(stamp, func(_, _, d, _, _, _ *int) { *d = day })
			if isoWeekday(s.clock.at(moved)) == wanted {
				if count++; count >= nth {
					break
				}
			}
		}
		return t.Day() == day, nil
	}
	if chunks := strings.Split(value, "-"); len(chunks) > 1 {
		if chunks[0] == "7" {
			chunks[0] = "0"
		} else if chunks[1] == "0" {
			chunks[1] = "7"
		}
		value = strings.Join(chunks, "-")
	}
	// 寫法裡出現 7 時星期日算 7，否則算 0。
	number := int(t.Weekday())
	if strings.Contains(value, "7") {
		number = isoWeekday(t)
	}
	return f.contains(number, value)
}

func (s *schedule) matchesHour(stamp int64, value string, invert bool) (bool, error) {
	f, hour := fields[hourField], s.clock.at(stamp).Hour()
	ok, err := f.contains(hour, value)
	if ok || err != nil {
		return ok, err
	}
	if _, since := s.clock.period(stamp); since <= stamp-3600 {
		return false, nil
	}
	// 剛換過時差：被跳過的那個小時，算在換完之後的第一個小時頭上。
	before, _ := s.clock.period(stamp - 3600)
	after, _ := s.clock.period(stamp + 3600)
	switch change := after - before; {
	case change >= 3600:
		return f.contains(hour-1, value)
	case !invert && change <= -3600:
		return f.contains(hour+1, value)
	}
	return false, nil
}

func (s *schedule) advance(kind int, stamp int64, part string, invert bool) int64 {
	switch kind {
	case minuteField:
		return s.advanceMinute(stamp, part, invert)
	case hourField:
		return s.advanceHour(stamp, part, invert)
	case monthField:
		if invert {
			stamp = s.clock.change(stamp, func(_, _, d, _, _, _ *int) { *d = 0 })
		} else {
			stamp = s.clock.change(stamp, func(_, m, d, _, _, _ *int) { *m, *d = *m+1, 1 })
		}
	default:
		if invert {
			stamp = s.clock.addDays(stamp, -1)
		} else {
			stamp = s.clock.addDays(stamp, 1)
		}
	}
	if invert {
		return s.clock.setTime(stamp, 23, 59)
	}
	return s.clock.setTime(stamp, 0, 0)
}

func (s *schedule) advanceMinute(stamp int64, part string, invert bool) int64 {
	if part == "*" { // 沒有限制的欄位在上游是 null
		if invert {
			return stamp - 60
		}
		return stamp + 60
	}
	items := strings.Split(part, ",")
	slices.SortStableFunc(items, compareTexts)
	var values []string
	for _, one := range items {
		values = append(values, fields[minuteField].expand(one)...)
	}
	minute := s.clock.at(stamp).Minute()
	goal := target(values, minute, invert)
	if invert {
		if minute <= goal {
			stamp -= int64(minute+1) * 60
			minute = s.clock.at(stamp).Minute()
		}
		return stamp - int64(minute-goal)*60
	}
	if minute >= goal {
		stamp += int64(60-minute) * 60
		if minute = s.clock.at(stamp).Minute(); minute > goal {
			return stamp
		}
	}
	return stamp + int64(goal-minute)*60
}

func (s *schedule) advanceHour(stamp int64, part string, invert bool) int64 {
	c, original := s.clock, stamp
	var values []string
	for _, item := range strings.Split(part, ",") {
		values = append(values, fields[hourField].expand(item)...)
	}
	start := c.at(stamp)
	hour, day := start.Hour(), start.Day()
	goal := target(values, hour, invert)
	offset, _ := c.period(stamp)

	// 先跳到隔天零點（或前一天最後一小時），途中換過時差就補回來。
	cross := func(hours, wantedDay, wantedHour int) {
		stamp += int64(hours) * 3600
		if t := c.at(stamp); t.Day() != wantedDay && t.Hour() != wantedHour {
			changed, _ := c.period(stamp)
			stamp += offset - changed
		}
		hour = c.at(stamp).Hour()
	}
	if !invert && hour >= goal {
		cross(24-hour, day+1, 0)
	} else if invert && hour <= goal {
		cross(-hour-1, day-1, 23)
	}
	stamp += int64(goal-hour) * 3600
	if !start.IsDST() && c.at(stamp).IsDST() {
		stamp -= 3600
	}

	minute := 0
	if invert {
		minute = 59
	}
	stamp = c.setTime(stamp, c.at(stamp).Hour(), minute)
	if !invert && stamp <= original {
		stamp += 3600
	} else if invert && stamp >= original {
		stamp -= 3600
	}

	if reached := c.at(stamp).Hour(); invert && (reached == goal-1 || (reached == 23 && goal == 0)) {
		stamp += 3600
		if c.at(stamp).Hour() != goal {
			stamp = c.setTime(stamp, goal, 59)
		}
	}
	return stamp
}
