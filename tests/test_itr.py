"""
The department's schema is not part of this repository. To check against it, download the ITR-1
schema for AY 2026-27 from incometax.gov.in and set AIKAR_ITR1_SCHEMA to its path.
"""
import copy
import json
import os

import pytest

from aikar import (AikarException, Deductions, Donation, HouseProperty, OtherIncome, Payment, Salary,
                   Sale, TaxesPaid, Taxpayer, compute_tax, settle)
from aikar.itr import (Address, BankAccount, Filer, HomeLoan, HouseDetails, Policy, TdsEntry,
                       itr1_json, validate_itr)

SCHEMA = os.environ.get("AIKAR_ITR1_SCHEMA")
HOME = Address("12", "Andheri West", "Mumbai", "19", 400053, street="Link Road")
LOAN = HomeLoan("Some Bank", "HL12345", "2019-01-01", 5000000, 3500000)
PERSON = dict(
    date_of_birth="1990-05-01",
    salaries=Salary(1500000, basic=600000, hra=300000, rent_paid=240000, city="Mumbai",
                    professional_tax=2500, lta_exempt=20000, employer_nps=60000),
    houses=[HouseProperty(loan_interest=250000),
            HouseProperty("let_out", rent=240000, municipal_taxes=12000, loan_interest=100000)],
    other=OtherIncome(savings_interest=12000, deposit_interest=30000, dividends=5000,
                      family_pension=60000, other=100),
    sales=Sale("equity", "2023-01-01", "2025-08-01", 100000, 200000, expenses=100),
    deductions=Deductions(section_80c=180000, nps_80ccd1b=50000, health_insurance=30000,
                          parents_health_insurance=40000, parents_are_seniors=True))
FILER = dict(
    first_name="Asha", last_name="Rao", father_name="R Rao", pan="ABCPR1234F",
    date_of_birth="1990-05-01", mobile=9876543210, email="asha@example.com", address=HOME,
    place="Mumbai", bank_accounts=BankAccount("SBIN0001234", "Some Bank", "12345678901"),
    software_id="SW12345678",
    tds=[TdsEntry("Acme Ltd", "MUMA12345B", 1500000, 40000),
         TdsEntry("Some Bank", "MUMS12345B", 30000, 3000, "94A")],
    houses=[HouseDetails(HOME, LOAN), HouseDetails(HOME, LOAN, ["K Shah"])],
    investments_80c=[("PPF1", 150000), ("LIC1", 30000)], policies=Policy("Insurer", "P1", 30000),
    parents_policies=Policy("Insurer", "P2", 40000), pran="123456789012")
TAXES = TaxesPaid(tds=43000, payments=[
    Payment(10000, "2025-12-10", "0510001", 123), Payment(5000, "2026-06-10", "0510001", 124)])


def export(regime="new", filed_on="2026-07-20", person=None, filer=None, taxes=TAXES):
    person = Taxpayer(**{**PERSON, **(person or {})})
    result = compute_tax(person, regime=regime)
    settlement = settle(person, result, taxes, filed_on)
    return itr1_json(person, result, Filer(**{**FILER, **(filer or {})}), taxes, settlement)


RETURNS = {
    "old": lambda: export("old"), "new": export, "late": lambda: export(filed_on="2026-12-20"),
    "simple": lambda: export(
        person=dict(houses=[], sales=[], other=OtherIncome(), deductions=Deductions()),
        filer=dict(houses=[], tds=[]), taxes=TaxesPaid())}


@pytest.mark.skipif(not SCHEMA, reason="AIKAR_ITR1_SCHEMA is not set")
@pytest.mark.parametrize("name", RETURNS)
def test_matches_the_official_schema(name):
    assert validate_itr(RETURNS[name](), SCHEMA) == []


@pytest.mark.skipif(not SCHEMA, reason="AIKAR_ITR1_SCHEMA is not set")
def test_schema_check_finds_mistakes():
    broken = copy.deepcopy(export())
    broken["ITR"]["ITR1"]["PersonalInfo"]["PAN"] = "nope"
    del broken["ITR"]["ITR1"]["TaxPaid"]
    assert len(validate_itr(broken, SCHEMA)) == 2


@pytest.mark.parametrize("name", RETURNS)
def test_figures_add_up(name):
    """The department's own cross-checks on the figures."""
    itr = RETURNS[name]()["ITR"]["ITR1"]
    json.dumps(itr)
    income, tax, paid = itr["ITR1_IncomeDeductions"], itr["ITR1_TaxComputation"], itr["TaxPaid"]
    assert income["IncomeFromSal"] == income["NetSalary"] - income["DeductionUs16"]
    allowed = income["DeductUndChapVIA"]["TotalChapVIADeductions"]
    assert abs(income["TotalIncome"] - (income["GrossTotIncomeIncLTCG112A"] - allowed)) <= 5
    assert tax["GrossTaxLiability"] == tax["TaxPayableOnRebate"] + tax["EducationCess"]
    assert tax["TotTaxPlusIntrstPay"] == tax["NetTaxLiability"] + tax["TotalIntrstPay"]
    due = tax["TotTaxPlusIntrstPay"] - paid["TaxesPaid"]["TotalTaxesPaid"]
    assert abs(due - (paid["BalTaxPayable"] - itr["Refund"]["RefundDue"])) <= 5


def test_old_regime_schedules():
    itr = export("old")["ITR"]["ITR1"]
    assert itr["FilingStatus"]["OptOutNewTaxRegime"] == "Y"
    assert itr["ScheduleEA10_13A"]["EligbleExmpAllwncUs13A"] == 180000
    assert itr["Schedule80C"]["TotalAmt"] == 180000
    claimed, allowed = (itr["ITR1_IncomeDeductions"][key]["Section80C"]
                        for key in ("UsrDeductUndChapVIA", "DeductUndChapVIA"))
    assert (claimed, allowed) == (180000, 150000)
    assert itr["Schedule80D"]["Sec80DSelfFamSrCtznHealth"]["EligibleAmountOfDedn"] == 65000
    assert "Schedule80C" not in export("new")["ITR"]["ITR1"]


@pytest.mark.parametrize("change, message", [
    (dict(person=dict(director=True)), "Use ITR-2"),
    (dict(regime="old", filed_on="2026-12-20"), "not available in a late return"),
    (dict(regime="old", person=dict(deductions=Deductions(donations=Donation(100)))), "80G"),
    (dict(filer=dict(tds=[])), "adds up to 0"),
    (dict(regime="old", filer=dict(investments_80c=[])), "investments_80c"),
    (dict(regime="old", filer=dict(pran="")), "pran"),
    (dict(regime="old", filer=dict(policies=[])), "policies"),
    (dict(filer=dict(houses=[])), "one HouseDetails"),
    (dict(taxes=TaxesPaid(tds=43000, payments=Payment(1, "2026-01-01"))), "bsr_code"),
    (dict(filer=dict(pan="abc")), "ABCDE1234F"),
    (dict(filer=dict(software_id="")), "SW12345678")])
def test_refuses_what_it_cannot_write(change, message):
    with pytest.raises(AikarException, match=message):
        export(**change)
