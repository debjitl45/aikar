from aikar._validation import require_amount, to_date
from aikar.assets import gain_rule, normalise_asset
from aikar.exceptions import AikarException

CESS_RATE = 0.04

SLAB_NOTE = ("Taxed at your slab rate. Pass slab_rate to get the tax, "
             "or add this gain to your income.")
INDEXED_NOTE = "For this sale date, the gain must be worked out after indexation of the purchase cost."
INDEXATION_OPTION_NOTE = ("Resident individuals and HUFs can pay 20% on the gain after indexation "
                          "instead, if that is lower.")


class CapitalGainsCalculator:
    """
    Tax on one capital gain, for sales from 1 April 2018. Dates are 'dd/mm/yyyy' or 'yyyy-mm-dd'.

    asset_type: one of aikar.ASSET_TYPES. 'debt' is treated like 'debt fund'.
    slab_rate: your top income tax rate, e.g. 0.30. Some gains are taxed at it rather than at a
        fixed rate. For those, the tax is None if slab_rate is left out.

    Surcharge is not included, since it depends on total income. For many sales, losses or
    indexation, use aikar.Sale with aikar.compute_tax().
    """

    def __init__(self, asset_type, gain_amount, bought_on_date, sold_on_date, *, slab_rate=None):
        self.asset_type = normalise_asset(asset_type)
        self.gain_amount = gain_amount
        self.bought_on = to_date("Purchase date", bought_on_date)
        self.sold_on = to_date("Sale date", sold_on_date)
        self.holding_period_days = (self.sold_on - self.bought_on).days
        self.slab_rate = slab_rate
        self.validation()

    def validation(self):
        if isinstance(self.gain_amount, (int, float)) and self.gain_amount < 0:
            raise AikarException("Capital Loss is not taxable.")
        require_amount("Gain amount", self.gain_amount)
        if self.holding_period_days < 0:
            raise AikarException("Holding period cannot be negative.")
        gain_rule(self.asset_type, self.bought_on, self.sold_on)
        if self.slab_rate is not None:
            require_amount("Slab rate", self.slab_rate)
            if self.slab_rate > 1:
                raise AikarException("Slab rate must be a fraction, e.g. 0.30 for 30%.")

    def calculate(self):
        self.validation()
        rule = gain_rule(self.asset_type, self.bought_on, self.sold_on)
        note = None
        if rule.rate is None:
            rate = self.slab_rate
            if rate is None:
                note = SLAB_NOTE
        else:
            rate = float(rule.rate)
            if rule.indexation == "required":
                note = INDEXED_NOTE
            elif rule.indexation == "optional":
                note = INDEXATION_OPTION_NOTE

        exempt = rule.exempt_limit or None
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
