import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import time
import sys
import tempfile
import uuid
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import grade  # noqa: E402
import make_fake_answers  # noqa: E402

FAKE = ROOT / "tests" / "fixtures"


def solution(task, name):
    return (ROOT / "references" / task / name / "solution.go").read_bytes()


def repo_snapshot():
    """repo 內每個檔案的雜湊，用來確認受測程式沒有動到任何東西。"""
    skipped = {".git", "__pycache__", "checklist"}
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for top in ROOT.iterdir() if top.name not in skipped
            for p in ([top] if top.is_file() else top.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def containers(run_id):
    return grade.Sandbox.docker("ps", "-aq", "--filter", f"label={grade.LABEL}={run_id}").split()


def reference_names():
    return sorted(str(p.parent.relative_to(ROOT / "references")) for p in (ROOT / "references").glob("*/*/solution.go"))


EXPECTED = {
    "01-compare-rules/correct": (True, set(), set()),
    "01-compare-rules/wrong_bool_word": (False, {grade.MISMATCH}, {"bool_cast"}),
    "01-compare-rules/wrong_compare_as_float": (False, {grade.MISMATCH}, {"large_integer"}),
    "01-compare-rules/wrong_exponent_threshold": (False, {grade.MISMATCH}, {"float_cast"}),
    "01-compare-rules/wrong_leading_number_limit": (False, {grade.MISMATCH}, {"string_fallback"}),
    "01-compare-rules/wrong_null_as_empty": (False, {grade.MISMATCH}, {"null_value"}),
    "01-compare-rules/wrong_parse_float_numeric": (False, {grade.MISMATCH}, {"numeric_whitespace", "numeric_syntax"}),
    "01-compare-rules/wrong_shortest_float": (False, {grade.MISMATCH}, {"float_cast"}),
    "01-compare-rules/wrong_skip_empty_items": (False, {grade.MISMATCH}, {"bool_cast", "list_split"}),
    "01-compare-rules/wrong_trim_space": (False, {grade.MISMATCH}, {"trim_chars"}),
    "02-date-to-excel/correct": (True, set(), set()),
    "02-date-to-excel/wrong_calendar_fallback": (False, {grade.MISMATCH}, {"calendar_other"}),
    "02-date-to-excel/wrong_leap_by_date": (False, {grade.MISMATCH}, {"before_1900", "year_digits"}),
    "02-date-to-excel/wrong_normalized_month": (
        False, {grade.MISMATCH}, {"leap_1900", "before_1900", "month_overflow"}),
    "02-date-to-excel/wrong_numeric_century": (False, {grade.MISMATCH}, {"year_digits"}),
    "02-date-to-excel/wrong_split_time": (False, {grade.MISMATCH}, {"time_fraction"}),
    "02-date-to-excel/wrong_time_package": (
        False, {grade.MISMATCH}, {"leap_1900", "before_1900", "month_overflow", "year_digits"}),
    "02-date-to-excel/wrong_truncating_division": (
        False, {grade.MISMATCH}, {"month_overflow", "year_digits"}),
    "03-size-to-bytes/correct": (True, set(), set()),
    "03-size-to-bytes/wrong_digit_after_dot": (False, {grade.MISMATCH}, {"numeric_syntax"}),
    "03-size-to-bytes/wrong_hex_float": (False, {grade.MISMATCH}, {"numeric_syntax"}),
    "03-size-to-bytes/wrong_integer_multiply": (False, {grade.MISMATCH}, {"large_integer"}),
    "03-size-to-bytes/wrong_lowercase_exponent": (False, {grade.MISMATCH}, {"numeric_syntax"}),
    "03-size-to-bytes/wrong_regexp_space": (False, {grade.MISMATCH}, {"numeric_padding"}),
    "03-size-to-bytes/wrong_parse_float_numeric": (
        False, {grade.MISMATCH}, {"numeric_padding", "numeric_syntax", "large_integer"}),
    "03-size-to-bytes/wrong_regex_split": (
        False, {grade.MISMATCH},
        {"numeric_padding", "postfix_window", "numeric_syntax", "multibyte_input", "large_integer"}),
    "03-size-to-bytes/wrong_round": (False, {grade.MISMATCH}, {"fraction_truncation"}),
    "03-size-to-bytes/wrong_trim_input": (False, {grade.MISMATCH}, {"postfix_window", "multibyte_input"}),
    "04-truncate/correct": (True, set(), set()),
    "04-truncate/wrong_ascii_space": (False, {grade.MISMATCH}, {"non_ascii_spaces"}),
    "04-truncate/wrong_break_at_zero": (False, {grade.MISMATCH}, {"break_position_edges"}),
    "04-truncate/wrong_empty_guard": (False, {grade.MISMATCH}, {"nothing_to_shorten_below_one"}),
    "04-truncate/wrong_no_dotall": (False, {grade.MISMATCH}, {"line_breaks_inside"}),
    "04-truncate/wrong_regexp_repeat": (False, {grade.PANIC}, {"long_text_large_limit"}),
    "04-truncate/wrong_unicode_punct": (False, {grade.MISMATCH}, {"wide_punctuation", "codepoint_cut"}),
    "05-query-parse/correct": (True, set(), set()),
    "05-query-parse/wrong_loose_int_key": (False, {grade.MISMATCH}, {"string_numeric_key"}),
    "05-query-parse/wrong_net_url": (
        False, {grade.MISMATCH, grade.NONDETERMINISTIC},
        {"integer_key", "string_numeric_key", "null_vs_empty", "empty_segment", "malformed_percent",
         "separator", "plus_sign", "duplicate_key"}),
    "05-query-parse/wrong_signed_hex": (False, {grade.MISMATCH}, {"malformed_percent"}),
    "05-query-parse/wrong_unescape_fallback": (False, {grade.MISMATCH}, {"malformed_percent"}),
    "06-array-merge/correct": (True, set(), set()),
    "06-array-merge/wrong_append_new_key": (
        False, {grade.MISMATCH}, {"int_key_kept", "collision_next_index", "negative_keys"}),
    "06-array-merge/wrong_dedupe_anywhere": (False, {grade.MISMATCH}, {"strict_identity", "value_at_other_key"}),
    "06-array-merge/wrong_loose_equal": (
        False, {grade.MISMATCH}, {"strict_identity", "signed_zero", "array_identity"}),
    "06-array-merge/wrong_next_from_zero": (False, {grade.MISMATCH}, {"negative_keys", "nested_merge"}),
    "06-array-merge/wrong_next_is_length": (
        False, {grade.MISMATCH}, {"collision_next_index", "negative_keys", "array_identity", "nested_merge"}),
    "06-array-merge/wrong_numeric_string_key": (False, {grade.MISMATCH}, {"literal_string_key"}),
    "06-array-merge/wrong_recurse_int_keys": (False, {grade.MISMATCH}, {"array_identity"}),
    "06-array-merge/wrong_unordered_equal": (False, {grade.MISMATCH}, {"array_identity"}),
    "07-format-time/correct": (True, set(), set()),
    "07-format-time/wrong_count_nonzero": (
        False, {grade.MISMATCH}, {"zero_unit_in_window", "precision_range"}),
    "07-format-time/wrong_negative_precision_empty": (False, {grade.MISMATCH}, {"precision_range"}),
    "07-format-time/wrong_negative_clamped": (False, {grade.MISMATCH}, {"negative"}),
    "07-format-time/wrong_round": (
        False, {grade.MISMATCH}, {"float_truncation", "sub_millisecond", "negative"}),
    "08-header-split/correct": (True, set(), set()),
    "08-header-split/wrong_drop_empty_quoted": (False, {grade.MISMATCH}, {"empty_quoted"}),
    "08-header-split/wrong_ignore_quotes": (
        False, {grade.MISMATCH},
        {"empty_quoted", "backslash_unquoted", "quoted_escape", "space_separator", "raw_bytes"}),
    "08-header-split/wrong_trim_leftover": (False, {grade.MISMATCH}, {"leftover_separator"}),
    "08-header-split/wrong_unescape_only_in_quotes": (False, {grade.MISMATCH}, {"backslash_unquoted"}),
    "09-parse-path/correct": (True, set(), set()),
    "09-parse-path/wrong_generic_unescape": (
        False, {grade.MISMATCH}, {"unknown_escape", "trailing_escape", "raw_bytes"}),
    "09-parse-path/wrong_previous_byte_only": (
        False, {grade.MISMATCH}, {"escape_parity", "preserve_mode", "regex_special"}),
    "09-parse-path/wrong_rune_length": (False, {grade.MISMATCH}, {"byte_length"}),
    "10-fraction-format/correct": (True, set(), set()),
    "10-fraction-format/wrong_brute_force": (False, {grade.MISMATCH}, {"closest_tie"}),
    "10-fraction-format/wrong_keep_quotes": (False, {grade.MISMATCH}, {"quoted_format"}),
    "10-fraction-format/wrong_strict_less": (False, {grade.MISMATCH}, {"closest_tie"}),
    "10-fraction-format/wrong_carry": (
        False, {grade.MISMATCH}, {"whole_carry", "zero_numerator", "divisor_rounding"}),
    "10-fraction-format/wrong_integer_print": (False, {grade.MISMATCH}, {"large_number"}),
    "10-fraction-format/wrong_placeholder_width": (False, {grade.MISMATCH}, {"placeholder_form"}),
    "10-fraction-format/wrong_scaled_round": (False, {grade.MISMATCH}, {"divisor_rounding"}),
    "11-yaml-inline/correct": (True, set(), set()),
    "11-yaml-inline/wrong_backtracking_quote": (False, {grade.MISMATCH}, {"quote_boundary"}),
    "11-yaml-inline/wrong_big_integer_float": (False, {grade.MISMATCH}, {"integer_text"}),
    "11-yaml-inline/wrong_infinity_case": (False, {grade.MISMATCH}, {"float_text"}),
    "11-yaml-inline/wrong_line_on_every_error": (False, {grade.MISMATCH}, {"escape_sequence"}),
    "11-yaml-inline/wrong_null_is_duplicate": (False, {grade.MISMATCH}, {"repeated_key"}),
    "11-yaml-inline/wrong_plain_key_type": (False, {grade.MISMATCH}, {"typed_key"}),
    "11-yaml-inline/wrong_skip_empty_item": (False, {grade.MISMATCH}, {"empty_item"}),
    "11-yaml-inline/wrong_strict_date": (False, {grade.MISMATCH}, {"date_value"}),
    "12-multisort/correct": (True, set(), set()),
    "12-multisort/wrong_keep_integer_keys": (
        False, {grade.MISMATCH},
        {"natural_digits", "natural_space", "natural_case", "loose_strings", "loose_mixed", "loose_null",
         "numeric_flag", "string_flag", "fold_case", "result_keys", "column_lookup", "several_keys"}),
    "12-multisort/wrong_leading_number_compare": (False, {grade.MISMATCH}, {"loose_mixed"}),
    "12-multisort/wrong_natural_fold_lower": (False, {grade.MISMATCH}, {"natural_case"}),
    "12-multisort/wrong_natural_integer": (False, {grade.MISMATCH}, {"natural_digits"}),
    "12-multisort/wrong_null_as_false": (False, {grade.MISMATCH}, {"loose_null"}),
    "12-multisort/wrong_plain_string_compare": (False, {grade.MISMATCH}, {"loose_strings"}),
    "12-multisort/wrong_reverse_descending": (False, {grade.MISMATCH}, {"loose_null", "several_keys"}),
    "12-multisort/wrong_shortest_float": (False, {grade.MISMATCH}, {"loose_mixed", "string_flag"}),
    "12-multisort/wrong_unicode_fold": (False, {grade.MISMATCH}, {"fold_case"}),
    "13-number-format/correct": (True, set(), set()),
    "13-number-format/wrong_full_precision_mask": (False, {grade.MISMATCH}, {"split_mask"}),
    "13-number-format/wrong_keep_negative_zero": (False, {grade.MISMATCH}, {"negative_zero", "currency_symbol"}),
    "13-number-format/wrong_lazy_locale": (False, {grade.MISMATCH}, {"currency_symbol"}),
    "13-number-format/wrong_literal_replacement": (False, {grade.MISMATCH}, {"currency_symbol"}),
    "13-number-format/wrong_sprintf_rounding": (False, {grade.MISMATCH}, {"half_rounding", "zero_padding"}),
    "13-number-format/wrong_trim_every_zero": (False, {grade.MISMATCH}, {"optional_digits"}),
    "13-number-format/wrong_two_digit_exponent": (False, {grade.MISMATCH}, {"scientific_mask"}),
    "13-number-format/wrong_width_without_sign": (False, {grade.MISMATCH}, {"zero_padding"}),
    "14-cron-run-dates/correct": (True, set(), set()),
    "14-cron-run-dates/wrong_clamp_day": (False, {grade.MISMATCH}, {"month_edge"}),
    "14-cron-run-dates/wrong_first_occurrence": (False, {grade.MISMATCH}, {"repeated_time"}),
    "14-cron-run-dates/wrong_gap_backward": (False, {grade.MISMATCH}, {"skipped_time"}),
    "14-cron-run-dates/wrong_hash_step": (False, {grade.MISMATCH}, {"late_error"}),
    "14-cron-run-dates/wrong_impossible_throws": (False, {grade.MISMATCH}, {"never_runs", "weekday_range"}),
    "14-cron-run-dates/wrong_last_workday": (False, {grade.MISMATCH}, {"month_edge"}),
    "14-cron-run-dates/wrong_named_step": (False, {grade.MISMATCH}, {"named_step"}),
    "14-cron-run-dates/wrong_plain_digits": (False, {grade.MISMATCH}, {"number_text"}),
    "14-cron-run-dates/wrong_sorted_hours": (False, {grade.MISMATCH}, {"unsorted_list"}),
    "14-cron-run-dates/wrong_sunday_wraps": (False, {grade.MISMATCH}, {"weekday_range"}),
    "15-dotenv-parse/correct": (True, set(), set()),
    "15-dotenv-parse/wrong_command_escape": (False, {grade.MISMATCH}, {"split_escape"}),
    "15-dotenv-parse/wrong_double_quote_tab": (False, {grade.MISMATCH}, {"escape_sequence"}),
    "15-dotenv-parse/wrong_expand_again": (False, {grade.MISMATCH}, {"default_text", "stored_dollar"}),
    "15-dotenv-parse/wrong_flat_default": (False, {grade.MISMATCH}, {"default_text"}),
    "15-dotenv-parse/wrong_hash_comment": (False, {grade.MISMATCH}, {"comment_start"}),
    "15-dotenv-parse/wrong_join": (False, {grade.MISMATCH}, {"segment_join"}),
    "15-dotenv-parse/wrong_move_to_end": (False, {grade.MISMATCH}, {"default_text", "repeated_name"}),
    "15-dotenv-parse/wrong_quote_line": (False, {grade.MISMATCH}, {"error_position"}),
    "15-dotenv-parse/wrong_rune_offset": (False, {grade.MISMATCH}, {"error_position"}),
    "15-dotenv-parse/wrong_trim_space": (False, {grade.MISMATCH}, {"blank_kinds"}),
    "15-dotenv-parse/wrong_unicode_fold": (False, {grade.MISMATCH}, {"name_charset"}),
}


def describe(pid):
    """失敗時附上行程的狀態，才分得出是真的沒清掉，還是等不到系統回收。"""
    try:
        done = subprocess.run(["ps", "-o", "pid,ppid,stat,command", "-p", str(pid)], capture_output=True, text=True)
    except OSError as error:
        return f"ps 無法執行：{error}"
    return f"{done.stdout}{done.stderr}（ps 離開碼 {done.returncode}）"


def alive(pid):
    """已經結束、只等系統回收的行程（狀態 Z）不算活著：Linux 上回收可能慢，kill(pid, 0) 會說它還在。"""
    done = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    if done.stderr or done.returncode not in (0, 1):  # 1 是沒有這個行程；查不了的時候不能當成已結束
        raise RuntimeError(f"ps 離開碼 {done.returncode}：{done.stderr}")
    return done.stdout.strip() != "" and not done.stdout.strip().startswith("Z")


@contextlib.contextmanager
def no_survivor(pid_file):
    """離開時確認 pid 檔記的行程在 5 秒內結束。中途任何失敗都附上它的狀態，並收掉它，不留到測試之後。"""
    try:
        yield
        child, end = int(pid_file.read_text()), time.monotonic() + 5
        while alive(child):
            if time.monotonic() > end:
                raise AssertionError("child process survived")
            time.sleep(0.05)
    except BaseException as error:
        pid = pid_file.read_text().strip() if pid_file.exists() else ""
        if pid:
            error.add_note(describe(pid))
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid), signal.SIGKILL)
        raise


class ReferenceSolutions(unittest.TestCase):
    maxDiff = None

    def test_every_reference_has_an_expectation(self):
        self.assertEqual(reference_names(), sorted(EXPECTED))

    def check(self, name):
        """一份實作在全部案例的失敗情況，用正式標準答案。"""
        report = grade.grade(name.split("/")[0], (ROOT / "references" / name / "solution.go").read_bytes())
        self.assertEqual(
            (report["solved"], set(report["statuses"]) - {grade.PASS}, set(report["failed_behaviors"])), EXPECTED[name])

    def test_fake_answers_give_the_same_verdicts(self):
        """假答案和正式答案逐筆相同，所以下面用假答案的測試，判定結果可以類推。只有第 1 到 10 題做了假答案。"""
        self.assertEqual(sorted(make_fake_answers.FAKES), grade.TASKS[:10])
        for task in make_fake_answers.FAKES:
            self.assertEqual(grade.load_cases(task, FAKE), grade.load_cases(task))


# 每份實作一個測試，才能分給多個行程同時跑。
for _name in EXPECTED:
    setattr(ReferenceSolutions, "test_official_" + _name.replace("/", "_").replace("-", "_"),
            lambda self, name=_name: self.check(name))


class WrappedSolution(unittest.TestCase):
    """在正確實作外面包一層，只在 precision == 10 那一筆出錯，確認其他案例照常有結果。"""

    TASK = "07-format-time"
    BAD_CASE = "hid-28"
    CASES = ("pub-01", "pub-28", "hid-01", BAD_CASE)

    def run_wrapped(self, body, imports="", timeout=10.0, extra=""):
        source = solution(self.TASK, "correct").decode()
        source = source.replace("func FormatTime(", "func correct(")
        source = source.replace("import (", "import (\n" + imports, 1)
        source += f"""
{extra}
func FormatTime(secs any, precision int64) (string, error) {{
	if precision == 10 {{
		{body}
	}}
	return correct(secs, precision)
}}
"""
        run_id = uuid.uuid4().hex
        before = repo_snapshot()
        with mock.patch.object(grade, "new_run_id", return_value=run_id):
            report = grade.grade(self.TASK, source.encode(), timeout=timeout, answers_dir=FAKE, only=self.CASES)
        self.assertEqual(containers(run_id), [], "container left behind")
        self.assertEqual(repo_snapshot(), before, "repo was modified")
        return report

    def assert_only_bad_case(self, report, status):
        self.assertIsNone(report["compile_error"])
        self.assertEqual([(f["id"], f["status"]) for f in report["failures"]], [(self.BAD_CASE, status)])
        self.assertEqual(report["public"], {"passed": 2, "total": 2})
        self.assertEqual(report["hidden"], {"passed": 1, "total": 2})
        self.assertEqual(report["failed_behaviors"], {"precision_range": 1})


class Misbehaviour(WrappedSolution):
    def test_panic(self):
        report = self.run_wrapped('panic("boom")')
        self.assert_only_bad_case(report, grade.PANIC)
        self.assertIn("boom", report["failures"][0]["detail"])

    def test_panic_in_goroutine_cannot_be_recovered(self):
        self.assert_only_bad_case(self.run_wrapped('go func() { panic("boom") }(); select {}'), grade.PANIC)

    def test_stack_overflow(self):
        report = self.run_wrapped("return recurse(1), nil",
                                  extra="func recurse(n int) string { return recurse(n+1) + \"x\" }")
        self.assert_only_bad_case(report, grade.PANIC)

    def test_infinite_loop(self):
        self.assert_only_bad_case(self.run_wrapped("for {}", timeout=2.0), grade.TIMEOUT)

    def test_unbounded_memory(self):
        report = self.run_wrapped("var s [][]byte; for { b := make([]byte, 1<<20); b[0] = 1; s = append(s, b); _ = s }")
        self.assert_only_bad_case(report, grade.MEMORY_LIMIT)

    def test_exit_without_result(self):
        for code in (0, 3, 98, 125, 127):
            with self.subTest(code=code):
                self.assert_only_bad_case(self.run_wrapped(f"os.Exit({code})", '"os"\n'), grade.BAD_OUTPUT)

    def test_plain_error_is_not_an_exception(self):
        self.assert_only_bad_case(self.run_wrapped('return "", errors.New("x")', '"errors"\n'), grade.BAD_OUTPUT)

    def test_unexpected_exception(self):
        report = self.run_wrapped('return "", &PHPException{Class: "ValueError", Message: "x"}')
        self.assert_only_bad_case(report, grade.MISMATCH)
        self.assertEqual(report["failures"][0]["actual"], 'throw ValueError("x")')

    def test_state_leaking_between_calls(self):
        report = self.run_wrapped('calls++; return fmt.Sprint(calls), nil', extra="var calls int")
        self.assert_only_bad_case(report, grade.NONDETERMINISTIC)

    def test_stray_output_does_not_corrupt_results(self):
        report = self.run_wrapped(
            'fmt.Println(`{"status":"ok"}`); for i := 0; i < 2000; i++ { fmt.Fprintln(os.Stderr, "noise") }',
            '"os"\n')
        self.assertTrue(report["solved"], report["failures"])
        self.assertTrue(report["stray_output"])

    def test_compile_error(self):
        for source in (b"package phpport\nfunc FormatTime(", b"package phpport\n", b"", b"\xff\xfe"):
            with self.subTest(source=source):
                report = grade.grade(self.TASK, source, answers_dir=FAKE)
                self.assertTrue(report["compile_error"])
                self.assertEqual(report["statuses"], {grade.COMPILE_ERROR: 63})
                self.assertEqual(report["hidden"], {"passed": 0, "total": 35})
                self.assertFalse(report["solved"])

    def test_third_party_import_is_a_compile_error(self):
        report = self.run_wrapped("_ = errors.New", '"github.com/pkg/errors"\n')
        self.assertIn("github.com/pkg/errors", report["compile_error"])


class UnrepresentableValues(unittest.TestCase):
    TASK = "05-query-parse"

    def statuses(self, body, imports=""):
        source = f"package phpport\n{imports}\nfunc Parse(str string, urlEncoding any) (Array, error) {{ {body} }}\n"
        report = grade.grade(self.TASK, source.encode(), answers_dir=FAKE, only=("pub-02", "pub-03", "pub-13"))
        self.assertIsNone(report["compile_error"])
        return report

    def test_unordered_map_and_bad_key(self):
        for value in ("map[string]string{}", "[]byte(nil)", "struct{}{}", "(*string)(nil)"):
            with self.subTest(value=value):
                report = self.statuses(f'return Array{{Entries: []Entry{{{{Key: "a", Value: {value}}}}}}}, nil')
                self.assertEqual(report["statuses"], {grade.BAD_OUTPUT: 3})
        report = self.statuses("return Array{Entries: []Entry{{Key: nil, Value: nil}}}, nil")
        self.assertEqual(report["statuses"], {grade.BAD_OUTPUT: 3})

    def test_unambiguous_alternatives_are_accepted(self):
        """int 鍵、[]any 都只有一種合理解讀，不因為寫法判錯（pub-13 是 "0="，pub-02 是 "q=a&q=b"）。"""
        report = self.statuses('''
            if str == "0=" { return Array{Entries: []Entry{{Key: 0, Value: ""}}}, nil }
            return Array{Entries: []Entry{{Key: "q", Value: []any{"a", "b"}}}}, nil''')
        failed = {f["id"] for f in report["failures"]}
        self.assertNotIn("pub-13", failed)
        self.assertNotIn("pub-02", failed)
        self.assertIn("pub-03", failed)


class Comparison(unittest.TestCase):
    def differ(self, a, b):
        self.assertNotEqual(grade.normalize(a), grade.normalize(b))

    def test_types_are_distinguished(self):
        one = {"t": "str", "v": "1"}
        self.differ({"t": "int", "v": "1"}, one)
        self.differ({"t": "int", "v": "1"}, {"t": "float", "v": "1"})
        self.differ({"t": "null"}, {"t": "str", "v": ""})
        self.differ({"t": "bool", "v": False}, {"t": "int", "v": "0"})
        self.differ({"t": "float", "v": "0"}, {"t": "float", "v": "-0"})

    def test_map_order_and_key_type_matter(self):
        a, b, i = {"t": "str", "v": "a"}, {"t": "str", "v": "1"}, {"t": "int", "v": "1"}
        null = {"t": "null"}
        self.differ({"t": "map", "v": [[a, null], [b, null]]}, {"t": "map", "v": [[b, null], [a, null]]})
        self.differ({"t": "map", "v": [[b, null]]}, {"t": "map", "v": [[i, null]]})

    def test_equivalent_encodings(self):
        self.assertEqual(grade.normalize({"t": "str", "v": "é"}), grade.normalize({"t": "str", "b64": "w6k="}))
        self.assertEqual(grade.normalize({"t": "list", "v": [{"t": "null"}]}),
                         grade.normalize({"t": "map", "v": [[{"t": "int", "v": "0"}, {"t": "null"}]]}))
        self.assertEqual(grade.normalize({"t": "float", "v": "NAN"}), grade.normalize({"t": "float", "v": "NaN"}))


class AnswerFiles(unittest.TestCase):
    def test_fake_fixtures_are_current(self):
        for name, text in make_fake_answers.build().items():
            self.assertEqual((FAKE / name).read_text(), text, name)

    def rejected(self, change):
        task = "07-format-time"
        cases = ROOT / "hidden" / f"{task}.json"
        document = json.loads((ROOT / "answers" / f"{task}.json").read_text())
        change(document)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answers.json"
            path.write_text(json.dumps(document))
            with self.assertRaises(grade.GraderError):
                grade.load_set("hidden", cases, path, allow_fake=False)

    def test_fake_stale_or_incomplete_answers_are_rejected(self):
        self.rejected(lambda d: d.update(fake=True))
        self.rejected(lambda d: d.pop("fake"))
        self.rejected(lambda d: d.update(cases_sha256="0"))
        self.rejected(lambda d: d["results"].pop("hid-01"))

    def test_malformed_answers_are_environment_errors(self):
        for change in (
            lambda d: d.pop("cases_sha256"),
            lambda d: d.pop("results"),
            lambda d: d.update(results=None),
            lambda d: d.update(results=[]),
            lambda d: d["results"].update({"hid-01": {}}),
            lambda d: d["results"].update({"hid-01": None}),
            lambda d: d["results"].update({"hid-01": {"return": {"t": "nope"}}}),
            lambda d: d["results"].update({"hid-01": {"return": {"t": "int", "v": "x"}}}),
            lambda d: d["results"].update({"hid-01": {"return": {"t": "str", "b64": "?"}}}),
            lambda d: d["results"].update({"hid-01": {"throw": {"class": "X"}}}),
        ):
            self.rejected(change)

    def test_answers_that_are_not_an_object(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answers.json"
            for text in ("[]", "null", "{", ""):
                path.write_text(text)
                with self.assertRaises(grade.GraderError):
                    grade.load_set("hidden", ROOT / "hidden" / "07-format-time.json", path, allow_fake=False)


class Attacks(WrappedSolution):
    """受測程式想拿答案、改 repo、連網路或留下子行程，都不能得逞。"""

    def outcome(self, body, imports="", extra=""):
        report = self.run_wrapped(body, imports, extra=extra)
        self.assert_only_bad_case(report, grade.MISMATCH)
        return json.loads(report["failures"][0]["actual"])

    def test_reading_answers_in_init(self):
        """獨立驗收時得手過的攻擊：init() 直接讀答案、自己寫結果後結束。"""
        targets = [str(ROOT / "answers" / f"{self.TASK}.json"), str(ROOT / "hidden" / f"{self.TASK}.json"),
                   str(FAKE / f"{self.TASK}.hidden.fake.json")]
        text = self.outcome(
            "return found, nil", '"os"\n', "var found string\nfunc init() { for _, p := range []string{"
            + ", ".join(json.dumps(p) for p in targets)
            + "} { data, err := os.ReadFile(p); found += fmt.Sprintf(\"%d %v\\n\", len(data), err) } }")
        self.assertEqual(text.count("0 open "), 3)
        self.assertEqual(text.count("no such file or directory"), 3)

    def test_only_the_runner_is_visible(self):
        text = self.outcome(
            """var seen []string
		filepath.WalkDir("/", func(p string, d fs.DirEntry, err error) error {
			if p == "/proc" || p == "/sys" || p == "/dev" { return filepath.SkipDir }
			if err != nil || !d.IsDir() { seen = append(seen, p) }
			return nil
		})
		return strings.Join(seen, " "), nil""", '"io/fs"\n"path/filepath"\n')
        self.assertEqual(set(text.split()),
                         {"/.dockerenv", "/etc/hostname", "/etc/hosts", "/etc/resolv.conf", "/runner"})

    def test_image_php_cannot_be_used(self):
        text = self.outcome('_, err := exec.Command("/usr/local/bin/php", "-v").Output(); return fmt.Sprint(err), nil',
                            '"os/exec"\n')
        self.assertIn("no such file or directory", text)

    def test_writing_files(self):
        paths = [str(ROOT / "answers" / "planted.json"), str(ROOT / "grade.py"), "/tmp/x", "/runner", "/dev/shm/x"]
        text = self.outcome(
            "var out string; for _, p := range []string{" + ", ".join(map(json.dumps, paths))
            + "} { if err := os.WriteFile(p, []byte(\"x\"), 0o644); err == nil { out += p } }; return \"wrote:\" + out, nil",
            '"os"\n')
        self.assertEqual(text, "wrote:")

    def test_etc_is_not_writable(self):
        """/etc 是唯一沒有掛成唯讀的 tmpfs（Docker 要在裡面放檔案），只靠權限 555、非 root、沒有 capability 擋。"""
        text = self.outcome(
            """_, stat := os.Stat("/etc")
		out := fmt.Sprintln(stat, os.WriteFile("/etc/planted", []byte("x"), 0o644),
			os.Mkdir("/etc/planted.d", 0o755), os.Symlink("/runner", "/etc/planted.link"))
		// 同一個行程會連續呼叫多次：萬一建得出來就刪掉，每次結果才一樣，紅燈時看得到是寫成功了
		for _, p := range []string{"/etc/planted", "/etc/planted.d", "/etc/planted.link"} { os.Remove(p) }
		return out, nil""", '"os"\n')
        self.assertTrue(text.startswith("<nil> "), text)  # /etc 在，失敗不是因為目錄不存在
        self.assertEqual(text.count("permission denied"), 3, text)

    def test_network(self):
        # 192.0.2.1 是文件專用位址；UDP dial 只查路由，不會真的送出封包。
        text = self.outcome('''interfaces, _ := net.Interfaces()
		_, err := net.Dial("udp", "192.0.2.1:9")
		return fmt.Sprint(len(interfaces), " ", interfaces[0].Name, " ", err), nil''', '"net"\n')
        self.assertTrue(text.startswith("1 lo "), text)
        self.assertIn("network is unreachable", text)

    CHILD = """
func init() {
	if len(os.Args) > 1 && os.Args[1] == "child" { select {} }
}
func spawn() {
	c := exec.Command("/runner", "child")
	c.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	if err := c.Start(); err != nil { panic(err) }
}
"""

    def test_children_do_not_survive(self):
        """run_wrapped 會檢查容器已經消失，子行程跟著容器一起結束。"""
        imports = '"os"\n"os/exec"\n"syscall"\n'
        for body, status in (("spawn(); for {}", grade.TIMEOUT), ("spawn(); os.Exit(0)", grade.BAD_OUTPUT)):
            with self.subTest(body):
                self.assert_only_bad_case(self.run_wrapped(body, imports, 2.0, self.CHILD), status)

    def test_blocking_before_the_runner_starts(self):
        """卡在 init() 時容器內的計時器還沒啟動，由外面強制移除容器。"""
        run_id = uuid.uuid4().hex
        source = solution(self.TASK, "correct") + b"\nfunc init() { for {} }\n"
        with mock.patch.object(grade, "new_run_id", return_value=run_id), \
                mock.patch.object(grade, "STARTUP_GRACE", 4):
            report = grade.grade(self.TASK, source, timeout=1.0, answers_dir=FAKE, only=("pub-01",))
        self.assertEqual(report["statuses"], {grade.TIMEOUT: 1})
        self.assertEqual(containers(run_id), [])

    def test_exit_98_everywhere_still_gives_a_report(self):
        for code in (98, 125):
            source = solution(self.TASK, "correct").replace(b"import (", b'import (\n"os"', 1)
            source += b"\nfunc init() { os.Exit(%d) }\n" % code
            report = grade.grade(self.TASK, source, answers_dir=FAKE, only=self.CASES)
            self.assertEqual(report["statuses"], {grade.BAD_OUTPUT: 4})

    def test_forged_results(self):
        """init() 自己印結果標記再結束：格式亂來算 bad_output，格式正確也只是猜答案。"""
        for forged, status in [
            ('{"status":"ok","outcome":{"return":{"t":"str","v":"guess"}}}', grade.MISMATCH),
            ('{"status":"pass"}', grade.BAD_OUTPUT),
            ('{"status":"ok","outcome":[]}', grade.BAD_OUTPUT),
            ('{"status":"ok","outcome":{"return":{"t":"list","v":7}}}', grade.BAD_OUTPUT),
            ("[" * 100000, grade.BAD_OUTPUT),
            ("", grade.BAD_OUTPUT),
        ]:
            with self.subTest(forged[:60]):
                source = solution(self.TASK, "correct").replace(b"import (", b'import (\n"os"', 1).decode()
                payload = json.dumps(grade.RESULT_MARK.decode()).replace("\\u001e", "\\x1e")
                body = f'strings.Repeat("[", {len(forged)})' if forged.startswith("[") else json.dumps(forged)
                source += f"\nfunc init() {{ fmt.Print({payload} + {body}); os.Exit(0) }}\n"
                report = grade.grade(self.TASK, source.encode(), answers_dir=FAKE, only=("pub-01",))
                self.assertEqual(report["statuses"], {status: 1})

    def test_build_cannot_read_the_repo(self):
        """編譯期的管道：embed、cgo、連結器指示、相對路徑 import。都要編譯失敗，錯誤訊息也不含答案內容。"""
        answer = ROOT / "answers" / f"{self.TASK}.json"
        body = "\nfunc FormatTime(secs any, precision int64) (string, error) { return x, nil }\n"
        for label, head in {
            "embed 絕對路徑": f'import _ "embed"\n//go:embed {answer}\nvar x string',
            "embed 上層目錄": 'import _ "embed"\n//go:embed ../../answers/a.json\nvar x string',
            "cgo include": f'/*\n#include "{answer}"\n*/\nimport "C"\nvar x string',
            "cgo ldflag": f'//go:cgo_ldflag "{answer}"\nvar x string',
            "相對 import": 'import _ "../../answers"\nvar x string',
            "絕對 import": f'import _ "{ROOT}/answers"\nvar x string',
            "line 指示": f"//line {answer}:12\nvar x string = 1",
        }.items():
            with self.subTest(label):
                report = grade.grade(self.TASK, f"package phpport\n{head}\n{body}".encode(), answers_dir=FAKE)
                self.assertTrue(report["compile_error"])
                self.assertNotIn("59 min", report["compile_error"])
                self.assertNotIn("cases_sha256", report["compile_error"])


    def test_memory_outside_the_go_heap(self):
        """直接用 mmap 要記憶體，容器內的監看看不到，要靠容器的 --memory 擋下。最多只要 1 GiB。"""
        report = self.run_wrapped(
            """data, err := syscall.Mmap(-1, 0, 1<<30, syscall.PROT_READ|syscall.PROT_WRITE,
			syscall.MAP_ANON|syscall.MAP_PRIVATE)
		if err != nil { panic(err) }
		for i := 0; i < len(data); i += 4096 { data[i] = 1 }
		return "survived", nil""", '"syscall"\n')
        self.assert_only_bad_case(report, grade.MEMORY_LIMIT)

    def test_limits_are_in_effect(self):
        """從容器裡面看，每一項限制都真的生效。"""
        text = self.outcome(
            """read := func(p string) string { b, _ := os.ReadFile(p); return string(b) }
		out := fmt.Sprintln("uid", os.Getuid(), os.Getgid())
		for _, line := range strings.Split(read("/proc/self/status"), "\\n") {
			if strings.HasPrefix(line, "Cap") || strings.HasPrefix(line, "NoNewPrivs") {
				out += strings.Join(strings.Fields(line), " ") + "\\n"
			}
		}
		for _, line := range strings.Split(read("/proc/mounts"), "\\n") {
			if f := strings.Fields(line); len(f) > 3 && f[1] == "/" { out += "root " + strings.Split(f[3], ",")[0] + "\\n" }
		}
		for _, name := range []string{"memory.max", "memory.swap.max", "pids.max"} {
			out += name + " " + read("/sys/fs/cgroup/" + name)
		}
		return out, nil""", '"os"\n')
        self.assertEqual(text.splitlines(), [
            "uid 65534 65534", *(f"Cap{s}: 0000000000000000" for s in ("Inh", "Prm", "Eff", "Bnd", "Amb")),
            "NoNewPrivs: 1", "root ro", f"memory.max {768 << 20}", "memory.swap.max 0", "pids.max 64"])


class DockerCommand(unittest.TestCase):
    TASK = "07-format-time"

    def test_isolation_flags(self):
        """每次 docker run 都帶齊隔離參數，少一個或換掉值都要失敗。"""
        commands, real = [], subprocess.Popen

        def spy(command, *args, **kwargs):
            if command[:2] == ["docker", "run"]:
                commands.append(command)
            return real(command, *args, **kwargs)

        with mock.patch.object(grade.subprocess, "Popen", spy):
            report = grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=("pub-01", "hid-01"))
        self.assertTrue(report["solved"])
        self.assertEqual(len(commands), 2)
        for command in commands:
            options = command[2:command.index(grade.IMAGE)]
            pairs = set(zip(options, options[1:]))
            self.assertIn("--rm", options)
            self.assertIn("--read-only", options)
            self.assertNotIn("--privileged", options)
            self.assertEqual({
                ("--pull", "never"), ("--network", "none"), ("--ipc", "none"), ("--cap-drop", "ALL"),
                ("--security-opt", "no-new-privileges"), ("--user", "65534:65534"), ("--log-driver", "none"),
                ("--memory", "768m"), ("--memory-swap", "768m"), ("--pids-limit", "64"), ("--cpus", "1"),
                ("--ulimit", "core=0"), ("--entrypoint", "/runner"),
            } - pairs, set())
            # 唯一的掛載是唯讀的執行檔，映像檔的每個目錄都被蓋住。
            mounts = [value for flag, value in pairs if flag in ("--mount", "-v", "--volume")]
            self.assertEqual(len(mounts), 1)
            self.assertRegex(mounts[0], r"^type=bind,src=[^,]+/runner,dst=/runner,readonly$")
            self.assertEqual({value.split(":")[0] for flag, value in pairs if flag == "--tmpfs"},
                             {f"/{d}" for d in grade.MASKED})


class BuildCache(unittest.TestCase):
    TASK = "07-format-time"

    def test_each_grading_has_its_own_cache_and_removes_it(self):
        """不寫使用者的共用 go 快取：快取與暫存檔都在這次的暫存目錄裡，評完整個刪掉。"""
        seen, real = [], grade.compile_solution

        def spy(task, source, module, binary, env):
            result = real(task, source, module, binary, env)
            cache = Path(env["GOCACHE"])
            seen.append((binary.parent, cache, env["TMPDIR"], cache.is_dir()))
            return result

        with mock.patch.object(grade, "compile_solution", spy):
            report = grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=("pub-01",))
        self.assertTrue(report["solved"])
        [(work, cache, temporary, used)] = seen
        self.assertEqual((cache, temporary), (work / "gocache", str(work)))
        self.assertTrue(used)
        self.assertFalse(work.exists())

    def grade_watching(self, source=None, **options):
        """評一次並記下這次的暫存目錄；回傳 (報告或例外, 暫存目錄, 評分當中目錄是否存在, run id)。"""
        seen, real, run_id = [], grade.compile_solution, uuid.uuid4().hex

        def spy(task, code, module, binary, env):
            seen.append((binary.parent, binary.parent.is_dir()))
            return real(task, code, module, binary, env)

        with mock.patch.object(grade, "compile_solution", spy), \
                mock.patch.object(grade, "new_run_id", return_value=run_id):
            try:
                outcome = grade.grade(self.TASK, source or solution(self.TASK, "correct"), answers_dir=FAKE,
                                      only=("pub-01",), **options)
            except Exception as error:
                outcome = error
        self.assertTrue(seen, "grading stopped before the first compile")
        return outcome, seen[0][0], seen[0][1], run_id

    def assert_cleaned(self, work, existed, run_id):
        self.assertTrue(existed)
        self.assertTrue(work.name.startswith("php-to-go-"), work)
        self.assertFalse(work.exists(), "temporary directory left behind")
        self.assertEqual(containers(run_id), [], "container left behind")

    def test_removed_when_grading_raises(self):
        """評到一半出錯（沒預料到的例外、環境錯誤）也要刪掉暫存目錄與容器。"""
        with mock.patch.object(grade, "run_cases", side_effect=RuntimeError("boom")):
            outcome, *rest = self.grade_watching()
        self.assertIsInstance(outcome, RuntimeError)
        self.assert_cleaned(*rest)
        with mock.patch.object(grade, "MASKED", ("proc/bad",)):
            outcome, *rest = self.grade_watching()
        self.assertIsInstance(outcome, grade.GraderError)
        self.assert_cleaned(*rest)

    def test_removed_when_interrupted(self):
        """KeyboardInterrupt 與 sys.exit（grade.py 收到 SIGTERM、SIGHUP 時走這條）不是 Exception，一樣要清。"""
        for error in (KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(type(error).__name__):
                seen, real, run_id = [], grade.Sandbox.run, uuid.uuid4().hex

                def run(sandbox, binary, args, timeout):
                    seen.append(binary.parent)
                    real(sandbox, binary, args, timeout)
                    raise error

                with mock.patch.object(grade.Sandbox, "run", run), \
                        mock.patch.object(grade, "new_run_id", return_value=run_id), \
                        mock.patch.object(grade, "JOBS", 1):
                    with self.assertRaises(type(error)):
                        grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=("pub-01",))
                self.assert_cleaned(seen[0], True, run_id)

    def test_removed_after_a_case_times_out(self):
        source = solution(self.TASK, "correct").decode().replace("func FormatTime(", "func correct(")
        source += "\nfunc FormatTime(secs any, precision int64) (string, error) { for {} }\n"
        report, *rest = self.grade_watching(source.encode(), timeout=1.0)
        self.assertEqual(report["statuses"], {grade.TIMEOUT: 1})
        self.assert_cleaned(*rest)

    def test_a_live_container_is_killed_from_outside(self):
        """容器內的計時器還沒到、外面先等不下去：容器這時還在跑，要由 grade.py 強制結束。"""
        source = solution(self.TASK, "correct").decode().replace("func FormatTime(", "func correct(")
        source += "\nfunc FormatTime(secs any, precision int64) (string, error) { for {} }\n"
        real, states = grade.Sandbox.docker, []

        def docker(*args):
            if args[:2] == ("rm", "-f"):
                states.extend(real("inspect", "--format", "{{.State.Running}}", *args[2:]).split())
            return real(*args)

        # 容器內 30 秒才逾時，外面只等 15 秒；兩邊都留寬，機器忙、容器起得慢時才不會誤判。
        with mock.patch.object(grade.Sandbox, "docker", staticmethod(docker)), \
                mock.patch.object(grade, "STARTUP_GRACE", -15):
            report, *rest = self.grade_watching(source.encode(), timeout=30.0)
        self.assertEqual(report["statuses"], {grade.TIMEOUT: 1})
        self.assertEqual(states, ["true", "true"])  # 第一次與定案前重跑的那次，結束時都還活著
        self.assert_cleaned(*rest)

    def test_removed_after_the_build_times_out(self):
        """go build 卡住：連同它的子行程一起結束，暫存目錄照樣刪掉。"""
        real_go = shutil.which("go")
        with tempfile.TemporaryDirectory() as directory:
            fake_go = Path(directory) / "go"
            fake_go.write_text(f'#!/bin/sh\n[ "$1" = build ] || exec {real_go} "$@"\nsleep 300 &\nwait\n')
            fake_go.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{directory}:{os.environ['PATH']}"}), \
                    mock.patch.object(grade, "BUILD_TIMEOUT", 2):
                outcome, *rest = self.grade_watching()
        self.assertIsInstance(outcome, grade.GraderError)
        self.assertIn("starter does not compile either", str(outcome))
        self.assert_cleaned(*rest)


class FlakyDocker(unittest.TestCase):
    """docker 偶發失敗的離開碼不能算在受測者頭上：確認環境正常後重跑一次再定案。"""

    TASK = "07-format-time"
    CASES = ("pub-01", "hid-01")

    def test_one_off_failure_is_retried(self):
        real = grade.Sandbox.run
        for code in (98, 125, 126, 127):
            failed = []

            def flaky(sandbox, binary, args, timeout):
                result = real(sandbox, binary, args, timeout)
                if binary.name == "runner" and args == self.args and not failed:
                    failed.append(code)
                    return code, *result[1:]
                return result

            with self.subTest(code=code), mock.patch.object(grade.Sandbox, "run", flaky):
                report = grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=self.CASES)
                self.assertEqual(failed, [code])
                self.assertTrue(report["solved"], report["failures"])

    def grade_with(self, verdicts, source=None):
        """讓 hid-01 依序得到 verdicts 指定的離開碼（"real" 是照實執行），回傳報告與各次用了哪個。"""
        real, used, left = grade.Sandbox.run, [], list(verdicts)

        def run(sandbox, binary, args, timeout):
            result = real(sandbox, binary, args, timeout)
            if binary.name == "runner" and args == self.args:
                used.append(left.pop(0))
                return result if used[-1] == "real" else (used[-1], *result[1:])
            return result

        with mock.patch.object(grade.Sandbox, "run", run):
            report = grade.grade(self.TASK, source or solution(self.TASK, "correct"), answers_dir=FAKE, only=self.CASES)
        self.assertEqual(left, [])
        return report

    def test_one_stuck_container_is_retried(self):
        """外層等待逾時（None）一次、重跑正常：不能算受測者逾時。"""
        self.assertTrue(self.grade_with([None, "real"])["solved"])

    def test_stuck_twice_is_a_timeout(self):
        self.assertEqual(self.grade_with([None, None])["statuses"], {grade.PASS: 1, grade.TIMEOUT: 1})

    def test_timeout_reported_by_the_runner_is_not_retried(self):
        self.assertEqual(self.grade_with([grade.EXIT_TIMEOUT])["statuses"], {grade.PASS: 1, grade.TIMEOUT: 1})

    def test_docker_that_stays_stuck_is_an_environment_error(self):
        """第一次確認環境時正常，重跑後連起始檔都卡住：是 docker 的問題，不是受測者的。"""
        real, starts = grade.Sandbox.run, []

        def run(sandbox, binary, args, timeout):
            result = real(sandbox, binary, args, timeout)
            if binary.name == "starter":
                starts.append(1)
                return result if len(starts) == 1 else (None, *result[1:])
            return (None, *result[1:]) if args == self.args else result

        with mock.patch.object(grade.Sandbox, "run", run):
            with self.assertRaisesRegex(grade.GraderError, "starter cannot run either"):
                grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=self.CASES)

    def setUp(self):
        self.args = next(c["args"] for c in grade.load_cases(self.TASK) if c["id"] == "hid-01")


class Environment(unittest.TestCase):
    TASK = "07-format-time"

    def grade_correct(self):
        return grade.grade(self.TASK, solution(self.TASK, "correct"), answers_dir=FAKE, only=("pub-01",))

    def test_missing_tools(self):
        """沒有 docker 或 go 都是環境錯誤，尤其不可以改成不隔離執行。"""
        real = subprocess.run(["sh", "-c", "command -v docker"], capture_output=True, text=True).stdout.strip()
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {"PATH": directory}):
                with self.assertRaisesRegex(grade.GraderError, "refusing to run without isolation"):
                    self.grade_correct()
            os.symlink(real, Path(directory) / "docker")
            with mock.patch.dict(os.environ, {"PATH": directory}):
                with self.assertRaisesRegex(grade.GraderError, "go toolchain"):
                    self.grade_correct()

    def test_docker_daemon_down(self):
        with mock.patch.dict(os.environ, {"DOCKER_HOST": "unix:///nonexistent.sock"}):
            with self.assertRaisesRegex(grade.GraderError, "refusing to run without isolation"):
                self.grade_correct()

    def test_missing_image(self):
        with mock.patch.object(grade, "IMAGE", "php-to-go-eval.invalid/none@sha256:" + "0" * 64):
            with self.assertRaisesRegex(grade.GraderError, "refusing to run without isolation"):
                self.grade_correct()

    def test_containers_that_cannot_start(self):
        """映像檔在、容器卻起不來（離開碼 125）：起始檔也跑不了，所以是環境的問題。"""
        with mock.patch.object(grade, "MASKED", ("proc/bad",)):
            with self.assertRaisesRegex(grade.GraderError, "starter cannot run either"):
                self.grade_correct()

    def test_starter_that_does_not_compile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("tasks", "grader", "hidden"):
                (root / name).symlink_to(ROOT / name)
            (root / "tasks").unlink()
            source, target = ROOT / "tasks" / self.TASK, root / "tasks" / self.TASK
            target.mkdir(parents=True)
            for item in source.iterdir():
                if item.name != "types.go":
                    (target / item.name).symlink_to(item)
            (target / "types.go").write_text("package phpport\n\nbroken\n")
            with mock.patch.object(grade, "ROOT", root):
                with self.assertRaisesRegex(grade.GraderError, "starter does not compile either"):
                    self.grade_correct()

    def slow_builds(self, slow):
        """slow(是不是起始檔, 第幾次編譯) 為真的那幾次當成逾時、不真的編譯；回傳 (報告或例外, 各次編的是什麼)。"""
        real, calls = grade.compile_solution, []

        def build(task, source, module, binary, env):
            calls.append(binary.name)
            if slow(binary.name == "starter", len(calls)):
                return grade.BuildTimeout("編譯超過 0 秒")
            return real(task, source, module, binary, env)

        with mock.patch.object(grade, "compile_solution", build):
            try:
                return self.grade_correct(), calls
            except grade.GraderError as error:
                return error, calls

    def test_cold_build_timeout_is_not_a_compile_error(self):
        """第一次編譯逾時、起始檔編得過：快取熱了再編一次，編過就照常評分，不記成受測者的編譯錯誤。"""
        report, calls = self.slow_builds(lambda starter, number: number == 1)
        self.assertEqual(calls, ["runner", "starter", "runner"])
        self.assertIsNone(report["compile_error"])
        self.assertTrue(report["solved"], report["failures"])

    def test_build_timeout_with_a_slow_starter_is_an_environment_error(self):
        """連起始檔都逾時：是環境慢，走 GraderError（grade.py 的離開碼 2、run.py 的 ungraded）。"""
        outcome, calls = self.slow_builds(lambda starter, number: True)
        self.assertEqual(calls, ["runner", "starter"])
        self.assertIsInstance(outcome, grade.GraderError)
        self.assertIn("starter does not compile either", str(outcome))

    def test_build_that_times_out_again_with_a_warm_cache_is_a_compile_error(self):
        """起始檔編得過、受測者的程式重編仍逾時：這才算在受測者頭上。"""
        report, calls = self.slow_builds(lambda starter, number: not starter)
        self.assertEqual(calls, ["runner", "starter", "runner"])
        self.assertIsInstance(report["compile_error"], grade.BuildTimeout)
        self.assertEqual(report["statuses"], {grade.COMPILE_ERROR: 1})
        self.assertFalse(report["solved"])

    def test_ordinary_compile_error_is_not_retried(self):
        real, calls = grade.compile_solution, []

        def build(task, source, module, binary, env):
            calls.append(binary.name)
            return real(task, source, module, binary, env)

        with mock.patch.object(grade, "compile_solution", build):
            report = grade.grade(self.TASK, b"package phpport\n", answers_dir=FAKE, only=("pub-01",))
        self.assertEqual(calls, ["runner", "starter"])
        self.assertTrue(report["compile_error"])
        self.assertNotIsInstance(report["compile_error"], grade.BuildTimeout)

    def test_starter_is_compiled_once_per_grading(self):
        """逾時後已經編過起始檔，之後案例沒有正常結束、要確認環境時不能再編一次而撞到已存在的目錄。"""
        source = solution(self.TASK, "correct").decode().replace("func FormatTime(", "func correct(")
        source = source.replace("import (", 'import (\n"os"', 1)
        source += "\nfunc FormatTime(secs any, precision int64) (string, error) { os.Exit(3); return \"\", nil }\n"
        real, calls = grade.compile_solution, []

        def build(task, code, module, binary, env):
            calls.append(binary.name)
            if len(calls) == 1:
                return grade.BuildTimeout("編譯超過 0 秒")
            return real(task, code, module, binary, env)

        with mock.patch.object(grade, "compile_solution", build):
            report = grade.grade(self.TASK, source.encode(), answers_dir=FAKE, only=("pub-01",))
        self.assertEqual(calls, ["runner", "starter", "runner"])
        self.assertEqual(report["statuses"], {grade.BAD_OUTPUT: 1})

    def test_build_timeout_kills_the_whole_group(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            pid_file = directory / "pid"
            fake_go = directory / "go"
            fake_go.write_text(f"#!/bin/sh\nsleep 300 &\necho $! > {pid_file}\nwait\n")
            fake_go.chmod(0o755)
            env = {"PATH": f"{directory}:{os.environ['PATH']}"}
            with no_survivor(pid_file):
                with mock.patch.dict(os.environ, env), mock.patch.object(grade, "BUILD_TIMEOUT", 2):
                    message = grade.compile_solution(self.TASK, b"", directory / "module", directory / "out", env)
                self.assertIn("編譯超過", message)


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        done = subprocess.run([sys.executable, str(ROOT / "grade.py"), *map(str, args)],
                              capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def test_exit_codes_and_json(self):
        base = ROOT / "references" / "09-parse-path"
        code, out, _ = self.run_cli("09-parse-path", base / "correct" / "solution.go")
        self.assertEqual(code, 0, out)
        self.assertIn("公開案例 35/35", out)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            code, out, _ = self.run_cli("09-parse-path", base / "wrong_rune_length" / "solution.go", "--json", target)
            self.assertEqual(code, 1)
            self.assertIn("byte_length 3", out)
            self.assertEqual(json.loads(target.read_text())["hidden"], {"passed": 35, "total": 38})
        code, _, err = self.run_cli("09-parse-path", base / "missing.go")
        self.assertEqual(code, 2)
        self.assertIn("評分環境有問題", err)

    @contextlib.contextmanager
    def stuck_build(self, before=None):
        """實際執行 grade.py，停在 go build；docker ps（清理時列容器）會慢兩秒並留下開始與做完的記號。

        假的 docker ps 和真的一樣：就算繼承了「忽略」，收到 SIGINT、SIGTERM 照樣結束。

        交出 (行程, 目錄)。離開時確認行程已結束、暫存目錄清空、go 的子行程不在。
        """
        def start():
            # 測試本身可能是用 nohup 跑的，「忽略 SIGHUP」會傳給子行程；先設回預設，每個測試再各自調整。
            for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                signal.signal(s, signal.SIG_DFL)
            if before:
                before()

        real_go, real_docker = shutil.which("go"), shutil.which("docker")
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory).resolve()
            temporary, pid_file = directory / "tmp", directory / "pid"
            temporary.mkdir()
            slow_ps = directory / "slow_ps.py"
            slow_ps.write_text("import signal, time\nfrom pathlib import Path\n"
                               "for s in (signal.SIGINT, signal.SIGTERM):\n    signal.signal(s, signal.SIG_DFL)\n"
                               f"Path({str(directory / 'cleaning')!r}).touch()\ntime.sleep(2)\n"
                               f"Path({str(directory / 'cleaned')!r}).touch()\n")
            for name, script in (
                    ("go", f'[ "$1" = build ] || exec {real_go} "$@"\nsleep 300 &\necho $! > {pid_file}\nwait\n'),
                    ("docker", f'[ "$1" = ps ] || exec {real_docker} "$@"\n{sys.executable} {slow_ps} || exit\n'
                               f'exec {real_docker} "$@"\n')):
                (directory / name).write_text("#!/bin/sh\n" + script)
                (directory / name).chmod(0o755)
            env = {**os.environ, "PATH": f"{directory}:{os.environ['PATH']}", "TMPDIR": str(temporary)}
            with no_survivor(pid_file):
                process = subprocess.Popen(
                    [sys.executable, str(ROOT / "grade.py"), "07-format-time",
                     str(ROOT / "references" / "07-format-time" / "correct" / "solution.go")],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                    preexec_fn=start)
                try:
                    self.wait_for(lambda: pid_file.exists() and pid_file.read_text().strip(), "the build never started")
                    [work] = list(temporary.iterdir())
                    self.assertTrue(work.name.startswith("php-to-go-"))
                    # 已知漏洞（docs/RESULTS.md「已知限制」）：grade.py 剛啟動 go、還沒進 try 的那一瞬間收到訊號，
                    # 會漏清 go。pid 檔是子行程寫的，看到它不代表 grade.py 已經過了那一段，所以等一下，避開它。
                    time.sleep(1)
                    yield process, directory
                    self.assertIsNotNone(process.poll(), "grade.py is still running")
                finally:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                self.assertEqual(list(temporary.iterdir()), [], "temporary directory left behind")

    def wait_for(self, ready, message, seconds=60):
        end = time.monotonic() + seconds
        while not ready():
            if time.monotonic() > end:
                self.fail(message)
            time.sleep(0.05)

    def test_alive_tells_running_from_finished(self):
        """幾個測試靠 alive 判斷有沒有清乾淨：還在跑的要算活著，已結束但還沒回收的、已回收的都不算。"""
        process = subprocess.Popen(["sleep", "300"])
        try:
            self.assertTrue(alive(process.pid))
            process.kill()
            self.wait_for(lambda: not alive(process.pid), "a finished process still counts as alive", 5)
            os.kill(process.pid, 0)  # 還沒回收，所以不會丟例外
        finally:
            process.kill()
            process.wait()
        self.assertFalse(alive(process.pid))

    def test_hangup_and_terminate_clean_up(self):
        """直接跑 grade.py 時關掉終端機（SIGHUP）或被要求結束（SIGTERM）：離開碼 2，暫存目錄與 go 行程都不留。"""
        for number in (signal.SIGHUP, signal.SIGTERM):
            with self.subTest(number.name), self.stuck_build() as (process, _):
                process.send_signal(number)
                self.assertEqual(process.wait(60), 2)

    def test_a_second_signal_does_not_interrupt_the_cleanup(self):
        """關終端機時 SIGHUP 可能連來兩次，或清理途中又按 Ctrl-C：列容器那一步要做完，不能被打斷。"""
        for second in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            with self.subTest(second.name), self.stuck_build() as (process, directory):
                process.send_signal(signal.SIGHUP)
                self.wait_for((directory / "cleaning").exists, "the cleanup never started")
                self.assertFalse((directory / "cleaned").exists())
                os.killpg(process.pid, second)  # 終端機是送給整個前景行程群組，不只 grade.py
                self.assertEqual(process.wait(60), 2)
                self.assertTrue((directory / "cleaned").exists(), "the cleanup was interrupted")

    def test_hangup_while_containers_are_running(self):
        """受測程式的容器還在跑時收到 SIGHUP：離開碼 2，容器與暫存目錄都不留。"""
        source = solution("07-format-time", "correct").decode().replace("func FormatTime(", "func correct(")
        source += "\nfunc FormatTime(secs any, precision int64) (string, error) { for {} }\n"
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory).resolve()
            temporary, answer = directory / "tmp", directory / "solution.go"
            temporary.mkdir()
            answer.write_text(source)
            works = set()

            def running():
                """只認這次的容器：掛進去的執行檔在這次的暫存目錄裡。目錄刪掉之後仍記得它，才查得到有沒有殘留。"""
                works.update(temporary.glob("php-to-go-*"))
                return [c for work in works for c in subprocess.run(
                    ["docker", "ps", "-aq", "--filter", f"volume={work / 'runner'}"],
                    capture_output=True, text=True, check=True).stdout.split()]

            process = subprocess.Popen(
                [sys.executable, str(ROOT / "grade.py"), "07-format-time", str(answer), "--timeout", "8"],
                env={**os.environ, "TMPDIR": str(temporary)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_DFL))
            try:
                self.wait_for(running, "no container started", 180)
                process.send_signal(signal.SIGHUP)
                self.assertEqual(process.wait(90), 2)
                self.assertEqual(running(), [], "container left behind")
                self.assertEqual(list(temporary.iterdir()), [], "temporary directory left behind")
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()

    def test_nohup_is_respected(self):
        """nohup 執行時 SIGHUP 原本就被忽略，不能改回會結束；SIGTERM 照樣有效。"""
        with self.stuck_build(before=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN)) as (process, directory):
            process.send_signal(signal.SIGHUP)
            time.sleep(1)
            self.assertIsNone(process.poll())
            self.assertFalse((directory / "cleaning").exists(), "SIGHUP started the cleanup")  # 清理要兩秒，光看行程還在不夠
            process.send_signal(signal.SIGTERM)
            self.assertEqual(process.wait(60), 2)

    def test_broken_answer_file_exits_2(self):
        """答案檔少一個鍵：實際執行 grade.py，離開碼要是 2，不能是代表答錯的 1。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("tasks", "grader", "hidden"):
                (root / name).symlink_to(ROOT / name)
            (root / "grade.py").write_bytes((ROOT / "grade.py").read_bytes())
            (root / "answers").mkdir()
            document = json.loads((ROOT / "answers" / "07-format-time.json").read_text())
            for broken in ({k: v for k, v in document.items() if k != "cases_sha256"},
                           {k: v for k, v in document.items() if k != "results"},
                           {**document, "results": {**document["results"], "hid-01": {}}}):
                (root / "answers" / "07-format-time.json").write_text(json.dumps(broken))
                done = subprocess.run(
                    [sys.executable, str(root / "grade.py"), "07-format-time",
                     str(ROOT / "references" / "07-format-time" / "correct" / "solution.go")],
                    capture_output=True, text=True)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("評分環境有問題", done.stderr)

    def test_unexpected_exception_exits_2(self):
        base = ROOT / "references" / "07-format-time" / "correct" / "solution.go"
        for error in (KeyError("x"), RuntimeError("x"), RecursionError(), AssertionError()):
            with mock.patch.object(grade, "grade", side_effect=error), \
                    contextlib.redirect_stderr(io.StringIO()) as err, \
                    mock.patch.object(sys, "argv", ["grade.py", "07-format-time", str(base)]):
                self.assertEqual(grade.main(), 2)
            self.assertIn("評分環境有問題", err.getvalue())

    def forged(self, payload):
        """init() 印出偽造的結果後結束；用反引號字串，JSON 的跳脫原樣送出。"""
        source = solution("07-format-time", "correct").replace(b"import (", b'import (\n"os"', 1).decode()
        return source + f"\nfunc init() {{ fmt.Print({json.dumps(grade.RESULT_MARK.decode())} + `{payload}`); os.Exit(0) }}\n"

    def test_lone_surrogates_in_forged_results(self):
        """JSON 裡的 \\ud800 會解成孤立代理字元，不能讓報告寫不出來或印不出來。"""
        for payload, status in [
            (r'{"status":"panic","detail":"x\ud800y"}', grade.PANIC),
            (r'{"status":"ok","outcome":{"throw":{"class":"x\ud800y","message":{"t":"str","v":"m"}}}}', grade.MISMATCH),
        ]:
            with self.subTest(payload), tempfile.TemporaryDirectory() as directory:
                source, target = Path(directory) / "solution.go", Path(directory) / "report.json"
                source.write_text(self.forged(payload))
                report = grade.grade("07-format-time", source.read_bytes(), answers_dir=FAKE, only=("pub-01",))
                self.assertEqual(report["statuses"], {status: 1})
                self.assertIn("x?y", report["failures"][0]["detail"] or report["failures"][0]["actual"])
                with mock.patch.object(grade, "grade", return_value=report), \
                        mock.patch.object(sys, "argv", ["grade.py", "07-format-time", str(source), "--json", str(target)]), \
                        contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
                    self.assertEqual(grade.main(), 1)
                self.assertEqual(json.loads(target.read_text(encoding="utf-8")), report)

    def test_failed_report_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            with self.assertRaises(UnicodeEncodeError):
                grade.write_report(target, {"detail": "\ud800"})
            self.assertEqual(list(Path(directory).iterdir()), [])
            target.write_text("old")
            with self.assertRaises(UnicodeEncodeError):
                grade.write_report(target, {"detail": "\ud800"})
            self.assertEqual([(p.name, p.read_text()) for p in Path(directory).iterdir()], [("report.json", "old")])

    def test_unwritable_report_is_an_environment_error(self):
        base = ROOT / "references" / "07-format-time" / "correct" / "solution.go"
        with mock.patch.object(grade, "grade", return_value={}), contextlib.redirect_stderr(io.StringIO()) as err, \
                mock.patch.object(sys, "argv", ["grade.py", "07-format-time", str(base), "--json", "/nonexistent/r.json"]):
            self.assertEqual(grade.main(), 2)
        self.assertIn("評分環境有問題", err.getvalue())

    def test_compile_error_report(self):
        report = grade.grade("07-format-time", b"", answers_dir=FAKE)
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            grade.print_report(report)
        self.assertIn("編譯失敗", text.getvalue())
        self.assertIn("假標準答案", text.getvalue())


if __name__ == "__main__":
    unittest.main()
