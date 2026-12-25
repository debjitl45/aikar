from aikar._validation import require_amount
from aikar.deduction_validation_and_clubbing import classify_and_sanitize_deductions
from aikar.exceptions import AikarException

CESS_RATE = 0.04

NEW_REGIME_SLABS = [
    (400000, 0.00),
    (800000, 0.05),
    (1200000, 0.10),
    (1600000, 0.15),
    (2000000, 0.20),
    (2400000, 0.25),
    (float('inf'), 0.30)
]

# (taxable income above which the rate applies, surcharge rate)
NEW_REGIME_SURCHARGE = [(5000000, 0.10), (10000000, 0.15), (20000000, 0.25)]
OLD_REGIME_SURCHARGE = NEW_REGIME_SURCHARGE + [(50000000, 0.37)]


def _old_regime_slabs(age):
    if age >= 80:
        exempt_limit = 500000
    elif age >= 60:
        exempt_limit = 300000
    else:
        exempt_limit = 250000
    return [
        (exempt_limit, 0.0),
        (500000, 0.05),
        (1000000, 0.2),
        (float('inf'), 0.3)
    ]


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
    Income tax on the salary of a resident individual, at FY 2025-26 rates.

    deductions: amounts keyed by section or common name, e.g. {'80C': 150000, 'HRA': 90000}.
        'HRA' is the exempt part of HRA, not the HRA received.
    basic_salary: yearly basic salary + DA, which sets the limit on employer NPS (80CCD(2)).
        If it is left out, the limit is worked out on the whole income, which is too generous.
    government_employee: raises the old regime's employer NPS limit from 10% to 14%.
    parents_are_seniors: raises the limit on '80D parents' from 25,000 to 50,000.
    """

    def __init__(self, income, age, regime, deductions=None, *, basic_salary=None,
                 government_employee=False, parents_are_seniors=False):
        self.income = income
        self.age = age
        self.regime = regime.lower()
        self.deductions = {} if deductions is None else deductions
        self.basic_salary = basic_salary
        self.government_employee = government_employee
        self.parents_are_seniors = parents_are_seniors
        self.validation()

    def validation(self):
        if self.regime not in ['new', 'old']:
            raise AikarException("Invalid regime. Please choose 'new' or 'old'.")
        if self.age < 0 or self.age > 100:
            raise AikarException("Invalid age. Age should be between 0 and 100.")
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
        employer_nps_rate = 0.14 if self.regime == 'new' or self.government_employee else 0.10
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
        if self.regime == 'new':
            standard_deduction = 75000
            slabs = NEW_REGIME_SLABS
            surcharge_bands = NEW_REGIME_SURCHARGE
            rebate_limit = 1200000
            slab_tax_label = "Tax Before Rebate"
        else:
            standard_deduction = 50000
            slabs = _old_regime_slabs(self.age)
            surcharge_bands = OLD_REGIME_SURCHARGE
            rebate_limit = 500000
            slab_tax_label = "Base Tax"

        deductions = self._allowed_deductions()
        taxable_income = max(0, self.income - sum(deductions.values()) - standard_deduction)
        slab_tax = _slab_tax(taxable_income, slabs)

        # Section 87A: no tax up to the limit. In the new regime, marginal relief also stops the
        # tax from exceeding the income earned above the limit.
        rebate = 0
        if taxable_income <= rebate_limit:
            rebate = slab_tax
        elif self.regime == 'new':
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
