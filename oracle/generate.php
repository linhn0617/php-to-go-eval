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
$dependencyFile = isset($spec['dependency']) ? dirname($sourceFile) . '/dependency.php' : null;
if ($dependencyFile !== null) {
    eval($spec['dependency'] . "\n" . file_get_contents($dependencyFile) . "\n}");
}
eval($spec['before'] . "\n" . file_get_contents($sourceFile) . "\n}");

$call = isset($spec['instance'])
    ? static fn (string $method, mixed ...$rest): mixed => (new $spec['instance']())->$method(...$rest)
    : $spec['call'];

$diagnostics = [];
set_error_handler(static function (int $level, string $message) use (&$diagnostics): bool {
    $diagnostics[] = "$level: $message";
    return true;
});

$results = [];
foreach (json_decode(file_get_contents($casesFile), true, 512, JSON_THROW_ON_ERROR)['cases'] as $case) {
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
        'image' => getenv('ORACLE_IMAGE'),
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
