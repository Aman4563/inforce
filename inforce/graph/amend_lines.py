"""The lines of an amendment that change nothing: the head of the letter, why RBI amends, whose
powers it uses, the short title, when it commences, the sentence that opens the clauses.

A deletion is certain only if every other line of the page is known, since any line may limit it
("Clause (1) shall take effect on April 1, 2028", "All Housing Finance Companies (excluding Base
Layer)"). The ways to say so cannot be listed, so the harmless lines are: ``plain`` says yes only
to a line that is, from its first word to its last, one of the ``TEMPLATES`` below. Each is a line
of the held page it stands with. Any other line, harmless or not, leaves the page's deletions and
replacements "changed in part", with a warning, until it has been read and added here. A language
model read those below, and nobody has confirmed yet that they are harmless.

In a template ``[x]`` may be left out and ``(x|y)`` is one of the two. Case and punctuation do not
count, nor does the line's own number. The slots hold only: <title>, the name of Directions;
<date>; <ref>, the number of a letter or notification; <powers>, sections of Acts; <when>, at once or
from a date. A slot takes known values only: <title> is one of ``DIRECTIONS``.

A page number is followed by "(12942)" if the line is harmless only on a page that amends the
Directions of that page and no others: every line that names a group of companies, since the same
words may limit an amendment of other Directions."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12965
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10286&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12620&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13187&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13236&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13312&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13313&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13314&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13317&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13407&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13493&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13494&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13501&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13507&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13537&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13539&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13542&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13567&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13672&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13673&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=3099&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=421&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=8663&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=9834&Mode=0

from __future__ import annotations

import re
from datetime import date

from inforce.ingest.rbi_pages import DATE, parse_date

TEMPLATES = """
# the head of a letter, and who signs it
13493  <ref>
13493  <date>
13493  <title>
706    <ref> dated <date>
13311 (12959, 12953)  All Non-Banking Financial Companies (NBFCs)
13313 (12939)  All Housing Finance Companies (HFCs)
13314 (12937)  All Core Investment Companies (CICs)
13315 (12935)  All Mortgage Guarantee Companies (MGCs)
13317 (12938)  All Standalone Primary Dealers (SPDs)
13311  Dear Sir / Madam
706    [Reserve Bank of India] Department of Non-Banking (Supervision|Regulation) Central Office
       Centre (I|1) World Trade Centre Cuffe Parade Colaba Mumbai 400 005
882    Sd/- C. S. Murthy Chief General Manager - in - charge
# what was issued before
13293  Please refer to <title> [dated <date>] [hereinafter referred to as the Directions]
13507  Please refer to circular Ref no. 0264/NCGTC/ECLGS5.0 dated <date>, issued by National Credit
       Guarantee Trustee Company (NCGTC) in respect of Emergency Credit Line Guarantee Scheme
       (ECLGS) 5.0, introduced by the Government of India
13537  Please refer to Annex I of the FMRD Master Direction - Risk Management and Inter-Bank
       Dealings (Master Direction No. 1/2016-17 dated <date>) and paragraphs 92 and 93 (section
       E.1.4) of the <title> dated <date>, which inter alia specify the methodology for computation
       of Net Open Position and calculation of capital charge for foreign exchange risk
13493 (12942)  Certain instructions on customer appropriateness and suitability and other related
       matters have been issued to NBFCs under the <title>
13672 (12942)  Certain instructions on matters related to engagement of recovery agents by
       Non-Banking Financial Companies (NBFCs) have been issued to NBFCs under Chapter III on
       'Responsible Lending Conduct' of the <title>
13673 (12939)  Certain instructions on matters related to engagement of recovery agents by Housing
       Finance Companies (HFCs) have been issued to HFCs under Chapter-X on 'Fair Practices Code' of
       the <title>
13494 (12939)  Reserve Bank had earlier issued instructions on 'Advertising, Marketing and Sales' to
       Housing Finance Companies (HFCs) under Chapter-X on 'Fair Practices Code' in <title>
13187  The Reserve Bank had issued <title> for efficient functioning of credit information
       reporting system in the country
13236  Reserve Bank had issued <title> dated <date> (hereinafter referred to as the Directions) in
       compliance of the provisions of the PML Act, 2002 and the Rules made thereunder
13311  The Reserve Bank had issued the [Master Direction -] <title> ((hereinafter|hereafter)
       referred as the (Master Direction|Master Directions)) on <date>, as amended from time to
       time
13539  The Reserve Bank has issued the <title> dated <date> (hereinafter referred to as Directions)
       in exercise of the powers conferred to it under the provisions of the <powers> [and all
       other provisions / laws]
# why it amends
13187  There is a need to further amend the same based on a review of the extant instructions
13236  There is a need to amend the Directions to clarify the responsibility of entities uploading
       customer records to and downloading the same from CKYCR, based on the office memorandum (OM)
       titled CKYCR and the ultimate responsibility of REs - reg. issued by the Department of
       Revenue, Govt of India, dated <date>
13315  There is a need to further amend the same to provide clarification on the components
       reckoned in the computation of (Owned Fund|Tier 1 capital) [as well as to review the
       definition of Tier 1 capital being reckoned for complying with extant (credit / investment
       concentration|exposure) norms]
13312 (12953)  There is a need to further amend the same to review the definition of Tier 1 capital being
       reckoned for complying with extant credit / investment concentration norms for NBFCs
13537 (12938)  Upon a review and to ensure greater alignment with international standards and consistent
       implementation across Standalone Primary Dealers (SPDs), there is a felt need to amend these instructions
13539 (12965)  There is a need to amend the Directions based on a review of instructions pertaining to
       methodology for identification of NBFCs in the Upper layer and placement of Government owned
       NBFCs in various layers as envisaged under the Scale Based Regulatory Framework for NBFCs
13542 (12945, 12960)  There is a need to amend the Directions based on a review of regulations applicable to NBFCs
       in the Upper Layer under the Scale Based Regulatory Framework for NBFCs
# These four say whom RBI's new instructions are for, not which paragraphs go for whom: the clauses
# under them have no condition ("shall be deleted and substituted").
13493 (12942)  The extant instructions have since been reviewed and it has been decided to issue
       comprehensive instructions on advertising, marketing and sale of financial products /
       services to all NBFCs, excluding Core Investment Companies, NBFC-Account Aggregators,
       Non-Operative Financial Holding Companies, and NBFCs not having any customer interface,
       (hereinafter referred to collectively as NBFCs and individually as an NBFC) under the
       <title>
13494 (12939)  The extant instructions have since been reviewed and it has been decided to issue
       comprehensive instructions on advertising, marketing and sale of financial products /
       services to all Non-Banking Financial Companies (NBFCs), including HFCs but excluding Core
       Investment Companies, NBFC-Account Aggregators, Non-Operative Financial Holding Companies,
       and NBFCs not having any customer interface, under the <title>
13672 (12942)  The extant instructions have since been reviewed and it has been decided to issue
       comprehensive instructions on conduct related matters in recovery of loan dues and
       engagement of recovery agencies to all NBFCs, excluding Mortgage Guarantee Companies, Core
       Investment Companies, NBFC-Account Aggregators, Standalone Primary Dealers, Non-Operating
       Financial Holding Companies, and NBFCs not having any customer interface
13673 (12939)  The extant instructions have since been reviewed and it has been decided to issue
       comprehensive instructions on conduct related matters in recovery of loan dues and
       engagement of recovery agencies to all NBFCs, excluding Mortgage Guarantee Companies, Core
       Investment Companies, NBFC-Account Aggregators, Standalone Primary Dealers, Non-Operating
       Financial Holding Companies, and NBFCs not having any customer interface, under the <title>
# whose powers it uses
13236  [Accordingly|On a review, and|(Consequential|Consequent) to the aforesaid Amendment
       Directions|Consequent to the issuance of <title> and] in exercise of the powers conferred
       (by|under|with the Reserve Bank under) [the] <powers> [and [of] all [the|other]
       (powers|laws|provisions / laws|enabling laws) [enabling (it|the Reserve Bank [of India]
       [RBI|hereinafter called the Reserve Bank])] [to issue instructions] in this (behalf|regard)]
       (the Reserve Bank|RBI|the RBI) (being satisfied that it is necessary and expedient in [the]
       public interest (so to do|to do so)|having considered (it necessary|that it is necessary and
       expedient) in the public interest and being satisfied that for the purpose of enabling
       (it|the Reserve Bank) to regulate the (financial|credit) system to the advantage of the
       country so to do) hereby (issues the Amendment Directions hereinafter specified|issues
       the following Amendment Directions|amends the directions issued vide <title>
       (Master Direction))
13313 (12939)  Accordingly, in exercise of the powers conferred under <powers> and of all powers
       enabling it in this behalf, the Reserve Bank having considered it necessary in the public
       interest and being satisfied that for the purpose of enabling the Reserve Bank to regulate the
       financial system to the advantage of the country so to do hereby issues to every HFC the
       following Amendment Directions
# the short title, and when it commences
13493  Short Title and Commencement
13493  These [Amendment] (Directions|instructions) shall be called [the] <title>
13493  (The|These) [Amendment] (Directions|provisions|instructions) [shall] come into
       (effect|force) <when>
13255  The above (amendment|amendments) (shall|would) come into force <when>
12620  The amended provisions contained in this circular shall come into effect from <date>
# the sentence that opens the clauses
13493  (The|These) [Amendment] Directions [shall] (modify|modifies|amend) the
       (<title>|Directions|Master Direction) [mentioned] [hereinafter referred to as (the
       Directions|the said Directions|Master Direction)] (as under|as specified below|in the manner
       as specified hereinafter)
13537  The (<title>|Directions) are amended as provided below
706    The Reserve Bank of India [the Bank] (having considered it necessary|having satisfied
       that|being satisfied that) in [the] public interest and (being satisfied that for the
       purpose of enabling|to enable) the Bank to regulate the (credit|financial) system (to the
       advantage of the country|of the country to its advantage) it is necessary to amend the <title> [contained in] [<ref> dated
       <date>] [[hereinafter referred to as] the [said] Directions] [contained in <ref> dated
       <date>] [hereby] in exercise of the powers conferred (by|under|upon it under) <powers> [and
       [of] all the powers enabling it in this behalf] [hereby] directs that the [said|following]
       Directions [contained in <ref> dated [the] <date>] [shall] [<when>] [be|stand] amended
       [<when>] [as follows] [namely]
10286 (7462)  The Reserve Bank of India (the Bank), having considered it necessary in the public
       interest, and being satisfied that, for the purpose of enabling the Bank to regulate the
       financial system to the advantage of the country and to prevent the affairs of any Non-Banking
       Financial Company - Factor (NBFC-Factor) from being conducted in a manner detrimental to the
       interest of investors or in any manner prejudicial to the interest of such NBFC - Factors, it
       is necessary to amend the <title> (<ref> dated <date>) (hereinafter referred to as the said
       Directions) in exercise of the powers conferred under <powers>, hereby directs that the said
       Directions shall be amended with immediate effect as follows
# what other Directions were changed, or take up
13493  Consequent to amendments in terms of paragraph 4 above, another Amendment Direction, viz.,
       <title> is being issued separately
13294  Consequential amendments have also been made vide <title> dated <date>
13501  The extant regulations governing agency business have been reviewed and, accordingly, the
       Master Direction shall be amended
13501  The revised regulatory framework is provided below
13501  Further, the regulatory instructions on customer service and conduct aspects shall be
       consolidated in the <title>
"""

# Each word of a line, and each slot, is followed by one space.
_ACTS = ("reserve bank of india act", "national housing bank act", "nhb act", "factoring regulation act",
         "credit information companies regulation act", "banking regulation act",
         "payment and settlement systems act", "foreign exchange management act fema",
         "prevention of money laundering maintenance of records rules")
_SLOTS = {
    "<when>": "((with|from) immediate effect|immediately|forthwith|[with effect] (from|on) <date>"
              "|with effect from date of issuance)",
}
_POWERS = (r"(?:(?:" + "|".join(_ACTS) + r"|(?:sub )?sections?|chapter iii b|rule|read with|of|and|the|act"
           r"|\d{1,4}[a-z]{0,2}|ja|l|ma|ib) )+")
# What <title> holds: the names of Directions on RBI's list or on a held page, each after its years;
# first "Reserve Bank of India (<name>) Directions", then "<name> (Reserve Bank) Directions". A name
# may say anything ("Housing Finance Companies Excluding Base Layer"), so no other is taken.
DIRECTIONS = """
2025  Housing Finance Companies
2025  Core Investment Companies
2025  Mortgage Guarantee Companies
2025  Standalone Primary Dealers
2025  Non-Operative Financial Holding Companies
2025  Commercial Banks - Credit Cards and Debit Cards: Issuance and Conduct
2025  Non-Banking Financial Companies - Acceptance of Public Deposits
2025  Non-Banking Financial Companies - Account Aggregator
2025  Non-Banking Financial Companies - Acquisition of Shareholding or Control
2025  Non-Banking Financial Companies - Asset Liability Management
2025  Non-Banking Financial Companies - Branch Authorisation
2025  Non-Banking Financial Companies - Classification, Valuation and Operation of Investment Portfolio
2025  Non-Banking Financial Companies - Climate Finance and Management of Climate Change Risks
2025  Non-Banking Financial Companies - Concentration Risk Management
2025  Non-Banking Financial Companies - Credit Cards: Issuance and Conduct
2025  Non-Banking Financial Companies - Credit Facilities
2025  Non-Banking Financial Companies - Credit Information Reporting
2025  Non-Banking Financial Companies - Credit Risk Management
2025  Non-Banking Financial Companies - Financial Statements: Presentation and Disclosures
2025  Non-Banking Financial Companies - Governance
2025  Non-Banking Financial Companies - Income Recognition, Asset Classification and Provisioning
2025  Non-Banking Financial Companies - Know Your Customer
2025  Non-Banking Financial Companies - Managing Risks in Outsourcing
2025  Non-Banking Financial Companies - Microfinance Institution
2025  Non-Banking Financial Companies - Miscellaneous
2025  Non-Banking Financial Companies - Peer to Peer Lending Platform
2025  Non-Banking Financial Companies - Prudential Norms on Capital Adequacy
2025  Non-Banking Financial Companies - Prudential Norms on Declaration of Dividends
2025  Non-Banking Financial Companies - Registration, Exemptions and Framework for Scale Based Regulation
2025  Non-Banking Financial Companies - Resolution of Stressed Assets
2025  Non-Banking Financial Companies - Responsible Business Conduct
2025  Non-Banking Financial Companies - Securitisation Transactions
2025  Non-Banking Financial Companies - Transfer and Distribution of Credit Risk
2025  Non-Banking Financial Companies - Treatment of Wilful Defaulters and Large Defaulters
2025  Non-Banking Financial Companies - Undertaking of Financial Services
2025  Non-Banking Financial Companies - Voluntary Amalgamation
2026  Commercial Banks - Asset Classification, Provisioning and Income Recognition
2026  Non-Banking Financial Companies - Compliance Function
2026  Non-Banking Financial Companies - Cybersecurity, Technology: Risk, Resilience and Assurance Framework
2026  Non-Banking Financial Companies - Digital Payment Security Controls
2026  Non-Banking Financial Companies - Fraud Risk Management
2026  Non-Banking Financial Companies - Internal Audit Function
2026  Non-Banking Financial Companies - Statutory Audit
2026  Non-Banking Financial Companies - Supervisory Returns

1977  Miscellaneous Non-Banking Companies
1987, 2016  Residuary Non-Banking Companies
1998  Non-Banking Financial Companies Acceptance of Public Deposit
1998, 2016  Non-Banking Financial Companies Acceptance of Public Deposits
1998  Non-Banking Financial Companies Prudential Norms
2007  Non-Banking Financial (Deposit Accepting or Holding) Companies Prudential Norms
2007  Non-Banking Financial (Non-Deposit Accepting or Holding) Companies Prudential Norms
2011  Non-Banking Financial Company - Micro Finance Institutions
2011, 2016  Core Investment Companies
2012  Non-Banking Financial Company - Factor
2012  Non-Banking Financial Company - Factors
2015  Non-Systemically Important Non-Banking Financial (Non-Deposit Accepting or Holding) Companies Prudential Norms
2015  Systemically Important Non-Banking Financial (Non-Deposit Accepting or Holding) Companies Prudential Norms
"""


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_YEARS = [{_key(name): years.split(", ") for years, name in (x.split("  ") for x in part.splitlines() if x)}
          for part in DIRECTIONS.split("\n\n")]
_NAME = r"[A-Z][A-Za-z]*(?:[\s,:&-]+(?:[A-Z][A-Za-z]*|of|and|on|or|to|(?<=Framework )for(?= Scale))){0,20}"
_TITLE = re.compile(
    rf"Reserve Bank of India\s*(?:of India\s*)?\((?P<new>{_NAME})\)[\s-]*(?P<amends>(?:(?:Second|Third|Fourth)\s+)?"
    r"\(?Amendment\)?\s+)?Directions(?P<after>, Amendment Directions)?(?:,?\s*(?P<year>\d{4}))?"
    r"|\b(?P<old>(?:Non-Banking|Non-\s?Systemically|Residuary|Miscellaneous|Systemically|Core)\b"
    rf"(?:[\s,:&-]+{_NAME})?(?:\s*\({_NAME}\)\s*{_NAME})?)\s*\(\s*Reserve Bank\s*\)\s*Directions,?"
    r"(?:\s*(?P<of>\d{4}))?")


def _title(m: re.Match[str]) -> str:
    """" <title> " for a title of ``DIRECTIONS`` or of an amendment of one, else the text itself."""
    years = _YEARS[0 if m["new"] else 1].get(_key(m["new"] or m["old"]))
    year = None if m["amends"] or m["after"] else m["year"] or m["of"]
    return m[0] if years is None or (year is not None and year not in years) else " <title> "


_REF = re.compile(
    r"(?:RBI/(?:DoR/)?\d{4}-\d{2,4}/\d+\s*)?\bDOR(?:\.[A-Z]{3,4})+\.(?:No\.)?\d+/[\d.-]+/\d{4}-\d{2,4}"
    r"|RBI/(?:DoR/)?\d{4}-\d{2,4}/\d+"
    r"|\bNotification\s*(?:No\b)?[.\s]*D[A-Z]{2,4}[.\s]*(?:\((?:PD|COC)\)|PD\b)?[.\s]*(?:No\b)?[.\s]*\d+"
    r"[\s/.]*(?:P?CGM|GM|DG|ED)\s*\([A-Z]{1,4}\)[\s/-]*(?:\d{4}-)?\d{2,4}", re.IGNORECASE)
_DAY = re.compile(DATE, re.IGNORECASE)
_NUMBERED = re.compile(r"\s*(?:\d{1,2}\.?\s*)?(?:\((?:\d{1,2}|[a-z]|[ivx]{1,4})\)|\d{1,2}[.)]|[ivx]{1,4}[.)])?\s*")
_BARE = ("3(1).", "3(2).", '"')  # lines without a word: 13255 twice, 419 and 3099
_AT_ONCE = re.compile(r"\b(?:immediate effect|immediately|forthwith|date of issuance)\b", re.IGNORECASE)


def titled(text: str) -> str:
    """``text`` with <title> for each title that is known."""
    return _TITLE.sub(_title, text)


def words(text: str) -> str:
    return "".join(w + " " for w in re.findall(r"<\w+>|[^\W_]+", text.lower()))


def compiled(template: str) -> str:
    for slot, held in _SLOTS.items():
        template = template.replace(slot, held)
    out = "".join(
        {"[": "(?:", "(": "(?:", "]": ")?", ")": ")", "|": "|"}.get(x) or f"{x} "
        for x in re.findall(r"<\w+>|[^\W_]+|[\[\]()|]", template.lower()))
    return out.replace("<powers> ", _POWERS).replace("<item> ", r"(?:\d{1,2}|[ivx]{1,4}) ")


def entries(table: str) -> list[tuple[int, int | None, str]]:
    """(page, the page it must amend, template): one for each page that a template is tied to."""
    return [(int(m[1]), int(tied) if tied else None, " ".join(m[3].split()))
            for m in re.finditer(r"^(\d+)(?: \(([\d, ]+)\))?((?:.*\n)(?:[ ].*\n)*)", table, re.MULTILINE)
            for tied in (m[2] or "").split(", ")]


KNOWN = entries(TEMPLATES)
_KNOWN = {amends: re.compile("|".join(compiled(x) for _, tied, x in KNOWN if tied == amends))
          for amends in {tied for _, tied, _ in KNOWN}}


def plain(line: str, effective: date | None = None, amends: int | None = None) -> bool:
    """True if the whole of ``line`` is one of the ``TEMPLATES``, and none of its dates is after
    ``effective``: part of the page may then start later. ``amends`` is the number of the one RBI
    page that this page amends, if that is certain."""
    if line.strip() in _BARE:
        return True
    try:
        if effective is not None and any(parse_date(m[0]) > effective for m in _DAY.finditer(line)):
            return False
    except ValueError:  # "31st June"
        return False
    text = _NUMBERED.sub("", line, count=1)
    text = titled(text)
    for slot, found in (("<ref>", _REF), ("<date>", _DAY)):
        text = found.sub(f" {slot} ", text)
    said = words(text)
    return any(_KNOWN[x].fullmatch(said) for x in {None, amends} if x in _KNOWN)


def at_once(line: str, amends: int | None = None) -> bool:
    """True if ``line`` plainly says that the page takes effect on the day it is issued."""
    return _AT_ONCE.search(line) is not None and plain(line, None, amends)
