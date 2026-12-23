"""The lines of an amendment that change nothing: the head of the letter, why RBI amends, whose
powers it uses, the short title, when it commences, the sentence that opens the clauses.

A deletion is certain only if every other line of the page is known, since any line may limit it
("Clause (1) shall take effect on April 1, 2028", "All Housing Finance Companies (excluding Base
Layer)"). The ways to say so cannot be listed, so the harmless lines are: ``plain`` says yes only
to a line that is, from its first word to its last, one of the ``TEMPLATES`` below. Each is a line
of the held page it stands with. Any other line, harmless or not, leaves the page's deletions and
replacements "changed in part", with a warning, until a person has read it and added it here.

In a template ``[x]`` may be left out and ``(x|y)`` is one of the two. Case and punctuation do not
count, nor does the line's own number. The slots hold only: <title>, the name of Directions;
<date>; <ref>, the number of a letter or notification; <group>, a regulated group named without a
limit; <powers>, sections of Acts; <when>, at once or from a date.

A page number is followed by "(12942)" if the line is harmless only on a page that amends the
Directions of that page and no others: the four that say which companies are left out."""

# Some lines here quote RBI. Source: Reserve Bank of India. Excerpts; not endorsed by RBI.
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=10286&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12620&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13187&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13236&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13312&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13314&Mode=0
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=13315&Mode=0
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
# https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=421&Mode=0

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
13311  All <group>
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
13493  Certain instructions on customer appropriateness and suitability and other related matters
       have been issued to <group> under the <title>
13672  Certain instructions on matters related to engagement of recovery agents by <group> have
       been issued to <group> under (Chapter III on 'Responsible Lending Conduct'|Chapter-X on
       'Fair Practices Code') of the <title>
13494  Reserve Bank had earlier issued instructions on 'Advertising, Marketing and Sales' to
       <group> under Chapter-X on 'Fair Practices Code' in <title>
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
13312  There is a need to further amend the same to review the definition of Tier 1 capital being
       reckoned for complying with extant credit / investment concentration norms for <group>
13537  Upon a review and to ensure greater alignment with international standards and consistent
       implementation across <group>, there is a felt need to amend these instructions
13539  There is a need to amend the Directions based on a review of instructions pertaining to
       methodology for identification of NBFCs in the Upper layer and placement of Government owned
       NBFCs in various layers as envisaged under the Scale Based Regulatory Framework for NBFCs
13542  There is a need to amend the Directions based on a review of regulations applicable to NBFCs
       in the Upper Layer under the Scale Based Regulatory Framework for NBFCs
# These four say whom RBI's new instructions are for, not which paragraphs go for whom: the clauses
# under them have no condition ("shall be deleted and substituted"). A person read each with the
# Directions its page amends, so it is known only there.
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
       country so to do) hereby (issues the Amendment Directions hereinafter specified|issues [to
       every HFC] the following Amendment Directions|amends the directions issued vide <title>
       (Master Direction))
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
       advantage of the country|of the country to its advantage) [and to prevent the affairs of any
       Non-Banking Financial Company - Factor (NBFC-Factor) from being conducted in a manner
       detrimental to the interest of investors or in any manner prejudicial to the interest of
       such NBFC - Factors] it is necessary to amend the <title> [contained in] [<ref> dated
       <date>] [[hereinafter referred to as] the [said] Directions] [contained in <ref> dated
       <date>] [hereby] in exercise of the powers conferred (by|under|upon it under) <powers> [and
       [of] all the powers enabling it in this behalf] [hereby] directs that the [said|following]
       Directions [contained in <ref> dated [the] <date>] [shall] [<when>] [be|stand] amended
       [<when>] [as follows] [namely]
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
    "<group>": "((Non-Banking Financial Companies|Housing Finance Companies|Core Investment Companies"
               "|Mortgage Guarantee Companies|Standalone Primary Dealers) [NBFCs|HFCs|CICs|MGCs|SPDs]"
               "|NBFCs|HFCs)",
    "<when>": "((with|from) immediate effect|immediately|forthwith|[with effect] (from|on) <date>"
              "|with effect from date of issuance)",
}
_POWERS = (r"(?:(?:" + "|".join(_ACTS) + r"|(?:sub )?sections?|chapter iii b|rule|read with|of|and|the|act"
           r"|\d{1,4}[a-z]{0,2}|ja|l|ma|ib) )+")
_NAME = r"[A-Z][A-Za-z]*(?:[\s,:&-]+(?:[A-Z][A-Za-z]*|of|and|on|or|(?<=Framework )for(?= Scale))){0,20}"
_TITLE = re.compile(
    rf"Reserve Bank of India\s*\((?:{_NAME})\)[\s-]*(?:(?:Second|Third|Fourth)\s+)?(?:\(?Amendment\)?\s+)?"
    r"Directions(?:, Amendment Directions)?(?:,?\s*\d{4})?"
    r"|\b(?:Non-Banking|Non-\s?Systemically|Residuary|Miscellaneous|Systemically|Core)\b"
    rf"(?:[\s,:&-]+{_NAME})?(?:\s*\({_NAME}\)\s*{_NAME})?\s*\(\s*Reserve Bank\s*\)\s*Directions,?(?:\s*\d{{4}})?")
_REF = re.compile(
    r"(?:RBI/(?:DoR/)?\d{4}-\d{2,4}/\d+\s*)?\bDOR(?:\.[A-Z]{3,4})+\.(?:No\.)?\d+/[\d.-]+/\d{4}-\d{2,4}"
    r"|RBI/(?:DoR/)?\d{4}-\d{2,4}/\d+"
    r"|\bNotification\s*(?:No\b)?[.\s]*D[A-Z]{2,4}[.\s]*(?:\((?:PD|COC)\)|PD\b)?[.\s]*(?:No\b)?[.\s]*\d+"
    r"[\s/.]*(?:P?CGM|GM|DG|ED)\s*\([A-Z]{1,4}\)[\s/-]*(?:\d{4}-)?\d{2,4}", re.IGNORECASE)
_DAY = re.compile(DATE, re.IGNORECASE)
_NUMBERED = re.compile(r"\s*(?:\d{1,2}\.?\s*)?(?:\((?:\d{1,2}|[a-z]|[ivx]{1,4})\)|\d{1,2}[.)]|[ivx]{1,4}[.)])?\s*")
_AT_ONCE = re.compile(r"\b(?:immediate effect|immediately|forthwith|date of issuance)\b", re.IGNORECASE)


def _words(text: str) -> str:
    return "".join(w + " " for w in re.findall(r"<\w+>|[^\W_]+", text.lower()))


def _compiled(template: str) -> str:
    for slot, held in _SLOTS.items():
        template = template.replace(slot, held)
    out = "".join(
        {"[": "(?:", "(": "(?:", "]": ")?", ")": ")", "|": "|"}.get(x) or f"{x} "
        for x in re.findall(r"<\w+>|[^\W_]+|[\[\]()|]", template.lower()))
    return out.replace("<powers> ", _POWERS)


# (page, the page it must amend, template)
KNOWN = [(int(m[1]), int(m[2]) if m[2] else None, " ".join(m[3].split()))
         for m in re.finditer(r"^(\d+)(?: \((\d+)\))?((?:.*\n)(?:[ ].*\n)*)", TEMPLATES, re.MULTILINE)]
_KNOWN = {amends: re.compile("|".join(_compiled(x) for _, tied, x in KNOWN if tied == amends))
          for amends in {tied for _, tied, _ in KNOWN}}


def plain(line: str, effective: date | None = None, amends: int | None = None) -> bool:
    """True if the whole of ``line`` is one of the ``TEMPLATES``, and none of its dates is after
    ``effective``: part of the page may then start later. ``amends`` is the number of the one RBI
    page that this page amends, if that is certain."""
    try:
        if effective is not None and any(parse_date(m[0]) > effective for m in _DAY.finditer(line)):
            return False
    except ValueError:  # "31st June"
        return False
    text = _NUMBERED.sub("", line, count=1)
    for slot, found in (("<title>", _TITLE), ("<ref>", _REF), ("<date>", _DAY)):
        text = found.sub(f" {slot} ", text)
    words = _words(text)
    return any(_KNOWN[x].fullmatch(words) for x in {None, amends} if x in _KNOWN)


def at_once(line: str) -> bool:
    """True if ``line`` plainly says that the page takes effect on the day it is issued."""
    return _AT_ONCE.search(line) is not None and plain(line)
