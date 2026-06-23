#!/usr/bin/env python3
import argparse
import html
import json
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


BASE_URL = "https://app.malopolska.uw.gov.pl/ws/ezd/checkstatus"
DEFAULT_PREFIX = "WO-I.6121"
DEFAULT_YEAR = "2025"
DEFAULT_START = 1800
DEFAULT_END = 2260
DEFAULT_DATA_FILE = "cases.json"
DEFAULT_HTML_REPORT = "cases.html"
DEFAULT_DELAY = 0.4
DEFAULT_RETRY_AFTER = 30.0
FINISHED_STATUS_CODE = "1"
IN_PROGRESS_STATUS_CODE = "2"
HIGHLIGHT_CASE_NUMBERS = {"WO-I.6121.2248.2025", "WO-I.6121.1832.2025"}


def build_case_number(sequence_number: int, prefix: str, year: str) -> str:
    return f"{prefix}.{sequence_number}.{year}"


def load_cases(path: Path) -> dict:
    if not path.exists():
        return {}

    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")

    return data


def save_cases(path: Path, cases: dict) -> None:
    path.write_text(
        json.dumps(cases, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def case_sort_key(case_number: str) -> tuple:
    parts = case_number.split(".")
    if len(parts) >= 4 and parts[-2].isdigit():
        return parts[:-2] + [int(parts[-2]), parts[-1]]

    return (case_number,)


def status_cell(case: dict, status_code: str) -> tuple[str, str]:
    status = case.get("statuses", {}).get(status_code, {})
    return status.get("label", ""), status.get("first_seen", "")


def display_status_cell(case: dict) -> tuple[str, str]:
    finished_label, finished_date = status_cell(case, FINISHED_STATUS_CODE)
    if finished_label:
        return finished_label, finished_date

    in_progress_label, in_progress_date = status_cell(case, IN_PROGRESS_STATUS_CODE)
    if in_progress_label:
        return in_progress_label, in_progress_date

    statuses = case.get("statuses", {})
    for status_code in sorted(statuses):
        status = statuses[status_code]
        return status.get("label", ""), status.get("first_seen", "")

    return "", ""


def html_escape(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def generate_html_report(cases: dict, path: Path) -> None:
    rows = []
    for case_number in sorted(cases, key=case_sort_key, reverse=True):
        case = cases[case_number]
        status_label, status_date = display_status_cell(case)
        last_checked = case.get("last_checked", "")

        row_classes = [
            "finished"
            if FINISHED_STATUS_CODE in case.get("statuses", {})
            else "in-progress"
        ]
        if case_number in HIGHLIGHT_CASE_NUMBERS:
            row_classes.append("highlight")

        rows.append(
            f"""      <tr class="{' '.join(row_classes)}">
        <td>{html_escape(case_number)}</td>
        <td>{html_escape(status_label)}</td>
        <td>{html_escape(status_date)}</td>
        <td>{html_escape(last_checked)}</td>
      </tr>"""
        )

    generated_at = date.today().isoformat()
    total = len(cases)
    finished = sum(
        1 for case in cases.values()
        if FINISHED_STATUS_CODE in case.get("statuses", {})
    )
    in_progress = sum(
        1 for case in cases.values()
        if (
            IN_PROGRESS_STATUS_CODE in case.get("statuses", {})
            and FINISHED_STATUS_CODE not in case.get("statuses", {})
        )
    )

    document = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Статусы дел</title>
  <style>
    body {{
      margin: 0;
      color: #202124;
      background: #f6f7f9;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 15px;
    }}
    main {{
      max-width: 1180px;
      margin: 0 auto;
      padding: 28px 20px 48px;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 28px;
      font-weight: 700;
    }}
    .summary {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin: 18px 0 22px;
    }}
    .summary span {{
      border: 1px solid #d8dde5;
      border-radius: 6px;
      background: #ffffff;
      padding: 8px 10px;
    }}
    .table-wrap {{
      overflow-x: auto;
      border: 1px solid #d8dde5;
      border-radius: 8px;
      background: #ffffff;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      min-width: 860px;
    }}
    th, td {{
      padding: 10px 12px;
      border-bottom: 1px solid #e7eaf0;
      text-align: left;
      vertical-align: top;
      white-space: nowrap;
    }}
    th {{
      position: sticky;
      top: 0;
      z-index: 1;
      background: #eef2f7;
      font-size: 13px;
      font-weight: 700;
    }}
    tr.finished {{
      background: #e7f5ec;
    }}
    tr.finished td:first-child {{
      border-left: 5px solid #1d7f46;
      font-weight: 700;
    }}
    tr.finished td:nth-child(2) {{
      color: #166b3b;
      font-weight: 700;
    }}
    tr.in-progress {{
      background: #f3f5f7;
    }}
    tr.in-progress td:first-child {{
      border-left: 5px solid #9aa3ad;
      font-weight: 700;
    }}
    tr.in-progress td:nth-child(2) {{
      color: #4f5b67;
      font-weight: 700;
    }}
    tr.highlight {{
      background: #ffe1e1;
      outline: 3px solid #d12f2f;
      outline-offset: -3px;
    }}
    tr.highlight td:first-child::after {{
      content: "  ★";
      color: #b00020;
    }}
    tr:hover {{
      filter: brightness(0.98);
    }}
    .muted {{
      color: #68707c;
    }}
  </style>
</head>
<body>
  <main>
    <h1>Статусы дел</h1>
    <div class="muted">Отчет сгенерирован: {html_escape(generated_at)}</div>
    <div class="summary">
      <span>Всего: {total}</span>
      <span>Завершено: {finished}</span>
      <span>В процессе: {in_progress}</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Дело</th>
            <th>Статус</th>
            <th>Дата статуса</th>
            <th>Дата проверки</th>
          </tr>
        </thead>
        <tbody>
{chr(10).join(rows)}
        </tbody>
      </table>
    </div>
  </main>
</body>
</html>
"""
    path.write_text(document, encoding="utf-8")


def parse_status_response(raw_body: str) -> dict:
    body = raw_body.strip()

    if body.startswith("{"):
        payload = body
    else:
        match = re.search(r"\((\s*\{.*\}\s*)\)\s*;?\s*$", body, re.DOTALL)
        if not match:
            raise ValueError(f"Could not parse response: {raw_body[:120]}")
        payload = match.group(1)

    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("Response payload is not a JSON object")

    return data


def fetch_status(case_number: str, timeout: int) -> dict:
    params = {
        "callback": "jsonp_callback",
        "numer": case_number,
        "ip": "10.98.0.45",
        "host": "10.98.0.45",
        "user": "",
        "_": "0",
    }
    url = f"{BASE_URL}?{urlencode(params)}"
    request = Request(
        url,
        headers={
            "Accept": "application/json,text/javascript,*/*;q=0.01",
            "User-Agent": "file-checker/1.0",
        },
    )

    with urlopen(request, timeout=timeout) as response:
        raw_body = response.read().decode("utf-8")

    return parse_status_response(raw_body)


def should_back_off(error: Exception) -> bool:
    if not isinstance(error, HTTPError):
        return False

    return error.code == 429 or 500 <= error.code <= 599


def sleep_if_needed(seconds: float, reason: str) -> None:
    if seconds <= 0:
        return

    print(f"WAIT {seconds:g}s: {reason}")
    time.sleep(seconds)


def normalize_status_code(response: dict) -> str:
    if "StatusEzd" not in response:
        raise ValueError(f"Response does not contain StatusEzd: {response}")

    return str(response["StatusEzd"])


def normalize_status_label(response: dict) -> str:
    label = response.get("Response", "")
    return str(label).strip()


def update_case(cases: dict, case_number: str, response: dict, today: str) -> bool:
    status_code = normalize_status_code(response)
    status_label = normalize_status_label(response)

    case = cases.setdefault(case_number, {"statuses": {}})
    statuses = case.setdefault("statuses", {})

    changed = False
    if status_code not in statuses:
        statuses[status_code] = {
            "label": status_label,
            "first_seen": today,
        }
        changed = True
    elif statuses[status_code].get("label") != status_label:
        statuses[status_code]["label"] = status_label
        changed = True

    if case.get("last_checked") != today:
        case["last_checked"] = today
        changed = True

    return changed


def is_finished(cases: dict, case_number: str) -> bool:
    return FINISHED_STATUS_CODE in cases.get(case_number, {}).get("statuses", {})


def was_checked_today(cases: dict, case_number: str, today: str) -> bool:
    return cases.get(case_number, {}).get("last_checked") == today


def iter_case_numbers(args: argparse.Namespace) -> list[str]:
    if args.case:
        return args.case

    return [
        build_case_number(number, args.prefix, args.year)
        for number in range(args.start, args.end + 1)
    ]


def check_cases(args: argparse.Namespace) -> int:
    data_path = Path(args.data_file)
    cases = load_cases(data_path)

    if args.report_only:
        generate_html_report(cases, Path(args.html_report))
        print(f"HTML report written: {args.html_report}")
        return 0

    today = date.today().isoformat()
    case_numbers = iter_case_numbers(args)

    checked = 0
    skipped = 0
    changed = 0
    failed = 0
    requests_made = 0
    consecutive_failures = 0

    for case_number in case_numbers:
        if is_finished(cases, case_number):
            skipped += 1
            print(f"SKIP {case_number}: already zakończona")
            continue

        if not args.force_today and was_checked_today(cases, case_number, today):
            skipped += 1
            print(f"SKIP {case_number}: already checked today")
            continue

        if args.max_requests is not None and requests_made >= args.max_requests:
            print(f"STOP max requests reached: {args.max_requests}")
            break

        if args.dry_run:
            checked += 1
            print(f"DRY  {case_number}: would check")
            continue

        if requests_made > 0:
            sleep_if_needed(args.delay, "delay between requests")

        try:
            requests_made += 1
            response = fetch_status(case_number, args.timeout)
            did_change = update_case(cases, case_number, response, today)
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, ValueError) as error:
            failed += 1
            consecutive_failures += 1
            print(f"FAIL {case_number}: {error}", file=sys.stderr)
            if should_back_off(error):
                sleep_if_needed(args.retry_after, f"backoff after HTTP {error.code}")
            if consecutive_failures >= args.stop_on_failures:
                print(f"STOP consecutive failures reached: {args.stop_on_failures}")
                break
            continue

        checked += 1
        consecutive_failures = 0
        if did_change:
            changed += 1

        status_code = normalize_status_code(response)
        status_label = normalize_status_label(response)
        marker = "NEW " if did_change else "SAME"
        print(f"{marker} {case_number}: {status_code} {status_label}")
        save_cases(data_path, cases)

    if not args.dry_run:
        save_cases(data_path, cases)

    if args.html_report:
        generate_html_report(cases, Path(args.html_report))
        print(f"HTML report written: {args.html_report}")

    print(
        f"Done: checked={checked}, skipped={skipped}, changed={changed}, "
        f"failed={failed}, requests={requests_made}, data_file={data_path}"
    )

    return 1 if failed else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check EZD case statuses and store first-seen status dates."
    )
    parser.add_argument(
        "--case",
        action="append",
        help="Check one case number. Can be used multiple times. Defaults to the configured range.",
    )
    parser.add_argument("--start", type=int, default=DEFAULT_START)
    parser.add_argument("--end", type=int, default=DEFAULT_END)
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    parser.add_argument("--year", default=DEFAULT_YEAR)
    parser.add_argument("--data-file", default=DEFAULT_DATA_FILE)
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Delay in seconds between real requests.",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        help="Maximum number of real requests to make in one run.",
    )
    parser.add_argument(
        "--stop-on-failures",
        type=int,
        default=5,
        help="Stop after this many consecutive failed requests.",
    )
    parser.add_argument(
        "--retry-after",
        type=float,
        default=DEFAULT_RETRY_AFTER,
        help="Backoff delay in seconds after HTTP 429 or 5xx responses.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be checked without making requests or writing data.",
    )
    parser.add_argument(
        "--force-today",
        action="store_true",
        help="Recheck cases even if they were already checked today.",
    )
    parser.add_argument(
        "--html-report",
        nargs="?",
        const=DEFAULT_HTML_REPORT,
        help=f"Generate an HTML report. Defaults to {DEFAULT_HTML_REPORT} when no file is given.",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Only generate an HTML report from the data file; do not check cases.",
    )
    args = parser.parse_args()

    if args.delay < 0:
        parser.error("--delay must be 0 or greater")
    if args.retry_after < 0:
        parser.error("--retry-after must be 0 or greater")
    if args.stop_on_failures < 1:
        parser.error("--stop-on-failures must be 1 or greater")
    if args.max_requests is not None and args.max_requests < 1:
        parser.error("--max-requests must be 1 or greater")
    if args.start > args.end:
        parser.error("--start must be less than or equal to --end")
    if args.report_only and not args.html_report:
        args.html_report = DEFAULT_HTML_REPORT

    return args


def main() -> int:
    return check_cases(parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
