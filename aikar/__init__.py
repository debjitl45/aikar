from aikar.assets import ASSET_TYPES
from aikar.capital_gains import CapitalGainsCalculator
from aikar.engine import (RegimeComparison, TaxResult, compare_regimes, compute_tax, format_inr)
from aikar.exceptions import AikarException
from aikar.filing import (Payment, ReturnForm, Settlement, TaxesPaid, advance_tax_schedule, settle,
                          suggest_form)
from aikar.gains import Matched, SaleGain, Trade, match_fifo, sale_gain
from aikar.hra import hra_exemption
from aikar.imports import read_26as, read_trades, trades_from_cas
from aikar.income_tax import IncomeTaxCalculator
from aikar.models import (Business, Deductions, Donation, ForeignIncome, HouseProperty, Loss,
                          OtherIncome, Reinvestment, Salary, Sale, Taxpayer)
from aikar.planning import Tip, break_even_deductions, savings_tips, what_if
from aikar.rules import new_section
from aikar.salary import TakeHome, salary_options, take_home

__version__ = "0.2.0"

__all__ = [
    "ASSET_TYPES", "AikarException", "Business", "CapitalGainsCalculator", "Deductions", "Donation",
    "ForeignIncome", "HouseProperty", "IncomeTaxCalculator", "Loss", "Matched", "OtherIncome",
    "Payment", "RegimeComparison", "Reinvestment", "ReturnForm", "Salary", "Sale", "SaleGain",
    "Settlement", "TakeHome", "TaxResult", "TaxesPaid", "Taxpayer", "Tip", "Trade",
    "advance_tax_schedule", "break_even_deductions", "compare_regimes", "compute_tax", "format_inr",
    "hra_exemption", "match_fifo", "new_section", "read_26as", "read_trades", "salary_options",
    "sale_gain", "savings_tips", "settle", "suggest_form", "take_home", "trades_from_cas",
    "what_if",
]
