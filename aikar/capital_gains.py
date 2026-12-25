import calendar
from datetime import date, datetime

from aikar._validation import require_amount
from aikar.exceptions import AikarException

CESS_RATE = 0.04

EQUITY = ('equity', 'equity mutual fund')
DEBT = ('debt', 'debt fund')
ASSET_TYPES = EQUITY + DEBT + ('gold', 'gold etf', 'real estate')

# Rules turn on the date of sale
FIRST_SUPPORTED_SALE = date(2018, 4, 1)  # equity long-term gains became taxable
RATES_CHANGED = date(2024, 7, 23)  # Finance (No. 2) Act, 2024
EQUITY_EXEMPTION_RAISED = date(2024, 4, 1)
GOLD_ETF_LEFT_50AA = date(2025, 4, 1)
# Section 50AA: units bought from this date are taxed at slab rates however long they are held
SECTION_50AA_STARTED = date(2023, 4, 1)

SLAB_NOTE = ("Taxed at your slab rate. Pass slab_rate to get the tax, "
             "or add this gain to your income.")
INDEXED_NOTE = "For this sale date, the gain must be worked out after indexation of the purchase cost."
INDEXATION_OPTION_NOTE = ("Resident individuals and HUFs can pay 20% on the gain after indexation "
                          "instead, if that is lower.")


def _add_months(start, months):
    years, month_index = divmod(start.month - 1 + months, 12)
    year, month = start.year + years, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


class CapitalGainsCalculator:
    """
    Tax on one capital gain, for sales from 1 April 2018. Dates are 'dd/mm/yyyy'.

    'debt' is treated like 'debt fund'. Surcharge is not included, since it depends on total income.

    slab_rate: your top income tax rate, e.g. 0.30. Some gains are taxed at it rather than at a
        fixed rate. For those, the tax is None if slab_rate is left out.
    """

    def __init__(self, asset_type, gain_amount, bought_on_date, sold_on_date, *, slab_rate=None):
        self.asset_type = asset_type.strip().lower()
        self.gain_amount = gain_amount
        self.bought_on = datetime.strptime(bought_on_date, "%d/%m/%Y").date()
        self.sold_on = datetime.strptime(sold_on_date, "%d/%m/%Y").date()
        self.holding_period_days = (self.sold_on - self.bought_on).days
        self.slab_rate = slab_rate
        self.validation()

    def validation(self):
        if self.asset_type not in ASSET_TYPES:
            raise AikarException(
                "Invalid asset type. Please choose from 'equity', 'debt', 'gold', 'gold etf', equity mutual fund, debt fund or 'real estate'.")
        if isinstance(self.gain_amount, (int, float)) and self.gain_amount < 0:
            raise AikarException("Capital Loss is not taxable.")
        require_amount("Gain amount", self.gain_amount)
        if self.holding_period_days < 0:
            raise AikarException("Holding period cannot be negative.")
        if self.sold_on < FIRST_SUPPORTED_SALE:
            raise AikarException("Sales before 1 April 2018 are not supported.")
        if self.slab_rate is not None:
            require_amount("Slab rate", self.slab_rate)
            if self.slab_rate > 1:
                raise AikarException("Slab rate must be a fraction, e.g. 0.30 for 30%.")

    def _is_long_term(self):
        if self.asset_type in EQUITY:
            months = 12
        elif self.asset_type == 'real estate':
            months = 24
        elif self.sold_on < RATES_CHANGED:
            months = 36
        elif self.asset_type == 'gold etf':
            months = 12
        else:
            months = 24
        return self.sold_on > _add_months(self.bought_on, months)

    def _is_under_section_50aa(self):
        if self.bought_on < SECTION_50AA_STARTED:
            return False
        return self.asset_type in DEBT or (
                self.asset_type == 'gold etf' and self.sold_on < GOLD_ETF_LEFT_50AA)

    def calculate(self):
        self.validation()
        old_rates = self.sold_on < RATES_CHANGED
        exempt = None
        note = None

        if self.asset_type in EQUITY:
            if self._is_long_term():
                rate = 0.10 if old_rates else 0.125
                exempt = 100000 if self.sold_on < EQUITY_EXEMPTION_RAISED else 125000
            else:
                rate = 0.15 if old_rates else 0.20
        elif self._is_long_term() and not self._is_under_section_50aa():
            rate = 0.20 if old_rates else 0.125
            if old_rates:
                note = INDEXED_NOTE
            elif self.asset_type == 'real estate' and self.bought_on < RATES_CHANGED:
                note = INDEXATION_OPTION_NOTE
        else:
            rate = self.slab_rate
            if rate is None:
                note = SLAB_NOTE

        taxable = max(0, self.gain_amount - (exempt or 0))
        tax = None if rate is None else taxable * rate
        cess = None if tax is None else tax * CESS_RATE
        return {
            "Asset Type": self.asset_type,
            "Gain Amount": self.gain_amount,
            "Exempt Amount": exempt,
            "Indexation Benefit": None,
            "Taxable Amount": taxable,
            "Tax Rate": rate,
            "Tax Payable": tax,
            "Cess (4%)": cess,
            "Total Tax Payable": None if tax is None else tax + cess,
            "Note": note
        }
