"""Write an ITR-1 (Sahaj) return as JSON in the Income Tax Department's format."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from aikar._validation import round_rupee, to_date
from aikar.engine import TaxResult, house_incomes, salary_income
from aikar.exceptions import AikarException
from aikar.filing import Settlement, TaxesPaid, suggest_form
from aikar.hra import hra_exempt_part
from aikar.models import ZERO, Taxpayer, _as_list, _choice, _Input
from aikar.rules import get_rules

ITR1_YEAR = "2025-26"
EMPLOYER_CATEGORIES = ("CGOV", "SGOV", "PSU", "PE", "PESG", "PEPS", "PEO", "OTH", "NA")
# These need schedules that are not written yet
UNSUPPORTED = {
    "disabled_dependent": "80DD", "own_disability": "80U", "disease_treatment": "80DDB",
    "education_loan_interest": "80E", "home_loan_80ee": "80EE", "home_loan_80eea": "80EEA",
    "vehicle_loan_80eeb": "80EEB", "donations": "80G", "rent_80gg": "80GG",
    "political_donations": "80GGC"}


@dataclass
class Address(_Input):
    """state: two-digit code used in return forms, e.g. '19' for Maharashtra."""
    house: str
    area: str
    city: str
    state: str
    pin: int
    street: str = ""

    def __post_init__(self):
        if not re.fullmatch(r"\d{2}", str(self.state)):
            raise AikarException("Address.state must be a two-digit code, e.g. '19'.")
        if not re.fullmatch(r"[1-9]\d{5}", str(self.pin)):
            raise AikarException("Address.pin must be a six-digit PIN code.")


@dataclass
class BankAccount(_Input):
    """kind: 'SB' savings, 'CA' current, 'CC' cash credit, 'OD' overdraft, 'NRO' or 'OTH'."""
    ifsc: str
    bank: str
    number: str
    kind: str = "SB"
    refund: bool = True


@dataclass
class TdsEntry(_Input):
    """
    Tax deducted by one employer, bank or other payer. For salary leave section empty; otherwise
    use the code in the return form, e.g. '94A' for bank interest or '194' for dividends.
    """
    name: str
    tan: str
    income: Decimal
    tax: Decimal
    section: str = ""

    _money = ("income", "tax")

    def __post_init__(self):
        self._clean_money()


@dataclass
class HomeLoan(_Input):
    """The loan behind the interest claimed on a house. bank: False if the lender is not a bank."""
    lender: str
    account: str
    taken_on: date
    amount: Decimal
    outstanding: Decimal
    bank: bool = True

    _money = ("amount", "outstanding")

    def __post_init__(self):
        self._clean_money()
        self.taken_on = to_date("HomeLoan.taken_on", self.taken_on)


@dataclass
class HouseDetails(_Input):
    """Details of a house, in the same order as Taxpayer.houses. tenants: names, if let out."""
    address: Address
    loan: Optional[HomeLoan] = None
    tenants: List[str] = field(default_factory=list)

    _nested = {"address": Address, "loan": HomeLoan}


@dataclass
class Policy(_Input):
    """A health insurance policy."""
    insurer: str
    number: str
    premium: Decimal

    _money = ("premium",)

    def __post_init__(self):
        self._clean_money()


@dataclass
class Filer(_Input):
    """
    Personal details for the return.

    software_id: the 'SW' number the department gives to approved return software. aikar has none,
        so you need your own to upload the file.
    investments_80c: (document number, amount) pairs that add up to Deductions.section_80c.
    policies, parents_policies: health insurance behind the 80D claim.
    pran: NPS account number, needed to claim your own NPS.
    """
    first_name: str
    last_name: str
    father_name: str
    pan: str
    date_of_birth: date
    mobile: int
    email: str
    address: Address
    place: str
    bank_accounts: List[BankAccount]
    software_id: str
    middle_name: str = ""
    aadhaar: str = ""
    employer_category: str = "OTH"
    tds: List[TdsEntry] = field(default_factory=list)
    houses: List[HouseDetails] = field(default_factory=list)
    investments_80c: list = field(default_factory=list)
    policies: List[Policy] = field(default_factory=list)
    parents_policies: List[Policy] = field(default_factory=list)
    pran: str = ""

    _nested = {"address": Address, "bank_accounts": BankAccount, "tds": TdsEntry,
               "houses": HouseDetails, "policies": Policy, "parents_policies": Policy}

    def __post_init__(self):
        self.date_of_birth = to_date("Filer.date_of_birth", self.date_of_birth)
        _choice("Filer.employer_category", self.employer_category, EMPLOYER_CATEGORIES)
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", self.pan):
            raise AikarException("Filer.pan must look like ABCDE1234F.")
        if not re.fullmatch(r"SW[0-9]{8}", self.software_id):
            raise AikarException("Filer.software_id must look like SW12345678.")
        for name in ("bank_accounts", "tds", "houses", "policies", "parents_policies"):
            setattr(self, name, _as_list(getattr(self, name), self._nested[name]))
        if not self.bank_accounts:
            raise AikarException("Filer needs at least one bank account.")


def itr1_json(person: Taxpayer, result: TaxResult, filer: Filer, taxes: TaxesPaid,
              settlement: Settlement) -> dict:
    """
    An ITR-1 for financial year 2025-26 (assessment year 2026-27) as a dict to save as JSON.

    Raises if ITR-1 does not suit this person, or if a deduction needs a schedule aikar cannot
    write. Check the file with validate_itr() and review it on the portal before you submit it.
    """
    if result.year != ITR1_YEAR:
        raise AikarException(f"ITR-1 export is only for {ITR1_YEAR}.")
    suggestion = suggest_form(person, result)
    if suggestion.form != "ITR-1":
        raise AikarException(f"Use {suggestion.form}, not ITR-1: {'; '.join(suggestion.reasons)}.")
    old = result.regime == "old"
    late = settlement.filed_on > suggestion.due_date
    if old:
        blocked = [section for name, section in UNSUPPORTED.items()
                   if getattr(person.deductions, name)]
        if blocked:
            raise AikarException(f"ITR-1 export cannot write these schedules yet: "
                                 f"{', '.join(blocked)}.")
    _check_tds(filer, taxes)

    itr = {
        "CreationInfo": {
            "SWVersionNo": "1.0", "SWCreatedBy": filer.software_id,
            "JSONCreatedBy": filer.software_id,
            "JSONCreationDate": settlement.filed_on.isoformat(),
            "IntermediaryCity": filer.place[:25], "Digest": "-"},
        "Form_ITR1": {
            "FormName": "ITR-1", "Description": "For individuals with income from salary, up to "
            "two houses and other sources", "AssessmentYear": "2026", "SchemaVer": "Ver1.0",
            "FormVer": "Ver1.0"},
        "PersonalInfo": _personal_info(filer),
        "FilingStatus": {
            "ReturnFileSec": 12 if late else 11, "OptOutNewTaxRegime": "Y" if old else "N",
            "SeventhProvisio139": "N", "AsseseeRepFlg": "N",
            "ItrFilingDueDate": suggestion.due_date.isoformat()},
        "ITR1_IncomeDeductions": _income(person, result, filer),
        "ITR1_TaxComputation": _tax(result, settlement),
        "TaxPaid": {
            "TaxesPaid": _taxes_paid(taxes, result), "BalTaxPayable": settlement.balance},
        "Refund": {"RefundDue": settlement.refund, "BankAccountDtls": {"AddtnlBankDetails": [
            {"IFSCCode": account.ifsc, "BankName": account.bank, "BankAccountNo": account.number,
             "AccountType": account.kind, "UseForRefund": "true" if account.refund else "false"}
            for account in filer.bank_accounts]}},
        "Verification": {
            "Declaration": {"AssesseeVerName": _full_name(filer), "FatherName": filer.father_name,
                            "AssesseeVerPAN": filer.pan},
            "Capacity": "S", "Place": filer.place},
    }
    if old:
        itr.update(_old_regime_schedules(person, result, filer))
    itr.update(_tax_schedules(filer, taxes))
    shares = [gain for gain in result.gains if gain.rule.section == "112A"]
    if shares:
        itr["LTCG112A"] = {
            "TotSaleCnsdrn": round_rupee(sum(g.sale.proceeds - g.sale.expenses for g in shares)),
            "TotCstAcqisn": round_rupee(sum(g.cost for g in shares)),
            "LongCap112A": _gains_112a(result)}
    return {"ITR": {"ITR1": itr}}


def _check_tds(filer, taxes):
    listed = sum((entry.tax for entry in filer.tds), ZERO)
    if listed != taxes.tds:
        raise AikarException(f"Filer.tds adds up to {listed}, but TaxesPaid.tds is {taxes.tds}.")
    if taxes.tcs:
        raise AikarException("ITR-1 export cannot write the TCS schedule yet.")
    if any(not p.bsr_code or p.challan_no is None for p in taxes.payments):
        raise AikarException("Each payment needs bsr_code and challan_no from the challan.")


def _full_name(filer) -> str:
    return " ".join(part for part in (filer.first_name, filer.middle_name, filer.last_name) if part)


def _personal_info(filer) -> dict:
    name = {"FirstName": filer.first_name, "MiddleName": filer.middle_name,
            "SurNameOrOrgName": filer.last_name}
    address = {
        "ResidenceNo": filer.address.house, "RoadOrStreet": filer.address.street,
        "LocalityOrArea": filer.address.area, "CityOrTownOrDistrict": filer.address.city,
        "StateCode": str(filer.address.state), "CountryCode": "91",
        "PinCode": int(filer.address.pin), "CountryCodeMobile": 91, "MobileNo": int(filer.mobile),
        "EmailAddress": filer.email}
    info = {
        "AssesseeName": _without_blanks(name), "PAN": filer.pan, "Address": _without_blanks(address),
        "SecondaryAdd": "N", "DOB": filer.date_of_birth.isoformat(),
        "EmployerCategory": filer.employer_category}
    if filer.aadhaar:
        info["AadhaarCardNo"] = filer.aadhaar
    return info


def _without_blanks(values: dict) -> dict:
    return {key: value for key, value in values.items() if value != ""}


def _gains_112a(result) -> int:
    return round_rupee(sum((i.amount for i in result.special_income if i.section == "112A"), ZERO))


def _income(person, result, filer) -> dict:
    rules = get_rules(result.year)
    old = result.regime == "old"
    salary = salary_income(person, rules, result.regime)
    allowances = _exempt_allowances(person, result) if old else []
    other_exempt = sum((s.exempt_allowances for s in person.salaries), ZERO)
    if other_exempt:
        raise AikarException("ITR-1 export needs the section for Salary.exempt_allowances, which "
                             "aikar does not record. Fill in that return on the portal.")
    exempt = sum(item["SalOthAmount"] for item in allowances)
    gross = round_rupee(salary["gross"])
    standard = round_rupee(salary["standard_deduction"])
    professional_tax = round_rupee(salary["professional_tax"])
    section_16 = standard + professional_tax
    income = {
        "GrossSalary": gross, "Salary": gross, "PerquisitesValue": 0, "ProfitsInSalary": 0,
        "AllwncExemptUs10": {"AllwncExemptUs10Dtls": allowances, "TotalAllwncExemptUs10": exempt},
        "NetSalary": gross - exempt, "DeductionUs16": section_16, "DeductionUs16ia": standard,
        "EntertainmentAlw16ii": 0, "ProfessionalTaxUs16iii": professional_tax,
        "IncomeFromSal": gross - exempt - section_16}

    houses = _houses(person, result, filer)
    house_total = sum(house["Rentdetails"]["IncomeOfHP"] for house in houses)
    if houses:
        income["PropertyDetails"] = houses
    income["TotalIncomeChargeableUnHP"] = house_total

    sources, pension_deduction = _other_sources(person, rules.regime(result.regime))
    others = sum(item["OthSrcOthAmount"] for item in sources) - pension_deduction
    income["IncomeOthSrc"] = others
    if sources:
        income["OthersInc"] = {"OthersIncDtlsOthSrc": sources}
    if pension_deduction:
        income["DeductionUs57iia"] = pension_deduction

    gains = _gains_112a(result)
    # A house property loss cannot reduce other income in the new regime
    usable_house = house_total if old else max(0, house_total)
    gross_total = income["IncomeFromSal"] + usable_house + others
    if abs(gross_total + gains - result.gross_total_income) > 2:
        raise AikarException("The figures do not fit ITR-1. Please report this as a bug.")
    income["GrossTotIncome"] = gross_total
    income["GrossTotIncomeIncLTCG112A"] = gross_total + gains
    income["UsrDeductUndChapVIA"] = _claimed_deductions(person, result, filer)
    income["DeductUndChapVIA"] = _allowed_deductions(result.deductions)
    income["TotalIncome"] = result.total_income
    return income


def _exempt_allowances(person, result) -> List[dict]:
    amounts = (
        ("10(5)", sum((s.lta_exempt for s in person.salaries), ZERO)),
        ("10(13A)", sum((hra_exempt_part(s, result.year) for s in person.salaries), ZERO)),
        ("10(14)(ii)", sum((s.old_regime_allowances for s in person.salaries), ZERO)))
    return [{"SalNatureDesc": section, "SalOthAmount": round_rupee(amount)}
            for section, amount in amounts if amount]


def _houses(person, result, filer) -> List[dict]:
    if len(filer.houses) != len(person.houses):
        raise AikarException("Filer.houses needs one HouseDetails for each house.")
    rows = []
    for number, (item, details) in enumerate(
            zip(house_incomes(person.houses, result.regime, []), filer.houses), 1):
        if item.house.share != 1:
            raise AikarException("ITR-1 export cannot write co-owned houses yet.")
        let_out = item.house.use == "let_out"
        rent = round_rupee(item.house.rent) if let_out else 0
        value = round_rupee(item.annual_value)
        repairs = round_rupee(item.standard_deduction)
        interest = round_rupee(item.interest)
        rent_details = {
            "AnnualLetableValue": rent, "RentNotRealized": 0, "LocalTaxes": rent - value,
            "TotalUnrealizedAndTax": rent - value, "BalanceALV": value,
            "AnnualOfPropOwned": value, "ThirtyPercentOfBalance": repairs,
            "IntOnBorwCap": interest, "TotalDeduct": repairs + interest,
            "ArrearsUnrealizedRentRcvd": 0, "IncomeOfHP": value - repairs - interest}
        if interest:
            if details.loan is None:
                raise AikarException("HouseDetails.loan is needed to claim loan interest.")
            loan = details.loan
            rent_details["Section24B"] = {"Section24BDtls": [{
                "LoanTknFrom": "B" if loan.bank else "I", "BankOrInstnName": loan.lender,
                "LoanAccNoOfBankOrInstnRefNo": loan.account,
                "DateofLoan": loan.taken_on.isoformat(), "TotalLoanAmt": round_rupee(loan.amount),
                "LoanOutstndngAmt": round_rupee(loan.outstanding), "InterestUs24B": interest}],
                "TotalInterestUs24B": interest}
        address = details.address
        row = {
            "HPSNo": number, "AddressDetailWithZipCode": {
                "AddrDetail": f"{address.house} {address.street} {address.area}"[:50],
                "CityOrTownOrDistrict": address.city, "StateCode": str(address.state),
                "CountryCode": "91", "PinCode": int(address.pin)},
            "PropertyOwner": "SE", "PropCoOwnedFlg": "NO", "AsseseeShareProperty": 100,
            "ifLetOut": "L" if let_out else "S", "Rentdetails": rent_details}
        if let_out and details.tenants:
            row["TenantDetails"] = [{"TenantSNo": i, "NameofTenant": tenant}
                                    for i, tenant in enumerate(details.tenants, 1)]
        rows.append(row)
    return rows


def _other_sources(person, limits):
    other = person.other
    if other.dividend_interest:
        raise AikarException("ITR-1 has no place for interest deducted from dividends.")
    amounts = (("SAV", other.savings_interest), ("IFD", other.deposit_interest),
               ("FAP", other.family_pension), ("DIV", other.dividends), ("OTH", other.other))
    rows = []
    for kind, amount in amounts:
        if not amount:
            continue
        row = {"OthSrcNatureDesc": kind, "OthSrcOthAmount": round_rupee(amount)}
        if kind == "OTH":
            row["OthSrcOthNatOfInc"] = "Other income"
        if kind == "DIV":
            # aikar does not record dates, so the whole amount goes in the last period. The split
            # only affects interest on late advance tax.
            row["DividendInc"] = {"DateRange": {
                "Upto15Of6": 0, "Upto15Of9": 0, "Up16Of9To15Of12": 0, "Up16Of12To15Of3": 0,
                "Up16Of3To31Of3": round_rupee(amount)}}
        rows.append(row)
    pension = other.family_pension
    return rows, round_rupee(min(pension / 3, Decimal(limits.family_pension_cap)))


SECTION_FIELDS = {
    "80C": "Section80C", "80CCC": "Section80CCC", "80CCD(1)": "Section80CCDEmployeeOrSE",
    "80CCD(1B)": "Section80CCD1B", "80CCD(2)": "Section80CCDEmployer", "80D": "Section80D",
    "80DD": "Section80DD", "80DDB": "Section80DDB", "80E": "Section80E", "80EE": "Section80EE",
    "80EEA": "Section80EEA", "80EEB": "Section80EEB", "80G": "Section80G", "80GG": "Section80GG",
    "80GGA": "Section80GGA", "80GGC": "Section80GGC", "80U": "Section80U",
    "80TTA": "Section80TTA", "80TTB": "Section80TTB", "80CCH": "AnyOthSec80CCH"}


def _allowed_deductions(amounts: dict) -> dict:
    values = {name: amounts.get(section, 0) for section, name in SECTION_FIELDS.items()}
    return {**values, "TotalChapVIADeductions": sum(values.values())}


def _claimed_deductions(person, result, filer) -> dict:
    """What was claimed before limits. For 80C it must match the total of Schedule 80C."""
    claimed = dict(result.deductions)
    if "80C" in claimed:
        claimed["80C"] = round_rupee(person.deductions.section_80c)
    values = _allowed_deductions(claimed)
    if filer.pran:
        values["PRANDtls"] = [{"PRANNum": filer.pran}]
    return values


def _tax(result, settlement) -> dict:
    before_rebate = result.slab_tax + result.special_tax
    after_rebate = before_rebate - result.rebate
    if result.surcharge or result.foreign_tax_credit:
        raise AikarException("ITR-1 has no place for surcharge or foreign tax credit.")
    return {
        "TotalTaxPayable": before_rebate, "Rebate87A": result.rebate,
        "TaxPayableOnRebate": after_rebate, "EducationCess": result.cess,
        "GrossTaxLiability": after_rebate + result.cess, "Section89": 0,
        "NetTaxLiability": after_rebate + result.cess,
        "TotalIntrstPay": settlement.interest + settlement.late_fee,
        "IntrstPay": {
            "IntrstPayUs234A": settlement.interest_234a, "IntrstPayUs234B": settlement.interest_234b,
            "IntrstPayUs234C": settlement.interest_234c, "LateFilingFee234F": settlement.late_fee},
        "TotTaxPlusIntrstPay": after_rebate + result.cess + settlement.interest
        + settlement.late_fee}


def _taxes_paid(taxes, result) -> dict:
    rules = get_rules(result.year)
    paid = {"AdvanceTax": round_rupee(taxes.advance_tax(rules)), "TDS": round_rupee(taxes.tds),
            "TCS": 0, "SelfAssessmentTax": round_rupee(taxes.self_assessment_tax(rules))}
    return {**paid, "TotalTaxesPaid": sum(paid.values())}


def _tax_schedules(filer, taxes) -> dict:
    schedules = {}

    def payer(entry):
        return {"TAN": entry.tan, "EmployerOrDeductorOrCollecterName": entry.name}

    salary = [entry for entry in filer.tds if not entry.section]
    if salary:
        schedules["TDSonSalaries"] = {
            "TDSonSalary": [{"EmployerOrDeductorOrCollectDetl": payer(entry),
                             "IncChrgSal": round_rupee(entry.income),
                             "TotalTDSSal": round_rupee(entry.tax)} for entry in salary],
            "TotalTDSonSalaries": sum(round_rupee(entry.tax) for entry in salary)}
    other = [entry for entry in filer.tds if entry.section]
    if other:
        schedules["TDSonOthThanSals"] = {
            "TDSonOthThanSal": [{
                "EmployerOrDeductorOrCollectDetl": payer(entry), "TDSSection": entry.section,
                "AmtForTaxDeduct": round_rupee(entry.income), "DeductedYr": ITR1_YEAR[:4],
                "TotTDSOnAmtPaid": round_rupee(entry.tax),
                "ClaimOutOfTotTDSOnAmtPaid": round_rupee(entry.tax)} for entry in other],
            "TotalTDSonOthThanSals": sum(round_rupee(entry.tax) for entry in other)}
    if taxes.payments:
        schedules["TaxPayments"] = {
            "TaxPayment": [{"BSRCode": p.bsr_code, "DateDep": p.on.isoformat(),
                            "SrlNoOfChaln": int(p.challan_no), "Amt": round_rupee(p.amount)}
                           for p in taxes.payments],
            "TotalTaxPayments": sum(round_rupee(p.amount) for p in taxes.payments)}
    return schedules


def _old_regime_schedules(person, result, filer) -> dict:
    claims, schedules = person.deductions, {}
    if (claims.nps_80ccd1 or claims.nps_80ccd1b) and not filer.pran:
        raise AikarException("Filer.pran is needed to claim your own NPS.")
    if claims.nps_80ccd1:
        raise AikarException("ITR-1 export cannot write 80CCD(1) yet. Enter it on the portal.")

    if result.deductions.get("80C"):
        rows = [{"IdentificationNo": str(number), "Amount": round_rupee(amount)}
                for number, amount in filer.investments_80c]
        total = sum(row["Amount"] for row in rows)
        if total != round_rupee(claims.section_80c):
            raise AikarException(f"Filer.investments_80c adds up to {total}, but "
                                 f"Deductions.section_80c is {claims.section_80c}.")
        schedules["Schedule80C"] = {"Schedule80CDtls": rows, "TotalAmt": total}

    if result.deductions.get("80D"):
        schedules["Schedule80D"] = {
            "Sec80DSelfFamSrCtznHealth": _health_schedule(person, result, filer)}

    hra = [s for s in person.salaries if hra_exempt_part(s, result.year)]
    if hra:
        if len(hra) > 1 or hra[0].hra_exempt is not None:
            raise AikarException("ITR-1 export can write HRA for one employer, with hra, basic, "
                                 "rent_paid and city.")
        salary = hra[0]
        metro = salary.city.strip().lower() in get_rules(result.year).hra_metros
        schedules["ScheduleEA10_13A"] = {
            "Placeofwork": "1" if metro else "2", "ActlHRARecv": round_rupee(salary.hra),
            "ActlRentPaid": round_rupee(salary.rent_paid),
            "DtlsSalUsSec171": round_rupee(salary.gross), "BasicSalary": round_rupee(salary.basic),
            "ActlRentPaid10Per": round_rupee(salary.rent_paid - salary.basic / 10),
            "Sal40Or50Per": round_rupee(salary.basic * (5 if metro else 4) / 10),
            "EligbleExmpAllwncUs13A": round_rupee(hra_exempt_part(salary, result.year))}
    return schedules


def _health_schedule(person, result, filer) -> dict:
    """Schedule 80D. Every claim must be backed by policies."""
    claims = person.deductions
    senior = person.age_in(result.year) >= 60
    schedule = {"SeniorCitizenFlag": "S", "ParentsSeniorCitizenFlag": "P"}
    groups = (
        ("policies", claims.health_insurance, senior, "SeniorCitizenFlag",
         ("SelfAndFamily", "HealthInsPremSlfFam", "Sec80DSelfFamHIDtls"),
         ("SelfAndFamilySeniorCitizen", "HlthInsPremSlfFamSrCtzn", "Sec80DSelfFamSrCtznHIDtls")),
        ("parents_policies", claims.parents_health_insurance, claims.parents_are_seniors,
         "ParentsSeniorCitizenFlag",
         ("Parents", "HlthInsPremParents", "Sec80DParentsHIDtls"),
         ("ParentsSeniorCitizen", "HlthInsPremParentsSrCtzn", "Sec80DParentsSrCtznHIDtls")))
    for name, claimed, is_senior, flag, normal_fields, senior_fields in groups:
        if not claimed:
            continue
        policies = getattr(filer, name)
        paid = sum((policy.premium for policy in policies), ZERO)
        if paid != claimed:
            raise AikarException(f"Filer.{name} adds up to {paid}, but the 80D claim is {claimed}.")
        allowed, premium, details = senior_fields if is_senior else normal_fields
        schedule[flag] = "Y" if is_senior else "N"
        schedule[allowed] = min(round_rupee(claimed), 50000 if is_senior else 25000)
        schedule[premium] = round_rupee(claimed)
        schedule[details] = {
            "Sch80DInsDtls": [{"InsurerName": p.insurer, "PolicyNo": p.number,
                               "HealthInsAmt": round_rupee(p.premium)} for p in policies],
            "TotalPayments": round_rupee(paid)}
    schedule["EligibleAmountOfDedn"] = result.deductions["80D"]
    return schedule


def validate_itr(return_json: dict, schema_path) -> List[str]:
    """
    Check a return against the department's JSON schema. Returns the problems found.

    Download the schema from incometax.gov.in (Downloads, then the assessment year). It needs the
    jsonschema package: pip install aikar[itr]. The portal makes more checks than the schema does.
    """
    try:
        import jsonschema
    except ImportError:
        raise AikarException("Install jsonschema to use this: pip install aikar[itr]") from None
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8-sig"))
    validator = jsonschema.validators.validator_for(schema)(schema)
    return [f"{'/'.join(str(part) for part in error.absolute_path)}: {error.message}"
            for error in validator.iter_errors(return_json)]
