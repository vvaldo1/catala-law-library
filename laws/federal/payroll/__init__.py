"""Self-employment tax (26 U.S.C. §§ 1401, 1402, 164(f)) for one person and tax year.

self_employment_tax(person, tax_year) takes a person as laws/household.py
reads it and returns the outputs of the Catala scope generated from
payroll.catala_en. The person's self_employment income is net profit (Schedule
SE, line 3) figured without the optional methods; church employee income and
clergy rules are not modeled. Never imports PolicyEngine.
"""

from laws import COVERAGE, RULES_VERSION
from laws.catala_runtime_path import ensure_catala_runtime

ensure_catala_runtime()

from catala_runtime import Bool, Integer, Money  # noqa: E402

from .generated import payroll as C  # noqa: E402


def self_employment_tax(person, tax_year):
    if not bool(C.payroll_coverage(C.PayrollCoverageIn(tax_year_in=Integer(tax_year))).year_supported):
        raise ValueError(f"tax year {tax_year} is outside the years the payroll rules cover "
                         f"({', '.join(map(str, COVERAGE['payroll']))}) in rules version {RULES_VERSION}")
    return C.self_employment_tax(C.SelfEmploymentTaxIn(
        tax_year_in=Integer(tax_year),
        net_profit_in=Money(str(person["income"]["self_employment"])),
        wages_in=Money(str(person["social_security_wages"])),
        nonresident_alien_in=Bool(person["nonresident_alien"])))
