"""Deductions from total income (Chapter VI-A of the 1961 Act)."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict

from aikar.models import ZERO, Taxpayer
from aikar.rules import YearRules

LAKH = 100000
CASH_DONATION_LIMIT = 2000
INDIVIDUAL_ONLY = ("nps_80ccd1", "nps_80ccd1b", "education_loan_interest", "home_loan_80ee",
                   "home_loan_80eea", "vehicle_loan_80eeb", "own_disability")


def employer_nps_deduction(person: Taxpayer, rules: YearRules, regime: str) -> Decimal:
    limits = rules.regime(regime)
    return sum((
        min(s.employer_nps, (s.basic or ZERO) * (
            limits.government_nps_rate if s.government else limits.employer_nps_rate))
        for s in person.salaries), ZERO)


def allowed_deductions(person: Taxpayer, rules: YearRules, regime: str,
                       gross_income: Decimal, notes: list) -> Dict[str, Decimal]:
    """
    Deductions by section, after limits. gross_income is gross total income without gains and
    winnings taxed at special rates, because these deductions cannot be set against them.
    """
    allowed = {"80CCD(2)": employer_nps_deduction(person, rules, regime)}
    if regime == "old":
        _old_regime_deductions(person, rules, gross_income, allowed, notes)

    remaining = max(ZERO, gross_income)
    for section, amount in allowed.items():
        allowed[section] = min(amount, remaining)
        remaining -= allowed[section]
    return {section: amount for section, amount in allowed.items() if amount}


def _old_regime_deductions(person, rules, gross_income, allowed, notes):
    claims, other = person.deductions, person.other
    age = person.age_in(rules.year)
    individual = person.kind == "individual"
    senior = individual and person.resident and age >= 60
    if not individual:
        ignored = [name for name in INDIVIDUAL_ONLY if getattr(claims, name)]
        if ignored:
            notes.append(f"Ignored for an HUF: {', '.join(ignored)}.")

    basic = sum((s.basic or ZERO for s in person.salaries), ZERO)
    own_nps = ZERO
    if individual:
        nps_limit = basic / 10 if person.salaries else gross_income / 5
        own_nps = min(claims.nps_80ccd1, nps_limit)
    allowed["80C"] = min(claims.section_80c + own_nps, Decimal(150000))

    allowed["80D"] = min(claims.health_insurance, Decimal(50000 if senior else 25000)) + min(
        claims.parents_health_insurance, Decimal(50000 if claims.parents_are_seniors else 25000))

    if person.resident:
        disability = {None: ZERO, "normal": Decimal(75000), "severe": Decimal(125000)}
        allowed["80DD"] = disability[claims.disabled_dependent]
        allowed["80DDB"] = min(claims.disease_treatment,
                               Decimal(LAKH if claims.patient_is_senior else 40000))
        if individual:
            allowed["80U"] = disability[claims.own_disability]
    elif claims.disabled_dependent or claims.disease_treatment or claims.own_disability:
        notes.append("Ignored 80DD, 80DDB and 80U: they are only for residents.")

    if individual:
        allowed["80CCD(1B)"] = min(claims.nps_80ccd1b, Decimal(50000))
        allowed["80E"] = claims.education_loan_interest
        allowed["80EE"] = min(claims.home_loan_80ee, Decimal(50000))
        allowed["80EEA"] = min(claims.home_loan_80eea, Decimal(150000))
        allowed["80EEB"] = min(claims.vehicle_loan_80eeb, Decimal(150000))
        if allowed["80EE"] and allowed["80EEA"]:
            notes.append("80EE and 80EEA cannot be claimed together, so 80EE was left out.")
            allowed["80EE"] = ZERO

    if senior:
        allowed["80TTB"] = min(other.savings_interest + other.deposit_interest, Decimal(50000))
    else:
        allowed["80TTA"] = min(other.savings_interest, Decimal(10000))
    allowed["80GGC"] = claims.political_donations

    # 80GG and 80G depend on income after all the other deductions
    if claims.rent_80gg:
        if any(s.hra for s in person.salaries):
            notes.append("Ignored 80GG: it is only for people who get no HRA.")
        else:
            income = max(ZERO, gross_income - sum(allowed.values(), ZERO))
            allowed["80GG"] = max(ZERO, min(
                Decimal(60000), income / 4, claims.rent_80gg - income / 10))
    if claims.donations:
        income = max(ZERO, gross_income - sum(allowed.values(), ZERO))
        allowed["80G"] = _donations(claims.donations, income, notes)


def _donations(donations, income, notes) -> Decimal:
    totals = {(percent, limited): ZERO for percent in (100, 50) for limited in (False, True)}
    for donation in donations:
        if donation.cash and donation.amount > CASH_DONATION_LIMIT:
            notes.append(f"Ignored a cash donation of {donation.amount}: the most allowed in cash "
                         f"is {CASH_DONATION_LIMIT}.")
            continue
        totals[donation.percent, donation.limited] += donation.amount
    qualifying_limit = income / 10
    full = min(totals[100, True], qualifying_limit)
    half = min(totals[50, True], qualifying_limit - full)
    return totals[100, False] + full + (totals[50, False] + half) / 2
