from __future__ import annotations

from conftest import ROOT
from opensuite.export_openapi import contract_text


def test_the_checked_in_contract_matches_the_code() -> None:
    checked_in = (ROOT / "contracts/openapi.json").read_text(encoding="utf-8")
    assert checked_in == contract_text(), "run: python -m opensuite.export_openapi"
