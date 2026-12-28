import json

import pytest

from rfq_agent.data_sources import agridata
from rfq_agent.tools.catalog import Catalog

# Rows shaped like the portal's answers (fields and formats of cereal, sugar and dairy prices).
WHEAT = {"memberStateCode": "FR", "memberStateName": "France", "beginDate": "02/11/2026", "endDate": "08/11/2026",
         "price": "€210,00", "unit": "TONNES", "productName": "Milling wheat", "marketName": "Rouen",
         "stageName": "Free On Board - Incoterm"}
SUGAR = {"sugarRegion": "EU Average", "price": "601.50", "unit": "Tonne", "ym": "2026/10", "contractType": "Monthly data"}
BUTTER = {"memberStateCode": "FR", "beginDate": "09/11/2026", "endDate": "15/11/2026", "price": "€715.20",
          "unit": "€/100kg", "product": "Butter"}


@pytest.mark.parametrize("raw, expected", [
    ("€200,00", 200.0), ("€1450.90", 1450.9), ("€1,450.90", 1450.9), ("821.1862", 821.1862), ("", None), ("n/a", None),
])
def test_parse_price(raw, expected):
    assert agridata.parse_price(raw) == expected


def test_monthly_mean_in_eur_per_tonne():
    second_week = {**WHEAT, "beginDate": "09/11/2026", "price": "€214,00"}
    feed = {**WHEAT, "productName": "Feed wheat", "price": "€190,00"}
    months = agridata.monthly_prices([WHEAT, second_week, feed], {"productName": "Milling wheat"})
    assert list(months.values()) == [212.0]


def test_units_are_converted_and_unknown_units_skipped():
    other_unit = {**BUTTER, "unit": "national currency/ton"}
    months = agridata.monthly_prices([BUTTER, other_unit], {"product": "Butter"})
    assert list(months.values()) == [7152.0]


def test_sugar_months_come_from_ym():
    regional = {**SUGAR, "sugarRegion": "Region 1", "price": "650"}
    months = agridata.monthly_prices([SUGAR, regional], {"sugarRegion": "EU Average", "contractType": "Monthly data"})
    assert [m.isoformat() for m in months] == ["2026-10-01"]


def test_butter_unit_of_the_portal_is_converted():
    months = agridata.monthly_prices([{**BUTTER, "unit": "100KG", "product": "BUTTER", "price": "€420.80"}],
                                     {"product": "Butter"})
    assert list(months.values()) == [4208.0]


def test_rows_outside_the_years_asked_and_duplicates_are_dropped():
    old = {**WHEAT, "beginDate": "02/11/2019"}
    assert agridata.in_years([WHEAT, old, dict(WHEAT)], [2025, 2026]) == [WHEAT]


def test_offline_build_keeps_fictional_prices_for_uncovered_products(tmp_path):
    data = tmp_path / "data"
    raw = data / "raw" / "agridata"
    raw.mkdir(parents=True)
    (data / "agridata_series.json").write_text(json.dumps({"series": [
        {"product_id": "P-SUCRE", "endpoint": "sugar/prices", "filters": {"sugarRegion": "EU Average"}}]}))
    (raw / "P-SUCRE_2026.json").write_text(json.dumps([SUGAR]))
    (data / "market_prices_fictional.csv").write_text(
        "product_id,date,price_eur_per_t\nP-SUCRE,2026-12-01,605\nP-CHOCO,2026-12-01,10900\n")
    counts = agridata.build_market_prices(data, [2026], offline=True)
    assert counts == {"P-SUCRE": 1}
    lines = (data / "market_prices.csv").read_text().splitlines()
    assert "P-SUCRE,2026-10-01,601.5,agridata,sugar/prices" in lines
    assert "P-CHOCO,2026-12-01,10900,fictional," in lines
    assert not any(line.startswith("P-SUCRE,2026-12-01") for line in lines)


def test_catalog_reads_the_extended_csv(tmp_path):
    for name in ("buyer.json", "products.json", "suppliers.json"):
        (tmp_path / name).write_text((agridata.Path("data") / name).read_text())
    (tmp_path / "market_prices.csv").write_text(
        "product_id,date,price_eur_per_t,source,series\nP-SUCRE,2026-10-01,601.5,agridata,sugar/prices\n")
    assert Catalog.load(tmp_path).market_prices[0]["price_eur_per_t"] == 601.5
