"""Command line: aikar tax, aikar gains, aikar takehome, aikar file."""
from __future__ import annotations

import argparse
import json
import sys
import warnings

import aikar
from aikar._validation import round_rupee, to_date, to_money
from aikar.engine import DEFAULT_YEAR, compare_regimes, compute_tax, format_inr
from aikar.exceptions import AikarException
from aikar.filing import TaxesPaid, settle, suggest_form
from aikar.gains import match_fifo, sale_gain
from aikar.imports import read_trades
from aikar.models import Deductions, HouseProperty, OtherIncome, Salary, Taxpayer
from aikar.planning import savings_tips
from aikar.rules import YEARS
from aikar.salary import salary_options


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aikar", description="Indian income tax calculations.")
    parser.add_argument("--version", action="version", version=f"aikar {aikar.__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text, run):
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.add_argument("--year", default=DEFAULT_YEAR, choices=list(YEARS),
                         help=f"financial year (default {DEFAULT_YEAR})")
        sub.add_argument("--json", action="store_true", help="print JSON")
        sub.set_defaults(run=run)
        return sub

    tax = command("tax", "Tax on a salary in both regimes.", _tax)
    tax.add_argument("--salary", required=True, help="gross yearly salary")
    tax.add_argument("--age", type=int, default=30)
    tax.add_argument("--basic", help="basic salary + DA, needed for HRA and employer NPS")
    for option, text in (("hra", "HRA received"), ("rent", "rent paid"),
                         ("employer-nps", "employer's NPS contribution, part of --salary"),
                         ("professional-tax", "professional tax"), ("80c", "80C investments"),
                         ("80d", "health insurance for your family"),
                         ("nps", "your own NPS under 80CCD(1B)"),
                         ("home-loan-interest", "interest on a self-occupied house"),
                         ("interest", "interest on deposits"),
                         ("savings-interest", "interest on savings accounts"),
                         ("dividends", "dividends")):
        tax.add_argument(f"--{option}", default="0", metavar="AMOUNT", help=text)
    tax.add_argument("--city", default="", help="city of the rented house")

    gains = command("gains", "Capital gains from a broker's trade CSV.", _gains)
    gains.add_argument("csv", nargs="+",
                       help="one or more CSVs with every purchase, including earlier years")
    gains.add_argument("--asset", default="equity", help="asset type (default equity)")
    gains.add_argument("--set", action="append", default=[], metavar="SYMBOL=ASSET", dest="assets",
                       help="asset type of one symbol, e.g. --set LIQUIDBEES='debt fund'")

    home = command("takehome", "In-hand pay for ways to split a CTC.", _take_home)
    home.add_argument("ctc")
    home.add_argument("--age", type=int, default=30)
    home.add_argument("--rent", default="0", help="rent paid in the year")
    home.add_argument("--city", default="")
    home.add_argument("--professional-tax", default="0")

    file = command("file", "Tax, form and balance from a JSON file (see the README).", _file)
    file.add_argument("path")
    file.add_argument("--filed-on", help="filing date, for interest and late fee")
    return parser


def _print(args, data, text):
    print(json.dumps(data, indent=2, default=str) if args.json else text)


def _comparison_text(comparison) -> str:
    best = comparison.new if comparison.best == "new" else comparison.old
    verdict = "Both regimes cost the same." if not comparison.saving else (
        f"The {comparison.best} regime is cheaper by {format_inr(comparison.saving)}.")
    return (f"New regime: {format_inr(comparison.new.total_tax)}\n"
            f"Old regime: {format_inr(comparison.old.total_tax)}\n{verdict}\n\n{best.explain()}")


def _tax(args):
    values = vars(args)
    person = Taxpayer(
        age=args.age,
        salaries=Salary(gross=args.salary, basic=args.basic, hra=args.hra, rent_paid=args.rent,
                        city=args.city, employer_nps=args.employer_nps,
                        professional_tax=args.professional_tax),
        houses=[HouseProperty(loan_interest=args.home_loan_interest)]
        if to_money("Home loan interest", args.home_loan_interest) else [],
        other=OtherIncome(savings_interest=args.savings_interest, deposit_interest=args.interest,
                          dividends=args.dividends),
        deductions=Deductions(section_80c=values["80c"], health_insurance=values["80d"],
                              nps_80ccd1b=args.nps))
    comparison = compare_regimes(person, args.year)
    tips = savings_tips(person, args.year)
    text = _comparison_text(comparison)
    if tips:
        text += "\n\nWays to save more\n" + "\n".join(
            f"  - {tip.action}: {format_inr(tip.amount)} more saves {format_inr(tip.saving)} "
            f"({tip.regime} regime)" for tip in tips)
    _print(args, {**comparison.to_dict(), "tips": [vars(tip) for tip in tips]}, text)


def _gains(args):
    assets = {}
    for item in args.assets:
        symbol, equals, asset = item.partition("=")
        if not equals:
            raise AikarException(f"--set needs SYMBOL=ASSET, not '{item}'.")
        assets[symbol] = asset
    matched = match_fifo([trade for path in args.csv
                          for trade in read_trades(path, asset=args.asset, assets=assets)])
    gains = [sale_gain(sale) for sale in matched.sales_in(args.year)]
    intraday = matched.intraday_profit.get(args.year, 0)
    totals = {"short_term": 0, "long_term": 0}
    lines = [f"{'Name':<20} {'Asset':<16} {'Bought':<10} {'Sold':<10} {'Term':<5} {'Gain':>14}"]
    for gain in gains:
        totals["long_term" if gain.rule.long_term else "short_term"] += gain.gain
        sale = gain.sale
        lines.append(f"{sale.name[:20]:<20} {sale.asset[:16]:<16} {sale.bought_on} {sale.sold_on} "
                     f"{'long' if gain.rule.long_term else 'short':<5} {format_inr(gain.gain):>14}")
    lines += ["", f"Short-term: {format_inr(totals['short_term'])}",
              f"Long-term:  {format_inr(totals['long_term'])}",
              f"Intraday (business income): {format_inr(intraday)}"]
    _print(args, {"year": args.year, "gains": [gain.to_dict() for gain in gains],
                  "short_term": round_rupee(totals["short_term"]),
                  "long_term": round_rupee(totals["long_term"]),
                  "intraday": round_rupee(intraday)}, "\n".join(lines))


def _take_home(args):
    options = salary_options(args.ctc, args.age, args.year, rent_paid=args.rent, city=args.city,
                             professional_tax=args.professional_tax)
    lines = [f"{'Employer NPS':>14} {'PF each':>12} {'Regime':>7} {'Tax':>12} "
             f"{'In hand/month':>14} {'Retirement':>13}"]
    lines += [f"{format_inr(o.employer_nps):>14} {format_inr(o.employee_pf):>12} {o.regime:>7} "
              f"{format_inr(o.income_tax):>12} {format_inr(o.in_hand_monthly):>14} "
              f"{format_inr(o.retirement):>13}" for o in options]
    _print(args, [option.to_dict() for option in options], "\n".join(lines))


def _file(args):
    with open(args.path, encoding="utf-8") as source:
        data = json.load(source)
    if not isinstance(data, dict):
        raise AikarException("The file must hold a JSON object.")
    taxes = TaxesPaid.from_dict(data.pop("taxes_paid", {}))
    regime = data.pop("regime", None)
    person = Taxpayer.from_dict(data)
    comparison = compare_regimes(person, args.year)
    result = compute_tax(person, args.year, regime or comparison.best)
    form = suggest_form(person, result)
    late = args.filed_on and to_date("Filing date", args.filed_on) > form.due_date
    if late and not regime and not person.businesses:
        regime = "new"  # the old regime needs a return filed on time
        result = compute_tax(person, args.year, regime)
        form = suggest_form(person, result)
    settlement = settle(person, result, taxes, filed_on=args.filed_on)
    amount = (f"Refund: {format_inr(settlement.refund)}" if settlement.refund
              else f"Left to pay: {format_inr(settlement.balance)}")
    lines = [_comparison_text(comparison) if regime is None else result.explain(), "",
             f"Form: {form.form} ({'; '.join(form.reasons)})",
             f"Due date: {form.due_date:%d %B %Y}",
             f"If filed on {settlement.filed_on:%d %B %Y}:",
             f"Interest: {format_inr(settlement.interest)}   "
             f"Late fee: {format_inr(settlement.late_fee)}",
             amount, *(f"To do: {item}" for item in form.todo)]
    _print(args, {"result": result.to_dict(), "best_regime": comparison.best, "form": form.form,
                  "form_reasons": form.reasons, "todo": form.todo,
                  "settlement": settlement.to_dict()}, "\n".join(lines))


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # some Windows consoles cannot show the rupee sign
    with warnings.catch_warnings():
        warnings.showwarning = lambda message, *_: print(f"Warning: {message}", file=sys.stderr)
        try:
            args.run(args)
        except (AikarException, OSError, ValueError) as error:  # ValueError: not JSON or not UTF-8
            print(f"Error: {error}", file=sys.stderr)
            return 1
    return 0
