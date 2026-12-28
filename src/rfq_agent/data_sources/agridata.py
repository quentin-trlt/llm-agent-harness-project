"""Market prices from the EU Agri-food Data Portal (public API), averaged by month in EUR/t.

Raw answers are cached under data/raw/agridata/ so the catalogue can be rebuilt offline, and every
series is configured in data/agridata_series.json (endpoint, query parameters, row filters).
Chocolate has no series on the portal: products without one keep their fictional prices.
"""

import csv
import json
import logging
import re
import ssl
import statistics
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import certifi

logger = logging.getLogger(__name__)

API_BASE = "https://api.tech.ec.europa.eu/agrifood/api"
USER_AGENT = "esilv-rfq-agent/0.1 (student project)"
TIMEOUT_SECONDS = 130
RETRY_WAITS = (5, 10, 20)
RETRIED_STATUSES = {429, 500, 502, 503, 504}
# The macOS system bundle lacks the portal's root CA (GlobalSign Root R46).
SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())

UNIT_TO_EUR_PER_T = {
    "tonnes": 1.0, "tonne": 1.0, "ton": 1.0, "t": 1.0, "€/t": 1.0, "€/tonne": 1.0, "eur/t": 1.0,
    "€/100kg": 10.0, "€/100 kg": 10.0, "eur/100kg": 10.0, "100kg": 10.0,
    "€/kg": 1000.0, "eur/kg": 1000.0,
}


class AgridataError(RuntimeError):
    pass


def parse_price(raw: object) -> float | None:
    """'€200,00', '€1450.90', '€1,450.90' or '821.1862' as a float; None when unreadable."""
    text = str(raw or "").replace("€", "").replace("\u00a0", "").replace(" ", "").strip()
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(",", "")
    else:
        text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def unit_factor(unit: str) -> float | None:
    return UNIT_TO_EUR_PER_T.get(unit.strip().lower())


def row_month(row: dict) -> date | None:
    """First day of the month a row belongs to: from beginDate (dd/mm/yyyy) or ym (yyyy/mm)."""
    if begin := row.get("beginDate"):
        match = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", str(begin).strip())
        return date(int(match.group(3)), int(match.group(2)), 1) if match else None
    if ym := row.get("ym"):
        match = re.fullmatch(r"(\d{4})/(\d{2})", str(ym).strip())
        return date(int(match.group(1)), int(match.group(2)), 1) if match else None
    return None


def matches(row: dict, filters: dict[str, str]) -> bool:
    return all(str(row.get(key, "")).strip().lower() == value.lower() for key, value in filters.items())


def monthly_prices(rows: list[dict], filters: dict[str, str]) -> dict[date, float]:
    """Mean EUR/t per month of the rows that pass the filters; rows with an unknown unit are skipped."""
    by_month: dict[date, list[float]] = defaultdict(list)
    skipped_units: set[str] = set()
    for row in rows:
        if not matches(row, filters):
            continue
        month, price = row_month(row), parse_price(row.get("price"))
        factor = unit_factor(str(row.get("unit", "")))
        if factor is None:
            skipped_units.add(str(row.get("unit")))
            continue
        if month is not None and price is not None:
            by_month[month].append(price * factor)
    if skipped_units:
        logger.warning("skipped rows with unknown units: %s", ", ".join(sorted(skipped_units)))
    return {month: round(statistics.fmean(values), 2) for month, values in sorted(by_month.items())}


def in_years(rows: list[dict], years: list[int]) -> list[dict]:
    """Rows of the years asked, each once: cereal, egg and sugar prices ignore `years` and send the full history."""
    seen: set[str] = set()
    kept: list[dict] = []
    for row in rows:
        month, key = row_month(row), json.dumps(row, sort_keys=True)
        if month is not None and month.year in years and key not in seen:
            seen.add(key)
            kept.append(row)
    return kept


def fetch_json(url: str, sleep=time.sleep) -> list[dict]:
    """GET a portal endpoint. A 404 'no results' is an empty answer; 429 and 5xx are retried 3 times."""
    for attempt in range(len(RETRY_WAITS) + 1):
        request = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
        try:
            with urlopen(request, timeout=TIMEOUT_SECONDS, context=SSL_CONTEXT) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, list) else []
        except HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            if err.code == 404 and "no results" in body.lower():
                return []
            if err.code not in RETRIED_STATUSES or attempt == len(RETRY_WAITS):
                raise AgridataError(f"{url}: HTTP {err.code} {body[:200]}") from err
        except (URLError, TimeoutError) as err:
            if attempt == len(RETRY_WAITS):
                raise AgridataError(f"{url}: {err}") from err
        logger.warning("retrying %s in %s s", url, RETRY_WAITS[attempt])
        sleep(RETRY_WAITS[attempt])
    raise AssertionError("unreachable")


def series_url(series: dict, year: int) -> str:
    params = {"years": str(year), **series.get("params", {})}
    return f"{API_BASE}/{series['endpoint']}?{urlencode(params)}"


def download(series: dict, years: list[int], raw_dir: Path, offline: bool = False) -> list[dict]:
    """Rows of a series for the years asked, from the cache when present (or always, when offline)."""
    rows: list[dict] = []
    raw_dir.mkdir(parents=True, exist_ok=True)
    for year in years:
        cache = raw_dir / f"{series['product_id']}_{year}.json"
        if cache.exists():
            rows.extend(json.loads(cache.read_text(encoding="utf-8")))
            continue
        if offline:
            logger.warning("no cached answer for %s %s", series["product_id"], year)
            continue
        answer = fetch_json(series_url(series, year))
        cache.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
        rows.extend(answer)
    return rows


def build_market_prices(data_dir: Path, years: list[int], offline: bool = False) -> dict[str, int]:
    """Rewrite data/market_prices.csv: portal series where configured, fictional prices for the rest."""
    config = json.loads((data_dir / "agridata_series.json").read_text(encoding="utf-8"))
    raw_dir = data_dir / "raw" / "agridata"
    out_rows: list[dict] = []
    counts: dict[str, int] = {}
    for series in config["series"]:
        rows = in_years(download(series, years, raw_dir, offline), years)
        months = monthly_prices(rows, series.get("filters", {}))
        counts[series["product_id"]] = len(months)
        if not months:
            logger.warning("no price kept for %s: check its filters in agridata_series.json", series["product_id"])
        out_rows += [{"product_id": series["product_id"], "date": month.isoformat(), "price_eur_per_t": price,
                      "source": "agridata", "series": series["endpoint"]} for month, price in months.items()]
    covered = {row["product_id"] for row in out_rows}
    with (data_dir / "market_prices_fictional.csv").open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            if row["product_id"] not in covered:
                out_rows.append({**row, "source": "fictional", "series": ""})
    with (data_dir / "market_prices.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["product_id", "date", "price_eur_per_t", "source", "series"])
        writer.writeheader()
        writer.writerows(out_rows)
    return counts
