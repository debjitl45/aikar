"""Take-home pay, and ways to split a CTC."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from typing import List, Optional

from aikar._validation import round_rupee, to_money
from aikar.engine import DEFAULT_YEAR, compare_regimes, compute_tax
from aikar.exceptions import AikarException
from aikar.models import ZERO, Deductions, Salary, Taxpayer, _choice
from aikar.rules import get_rules

PF_RATE = Decimal("0.12")
TAX_FREE_EMPLOYER_SHARE = 750000  # employer's PF and NPS together; anything above is taxed
GRATUITY_RATE = Decimal(15) / 26 / 12  # 15 days' pay for each year of service


@dataclass
class TakeHome:
    """
    Yearly figures for one way of splitting a CTC. in_hand_monthly is an average month.

    gratuity is set aside by the employer and paid only if you stay long enough.
    retirement: your and the employer's provident fund, and the employer's NPS.
    """
    ctc: int
    basic: int
    hra: int
    gross_salary: int
    employer_pf: int
    employer_nps: int
    gratuity: int
    employee_pf: int
    professional_tax: int
    regime: str
    income_tax: int
    in_hand: int

    @property
    def in_hand_monthly(self) -> int:
        return round_rupee(Decimal(self.in_hand) / 12)

    @property
    def retirement(self) -> int:
        return self.employer_pf + self.employee_pf + self.employer_nps

    def to_dict(self) -> dict:
        return {**asdict(self), "in_hand_monthly": self.in_hand_monthly,
                "retirement": self.retirement}


def take_home(ctc, age: int = 30, year: str = DEFAULT_YEAR, regime: str = "best", *,
              basic_share=0.5, hra_share=0.5, pf: str = "full", nps_share=0,
              gratuity: bool = True, rent_paid=0, city: str = "", professional_tax=0,
              deductions: Optional[Deductions] = None, government: bool = False) -> TakeHome:
    """
    Cost to company (CTC) to in-hand pay.

    regime: 'new', 'old' or 'best'. basic_share is a share of the CTC; hra_share and nps_share
    (employer's NPS) are shares of basic. pf: 'full' (12% of basic each from you and the employer),
    'capped' (12% of the legal wage ceiling each) or 'none'. gratuity: whether the CTC includes 4.81% of basic for
    it. The rest of the CTC is taken as fully taxable allowances.
    """
    _choice("regime", regime, ("new", "old", "best"))
    _choice("pf", pf, ("full", "capped", "none"))
    ctc = to_money("CTC", ctc)
    basic = ctc * to_money("basic_share", basic_share)
    hra = basic * to_money("hra_share", hra_share)
    pf_wages = {"full": basic, "capped": min(basic, get_rules(year).pf_wage_ceiling),
                "none": ZERO}[pf]
    pf_amount = pf_wages * PF_RATE
    gratuity_amount = basic * GRATUITY_RATE if gratuity else ZERO
    nps = basic * to_money("nps_share", nps_share)
    gross = ctc - pf_amount - gratuity_amount
    if basic + hra + nps > gross:
        raise AikarException("Basic, HRA, NPS, PF and gratuity add up to more than the CTC.")

    deductions = deductions or Deductions()
    deductions = replace(deductions, section_80c=deductions.section_80c + pf_amount)
    taxed_share = max(ZERO, pf_amount + nps - TAX_FREE_EMPLOYER_SHARE)
    person = Taxpayer(age=age, deductions=deductions, salaries=[Salary(
        gross=gross + taxed_share, basic=basic, hra=hra, rent_paid=rent_paid, city=city, employer_nps=nps,
        professional_tax=professional_tax, government=government)])
    if regime == "best":
        regime = compare_regimes(person, year).best
    tax = compute_tax(person, year, regime).total_tax
    professional_tax = person.salaries[0].professional_tax
    return TakeHome(
        ctc=round_rupee(ctc), basic=round_rupee(basic), hra=round_rupee(hra),
        gross_salary=round_rupee(gross), employer_pf=round_rupee(pf_amount),
        employer_nps=round_rupee(nps), gratuity=round_rupee(gratuity_amount),
        employee_pf=round_rupee(pf_amount), professional_tax=round_rupee(professional_tax),
        regime=regime, income_tax=tax,
        in_hand=round_rupee(gross - nps - pf_amount - professional_tax - tax))


def salary_options(ctc, age: int = 30, year: str = DEFAULT_YEAR, basic_shares=(0.5,),
                   nps_shares=(0, 0.1, 0.14), pf_choices=("full", "capped"),
                   **details) -> List[TakeHome]:
    """
    Compare ways to split a CTC, lowest tax first. details go to take_home(), e.g. rent_paid.

    Lower tax often means more money locked in PF or NPS, so look at in_hand and retirement too.
    """
    options = [
        take_home(ctc, age, year, basic_share=basic, nps_share=nps, pf=pf, **details)
        for basic in basic_shares for nps in nps_shares for pf in pf_choices]
    return sorted(options, key=lambda option: (option.income_tax, -option.in_hand))
