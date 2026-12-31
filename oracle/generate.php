<?php

declare(strict_types=1);

// 執行原 PHP 函式並把結果輸出成 JSON（stdout）。只在 generate.sh 指定的容器裡執行。
// 用法：php -n generate.php <題目代號> <original.php> <案例 JSON>

namespace PhpToGoEval\Oracle;

// original.php 是上游檔案的逐字節錄（類別的成員），這裡補回原檔的命名空間與類別外殼。
// dependency 是同目錄 dependency.php 的外殼，用在函式會呼叫到另一個類別的時候。
const TASKS = [
    // 實例方法：案例的第一個參數是方法名，其餘才是呼叫引數。
    '01-compare-rules' => [
        'before' => 'declare(strict_types=1); namespace CodeIgniter\Validation; class Rules {',
        'instance' => 'CodeIgniter\Validation\Rules',
    ],
    '02-date-to-excel' => [
        'before' => 'namespace PhpOffice\PhpSpreadsheet\Shared; class Date {',
        'call' => ['PhpOffice\PhpSpreadsheet\Shared\Date', 'formattedPHPToExcel'],
    ],
    '03-size-to-bytes' => [
        'before' => 'declare(strict_types=1); namespace Yiisoft\Strings; use InvalidArgumentException; final class NumericHelper {',
        'call' => ['Yiisoft\Strings\NumericHelper', 'convertHumanReadableSizeToBytes'],
    ],
    '04-truncate' => [
        // RegexpException 原本定義在 exceptions.php，是空的子類別；在這一題的輸入範圍內不會被丟出。
        'dependency' => 'declare(strict_types=1); namespace Nette\Utils; class RegexpException extends \Exception {} final class Callback {',
        'before' => 'declare(strict_types=1); namespace Nette\Utils; use Nette; class Strings {',
        'call' => ['Nette\Utils\Strings', 'truncate'],
    ],
    '05-query-parse' => [
        'before' => 'declare(strict_types=1); namespace GuzzleHttp\Psr7; final class Query {',
        'call' => ['GuzzleHttp\Psr7\Query', 'parse'],
    ],
    '06-array-merge' => [
        'before' => 'declare(strict_types=1); namespace Yiisoft\Arrays; final class ArrayHelper {',
        'call' => ['Yiisoft\Arrays\ArrayHelper', 'merge'],
    ],
    '07-format-time' => [
        'before' => 'namespace Symfony\Component\Console\Helper; abstract class Helper {',
        'call' => ['Symfony\Component\Console\Helper\Helper', 'formatTime'],
    ],
    '08-header-split' => [
        'before' => 'namespace Symfony\Component\HttpFoundation; class HeaderUtils {',
        'call' => ['Symfony\Component\HttpFoundation\HeaderUtils', 'split'],
    ],
    '09-parse-path' => [
        'before' => 'declare(strict_types=1); namespace Yiisoft\Strings; use InvalidArgumentException; final class StringHelper {',
        'call' => ['Yiisoft\Strings\StringHelper', 'parsePath'],
    ],
    '10-fraction-format' => [
        'dependency' => 'namespace PhpOffice\PhpSpreadsheet\Style\NumberFormat; abstract class BaseFormatter {',
        'before' => 'namespace PhpOffice\PhpSpreadsheet\Style\NumberFormat; class FractionFormatter extends BaseFormatter {',
        'call' => ['PhpOffice\PhpSpreadsheet\Style\NumberFormat\FractionFormatter', 'format'],
    ],
    '11-yaml-inline' => [
        // dependency.php 是三個完整的類別，自帶命名空間與外殼。這裡補上它們用到、但沒有節錄的部分：
        // Parser 的兩個常數與 preg_match、Yaml 的常數照抄上游；其餘是空殼（不帶旗標時不會建立 TaggedValue）。
        'dependency' => <<<'PHP'
            namespace Symfony\Component\Yaml\Tag; final class TaggedValue {}
            namespace Symfony\Component\Yaml\Exception; class RuntimeException extends \RuntimeException {}
            namespace Symfony\Component\Yaml;
            use Symfony\Component\Yaml\Exception\ParseException;
            class Yaml {
                public const PARSE_EXCEPTION_ON_INVALID_TYPE = 2;
                public const PARSE_OBJECT = 4;
                public const PARSE_OBJECT_FOR_MAP = 8;
                public const PARSE_DATETIME = 32;
                public const PARSE_CONSTANT = 256;
                public const PARSE_CUSTOM_TAGS = 512;
            }
            class Parser {
                public const DEFAULT_MAX_NESTING_LEVEL = 128;
                public const DEFAULT_MAX_ALIASES_FOR_COLLECTIONS = 128;
                public static function preg_match(string $pattern, string $subject, ?array &$matches = null, int $flags = 0, int $offset = 0): int
                {
                    if (false === $ret = preg_match($pattern, $subject, $matches, $flags, $offset)) {
                        throw new ParseException(preg_last_error_msg());
                    }

                    return $ret;
                }
            }
            PHP,
        'whole_classes' => true,
        'before' => 'namespace Symfony\Component\Yaml; use Symfony\Component\Yaml\Exception\ParseException; use Symfony\Component\Yaml\Tag\TaggedValue; class Inline {',
        // 上游測試的 setUp()：行號從 0 起算，所以例外訊息寫的是第 1 行。
        'init' => ['Symfony\Component\Yaml\Inline', 'initialize', [0, 0]],
        'call' => ['Symfony\Component\Yaml\Inline', 'parse'],
    ],
    '12-multisort' => [
        'dependency' => 'declare(strict_types=1); namespace Yiisoft\Arrays; use Closure; use Throwable; final class ArrayHelper {',
        'before' => 'declare(strict_types=1); namespace Yiisoft\Arrays; use Closure; use InvalidArgumentException; use function array_multisort; use function count; use function is_array; use const SORT_ASC; use const SORT_NUMERIC; use const SORT_REGULAR; final class ArraySorter {',
        // 原函式直接改第一個參數、沒有回傳值；這裡回傳改過的陣列。
        'by_reference' => true,
        'call' => ['Yiisoft\Arrays\ArraySorter', 'multisort'],
    ],
    '13-number-format' => [
        // StringHelper 的三個方法回傳沒有設定過地區時的預設值；FractionFormatter 只在格式含 / 時用到，這一題不會。
        'dependency' => <<<'PHP'
            namespace PhpOffice\PhpSpreadsheet\Shared; class StringHelper {
                public static function getDecimalSeparator(): string { return '.'; }
                public static function getThousandsSeparator(): string { return ','; }
                public static function getCurrencyCode(): string { return '$'; }
            }
            namespace PhpOffice\PhpSpreadsheet\Style; class NumberFormat { const FORMAT_GENERAL = 'General'; }
            namespace PhpOffice\PhpSpreadsheet\Style\NumberFormat;
            use PhpOffice\PhpSpreadsheet\Shared\StringHelper;
            abstract class BaseFormatter {
            PHP,
        'before' => 'namespace PhpOffice\PhpSpreadsheet\Style\NumberFormat; use PhpOffice\PhpSpreadsheet\Shared\StringHelper; use PhpOffice\PhpSpreadsheet\Style\NumberFormat; class NumberFormatter extends BaseFormatter {',
        'call' => ['PhpOffice\PhpSpreadsheet\Style\NumberFormat\NumberFormatter', 'format'],
    ],
    // wrapper 是另外寫的一小段：把物件換成能存進 JSON 的值再呼叫原函式。同一段文字也寫在 task.md。
    '14-cron-run-dates' => [
        'dependency' => 'declare(strict_types=1);',
        'whole_classes' => true,
        'before' => 'declare(strict_types=1); namespace Cron; use DateTime; use DateTimeImmutable; use DateTimeInterface; use DateTimeZone; use Exception; use InvalidArgumentException; use LogicException; use RuntimeException; class CronExpression {',
        'wrapper' => <<<'PHP'
            function runDates(string $expression, string $currentTime, string $timeZone, int $total, bool $invert, bool $allowCurrentDate): array
            {
                $current = (new DateTime($currentTime))->setTimezone(new DateTimeZone($timeZone));
                $dates = (new Cron\CronExpression($expression))->getMultipleRunDates($total, $current, $invert, $allowCurrentDate);

                return array_map(static fn (DateTime $date): string => $date->format('Y-m-d H:i:sP'), $dates);
            }
            PHP,
        'call' => 'runDates',
    ],
    '15-dotenv-parse' => [
        'dependency' => 'namespace Symfony\Component\Dotenv\Exception; interface ExceptionInterface extends \Throwable {}',
        'whole_classes' => true,
        'before' => 'namespace Symfony\Component\Dotenv; use Symfony\Component\Dotenv\Exception\FormatException; use Symfony\Component\Dotenv\Exception\FormatExceptionContext; use Symfony\Component\Process\Exception\ExceptionInterface as ProcessException; use Symfony\Component\Process\Process; final class Dotenv {',
        'wrapper' => <<<'PHP'
            function parseEnv(string $data): array
            {
                foreach (array_keys(getenv()) as $name) {
                    putenv($name);
                }
                $_ENV = $_SERVER = [];

                return (new Symfony\Component\Dotenv\Dotenv())->parse($data);
            }
            PHP,
        'call' => 'parseEnv',
    ],
];

function decode(array $value): mixed
{
    return match ($value['t']) {
        'null' => null,
        'bool' => $value['v'],
        'int' => (int) $value['v'],
        'float' => (float) $value['v'],
        'str' => isset($value['b64']) ? base64_decode($value['b64'], true) : $value['v'],
        'list' => array_map(decode(...), $value['v']),
        'map' => decodeMap($value['v']),
    };
}

// 案例裡的鍵要和 PHP 實際存下的鍵一致（Go 那邊直接用案例裡的鍵），重複或會被 PHP 轉型的鍵視為案例寫錯。
function decodeMap(array $pairs): array
{
    $out = [];
    foreach ($pairs as [$k, $v]) {
        $key = decode($k);
        $before = count($out);
        $out[$key] = decode($v);
        if (count($out) !== $before + 1 || array_key_last($out) !== $key) {
            throw new \LogicException('duplicate or non-canonical array key ' . var_export($key, true));
        }
    }
    return $out;
}

function encode(mixed $value): array
{
    if ($value === null) {
        return ['t' => 'null'];
    }
    if (is_bool($value)) {
        return ['t' => 'bool', 'v' => $value];
    }
    if (is_int($value)) {
        return ['t' => 'int', 'v' => (string) $value];
    }
    if (is_float($value)) {
        return ['t' => 'float', 'v' => sprintf('%.17G', $value)];
    }
    if (is_string($value)) {
        return mb_check_encoding($value, 'UTF-8')
            ? ['t' => 'str', 'v' => $value]
            : ['t' => 'str', 'b64' => base64_encode($value)];
    }
    if (is_array($value)) {
        if (array_is_list($value)) {
            return ['t' => 'list', 'v' => array_map(encode(...), $value)];
        }
        $pairs = [];
        foreach ($value as $k => $v) {
            $pairs[] = [encode($k), encode($v)];
        }
        return ['t' => 'map', 'v' => $pairs];
    }
    throw new \LogicException('unsupported type ' . get_debug_type($value));
}

[, $task, $sourceFile, $casesFile] = $argv;
$spec = TASKS[$task];
$image = getenv('ORACLE_IMAGE'); // 第 15 題的 wrapper 會清掉環境變數，先記下來
$dependencyFile = isset($spec['dependency']) ? dirname($sourceFile) . '/dependency.php' : null;
if ($dependencyFile !== null) {
    eval($spec['dependency'] . "\n" . file_get_contents($dependencyFile) . (isset($spec['whole_classes']) ? '' : "\n}"));
}
eval($spec['before'] . "\n" . file_get_contents($sourceFile) . "\n}");
if (isset($spec['wrapper'])) {
    eval($spec['wrapper']);
}

$call = isset($spec['instance'])
    ? static fn (string $method, mixed ...$rest): mixed => (new $spec['instance']())->$method(...$rest)
    : $spec['call'];
if (isset($spec['by_reference'])) {
    $call = static function (mixed $value, mixed ...$rest) use ($call): mixed {
        $call($value, ...$rest);
        return $value;
    };
}

$diagnostics = [];
set_error_handler(static function (int $level, string $message) use (&$diagnostics): bool {
    $diagnostics[] = "$level: $message";
    return true;
});

$results = [];
foreach (json_decode(file_get_contents($casesFile), true, 512, JSON_THROW_ON_ERROR)['cases'] as $case) {
    if (isset($spec['init'])) {
        [$class, $method, $initial] = $spec['init'];
        $class::$method(...$initial);
    }
    $diagnostics = [];
    $args = array_map(decode(...), $case['args']);
    try {
        $outcome = ['return' => encode($call(...$args))];
    } catch (\Throwable $e) {
        // LogicException 之外的 Error 通常代表案例寫錯（型別不符），由測試檢查例外類別。
        $outcome = ['throw' => ['class' => $e::class, 'message' => encode($e->getMessage())]];
    }
    if ($diagnostics !== []) {
        $outcome['diagnostics'] = $diagnostics;
    }
    if (isset($results[$case['id']])) {
        throw new \LogicException("duplicate case id {$case['id']}");
    }
    $results[$case['id']] = $outcome;
}

$document = [
    'task' => $task,
    'fake' => false,
    'generated_by' => [
        'image' => $image,
        'php_version' => PHP_VERSION,
        'php_int_size' => PHP_INT_SIZE,
        'os' => PHP_OS_FAMILY,
        'machine' => php_uname('m'),
        'precision' => ini_get('precision'),
        'serialize_precision' => ini_get('serialize_precision'),
        'mbstring' => extension_loaded('mbstring'),
        'pcre_version' => PCRE_VERSION,
        'pcre_jit' => ini_get('pcre.jit'),
    ],
    'source_sha256' => hash_file('sha256', $sourceFile),
    ...($dependencyFile !== null ? ['dependency_sha256' => hash_file('sha256', $dependencyFile)] : []),
    'cases_sha256' => hash_file('sha256', $casesFile),
    'results' => $results,
];
$flags = JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES;
$body = [];
foreach ($results as $id => $outcome) {
    $body[] = '        ' . json_encode((string) $id, $flags) . ': ' . json_encode($outcome, $flags);
}
unset($document['results']);
$head = json_encode($document, $flags | JSON_PRETTY_PRINT);
echo substr($head, 0, -2), ",\n    \"results\": {\n", implode(",\n", $body), "\n    }\n}\n";
