# Define the tax deduction categories and their respective limits
import warnings
from typing import Dict

# Grouping of deductions under umbrella sections with limits
DEDUCTION_CATEGORIES = {
    "80C": {
        "aliases": ["ppf", "lic", "elss", "5-year fd", "nsc", "tuition fees", "home loan principal", "nps", "80c",
                    "sukanya samridhi yojna", "scss", "80ccc", "80ccd(1)", "sukanya yojna", "tax saving fd", "80ccd1",
                    "80ccd"],
        "limit": 150000
    },
    "80CCD(1B)": {
        "aliases": ["nps additional", "80ccd(1b)", "80ccd1b", "nps additional"],
        "limit": 50000
    },
    "80CCD(2)": {
        "aliases": ["employer nps", "corporate nps", "80ccd(2)", "80CCD2", "80ccd2"],
        "limit": None  # Share of Basic+DA, passed in as employer_nps_limit
    },
    "80D": {
        "aliases": ["health insurance", "medical insurance", "80d self", "80d"],
        "limit": 25000  # 50,000 for senior citizens
    },
    "80D parents": {
        "aliases": ["80d parents"],
        "limit": 25000  # 50,000 if the parents are senior citizens
    },
    "HRA": {
        "aliases": ["hra", "hra exemption"],
        "limit": None  # The exempt amount, already worked out by the caller
    },
    "24(b)": {
        "aliases": ["home loan", "home loan interest", "24(b)", "24b"],
        "limit": 200000  # Self-occupied house
    },
    "80EEA": {
        "aliases": ["home loan interest affordable", "80eea"],
        "limit": 150000
    },
    "80EE": {
        "aliases": ["home loan interest first time", "80ee"],
        "limit": 50000
    },
    "80E": {
        "aliases": ["education loan", "80e"],
        "limit": None  # No limit
    },
    "80G": {
        "aliases": ["donation", "80g"],
        "limit": None  # Depends on type of donation
    },
    "80GG": {
        "aliases": ["house rent", "rent without hra", "80gg"],
        "limit": None  # Subject to conditions
    },
    "80TTA": {
        "aliases": ["savings interest", "80tta"],
        "limit": 10000
    },
    "80TTB": {
        "aliases": ["senior citizen savings interest", "80ttb"],
        "limit": 50000
    }
}


def classify_and_sanitize_deductions(user_inputs: Dict[str, int], age: int = 0,
                                     parents_are_seniors: bool = False,
                                     employer_nps_limit: float = None) -> Dict[str, int]:
    """
    Given user inputs (free-text categories and claimed amounts), group and sanitize them into standard sections.
    Unrecognised categories are left out, with a warning.
    """
    section_totals = {key: 0 for key in DEDUCTION_CATEGORIES.keys()}

    for raw_key, amount in user_inputs.items():
        normalized_key = raw_key.strip().lower()
        for section, details in DEDUCTION_CATEGORIES.items():
            if normalized_key in details["aliases"]:
                section_totals[section] += amount
                break
        else:
            warnings.warn(f"Ignored '{raw_key}': it is not a deduction aikar recognises.", stacklevel=4)

    limits = {section: details["limit"] for section, details in DEDUCTION_CATEGORIES.items()}
    limits["80CCD(2)"] = employer_nps_limit
    if parents_are_seniors:
        limits["80D parents"] = 50000
    if age >= 60:
        limits["80D"] = 50000
        # Senior citizens claim savings interest under 80TTB instead of 80TTA
        section_totals["80TTB"] += section_totals["80TTA"]
        section_totals["80TTA"] = 0
    elif section_totals["80TTB"]:
        warnings.warn("Ignored 80TTB: it is only for people aged 60 or over. Use 80TTA.", stacklevel=4)
        section_totals["80TTB"] = 0

    for section, amount in section_totals.items():
        limit = limits[section]
        if limit is not None and amount > limit:
            section_totals[section] = limit

    return section_totals
