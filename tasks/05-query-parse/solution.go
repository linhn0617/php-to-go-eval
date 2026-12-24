package phpport

// PHP 內建常數的值。
const (
	PHPQueryRFC1738 int64 = 1 // PHP_QUERY_RFC1738
	PHPQueryRFC3986 int64 = 2 // PHP_QUERY_RFC3986
)

// Parse 對應 GuzzleHttp\Psr7\Query::parse。
// urlEncoding 只會是 bool 或 int64。
func Parse(str string, urlEncoding any) (Array, error) {
	panic("not implemented")
}
