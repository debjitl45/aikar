from aikar._validation import require_amount
from aikar.deduction_validation_and_clubbing import classify_and_sanitize_deductions
from aikar.exceptions import AikarException
from aikar.rules import get_rules

CESS_RATE = 0.04
DEFAULT_YEAR = '2025-26'


def _as_floats(bands):
    return [(float('inf') if limit is None else limit, float(rate)) for limit, rate in bands]


# FY 2025-26 rates. Other years come from aikar.rules.
NEW_REGIME_SLABS = _as_floats(get_rules(DEFAULT_YEAR).new.slabs)
# (taxable income above which the rate applies, surcharge rate)
NEW_REGIME_SURCHARGE = _as_floats(get_rules(DEFAULT_YEAR).new.surcharge)
OLD_REGIME_SURCHARGE = _as_floats(get_rules(DEFAULT_YEAR).old.surcharge)


def _slab_tax(taxable_income, slabs):
    tax = 0
    previous_limit = 0
    for limit, rate in slabs:
        if taxable_income <= previous_limit:
            break
        tax += (min(taxable_income, limit) - previous_limit) * rate
        previous_limit = limit
    return tax


def _surcharge(taxable_income, tax, slabs, surcharge_bands):
    crossed = [band for band in surcharge_bands if taxable_income > band[0]]
    if not crossed:
        return 0
    threshold, rate = crossed[-1]
    rate_below = crossed[-2][1] if len(crossed) > 1 else 0
    # Marginal relief: crossing a threshold cannot cost more than the income earned above it
    tax_at_threshold = _slab_tax(threshold, slabs) * (1 + rate_below)
    most_payable = tax_at_threshold + (taxable_income - threshold)
    return min(tax * rate, most_payable - tax)


class IncomeTaxCalculator:
    """
    Income tax on the salary of a resident individual.

    For other income, sales, or a comparison of regimes, use aikar.compute_tax().

    deductions: amounts keyed by section or common name, e.g. {'80C': 150000, 'HRA': 90000}.
        'HRA' is the exempt part of HRA, not the HRA received.
    basic_salary: yearly basic salary + DA, which sets the limit on employer NPS (80CCD(2)).
        If it is left out, the limit is worked out on the whole income, which is too generous.
    government_employee: raises the old regime's employer NPS limit from 10% to 14%.
    parents_are_seniors: raises the limit on '80D parents' from 25,000 to 50,000.
    year: financial year, e.g. '2025-26'.
    """

    def __init__(self, income, age, regime, deductions=None, *, basic_salary=None,
                 government_employee=False, parents_are_seniors=False, year=DEFAULT_YEAR):
        self.income = income
        self.age = age
        self.regime = regime.lower()
        self.deductions = {} if deductions is None else deductions
        self.basic_salary = basic_salary
        self.government_employee = government_employee
        self.parents_are_seniors = parents_are_seniors
        self.year = year
        self.validation()

    def validation(self):
        if self.regime not in ['new', 'old']:
            raise AikarException("Invalid regime. Please choose 'new' or 'old'.")
        if self.age < 0 or self.age > 100:
            raise AikarException("Invalid age. Age should be between 0 and 100.")
        get_rules(self.year)
        require_amount("Income", self.income)
        if self.basic_salary is not None:
            require_amount("Basic salary", self.basic_salary)
            if self.basic_salary > self.income:
                raise AikarException("Basic salary cannot be more than income.")
        for key, value in self.deductions.items():
            if not isinstance(key, str):
                raise AikarException(f"Deduction key '{key}' must be a string.")
            require_amount(f"Deduction value for '{key}'", value)

    def _allowed_deductions(self):
        limits = get_rules(self.year).regime(self.regime)
        employer_nps_rate = float(
            limits.government_nps_rate if self.government_employee else limits.employer_nps_rate)
        salary = self.income if self.basic_salary is None else self.basic_salary
        allowed = classify_and_sanitize_deductions(
            self.deductions,
            age=self.age,
            parents_are_seniors=self.parents_are_seniors,
            employer_nps_limit=round(salary * employer_nps_rate),
        )
        if self.regime == 'new':  # new regime considers only 80CCD(2)/corporate NPS
            allowed = {"80CCD(2)": allowed["80CCD(2)"]}
        return {section: amount for section, amount in allowed.items() if amount}

    def calculate(self):
        self.validation()
        limits = get_rules(self.year).regime(self.regime)
        standard_deduction = limits.standard_deduction
        slabs = _as_floats(limits.slabs_for_age(self.age))
        surcharge_bands = _as_floats(limits.surcharge)
        rebate_limit = limits.rebate_income_limit
        slab_tax_label = "Tax Before Rebate" if self.regime == 'new' else "Base Tax"

        deductions = self._allowed_deductions()
        taxable_income = max(0, self.income - sum(deductions.values()) - standard_deduction)
        slab_tax = _slab_tax(taxable_income, slabs)

        # Section 87A: no tax up to the limit. In the new regime, marginal relief also stops the
        # tax from exceeding the income earned above the limit.
        rebate = 0
        if taxable_income <= rebate_limit:
            rebate = slab_tax
        elif limits.rebate_marginal_relief:
            rebate = max(0, slab_tax - (taxable_income - rebate_limit))
        tax = slab_tax - rebate

        surcharge = _surcharge(taxable_income, tax, slabs, surcharge_bands)
        cess = (tax + surcharge) * CESS_RATE

        return {
            "Gross Income": self.income,
            "Deductions": deductions,
            "Taxable Income": taxable_income,
            slab_tax_label: round(slab_tax),
            "Tax Rebate under 87A": round(rebate),
            "Tax After Rebate": round(tax),
            "Surcharge": round(surcharge),
            "Cess (4%)": round(cess),
            "Total Tax Payable": round(tax + surcharge + cess)
        }
