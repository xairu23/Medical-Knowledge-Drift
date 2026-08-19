import json
import importlib
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple

import requests

try:
    mwparserfromhell = importlib.import_module("mwparserfromhell")
except ImportError:
    mwparserfromhell = None


# =============================================================================
# MEDICAL KNOWLEDGE DRIFT
# CITATION AUDITOR / SOURCE RESOLVER
#
# VERSION 2.1
#
# Change from 2.0:
#   Many medical Wikipedia articles (e.g. "Parkinson's disease") do NOT put
#   their bibliography inside <ref>...</ref> tags. Instead they use the
#   "shortened footnote" pattern:
#
#       In-text:      ...symptom worsens over time.{{sfn|Smith|Jones|2020|p=12}}
#       Bibliography: {{Refbegin}}
#                     * {{cite journal |last1=Smith |last2=Jones |date=2020 ...}}
#                     {{Refend}}
#
#   The old extractor only looked inside <ref> tags and therefore missed
#   the entire "Works cited" / "Bibliography" section - on the Parkinson's
#   disease article this meant 195 {{cite ...}} templates were invisible
#   and only 7 references were ever audited.
#
#   2.1 adds a second extraction pipeline:
#     - extract_bibliography_entries(): finds {{cite ...}}/{{citation}}
#       templates living OUTSIDE <ref> tags (bibliography / "further
#       reading" / "works cited" lists).
#     - extract_shortened_footnotes(): finds {{sfn}}/{{harv}}/{{harvnb}}
#       in-text pointers and matches them to a bibliography entry by
#       (surname, year).
#     - Matched (surname, year) keys are deduplicated so that N in-text
#       pointers to the same book only trigger ONE external lookup, not N.
# =============================================================================


RESOLVER_VERSION = "2.1.0"

REQUEST_TIMEOUT = 30
POLITE_DELAY_SECONDS = 0.5

WIKI_API_URL = "https://en.wikipedia.org/w/api.php"

CROSSREF_WORK_URL = "https://api.crossref.org/works"

PUBMED_ESUMMARY = (
    "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
)

EUROPEPMC_SEARCH = (
    "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
)

HEADERS = {
    "User-Agent": (
        "MedicalKnowledgeDrift/2.1 "
        "(educational research project)"
    )
}


# =============================================================================
# STATUSES
# =============================================================================

STATUS_IDENTIFIED = "identified"
STATUS_POSSIBLE = "possible"
STATUS_CONFLICTING = "conflicting"
STATUS_UNRESOLVED = "unresolved"
STATUS_INVALID_IDENTIFIER = "invalid_identifier"
STATUS_OUT_OF_SCOPE = "out_of_scope"


# =============================================================================
# GENERAL UTILITIES
# =============================================================================

def current_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_value(value: Optional[str]) -> Optional[str]:

    if not value:
        return None

    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"\s+", " ", value).strip()

    return value or None


def normalize_text(value: Optional[str]) -> Optional[str]:

    if not value:
        return None

    value = unicodedata.normalize("NFKC", value)
    value = value.lower()
    value = re.sub(r"\s+", " ", value)
    value = value.strip(" .,:;")

    return value or None


def normalize_doi(doi: Optional[str]) -> Optional[str]:

    if not doi:
        return None

    doi = doi.strip()

    doi = re.sub(
        r"^https?://(dx\.)?doi\.org/",
        "",
        doi,
        flags=re.IGNORECASE,
    )

    doi = re.sub(
        r"^doi:\s*",
        "",
        doi,
        flags=re.IGNORECASE,
    )

    return doi.rstrip(" .,;)")


def normalize_pmid(pmid: Optional[str]) -> Optional[str]:

    if not pmid:
        return None

    match = re.search(r"\d+", pmid)

    return match.group(0) if match else None


def normalize_pmc(pmc: Optional[str]) -> Optional[str]:

    if not pmc:
        return None

    pmc = pmc.strip().upper()

    if not pmc.startswith("PMC"):
        pmc = "PMC" + pmc

    return pmc


def normalize_key_fragment(value: Optional[str]) -> Optional[str]:
    """Lowercase/ASCII-fold a surname for use in a bibliography match key."""

    if not value:
        return None

    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^a-zA-Z]", "", value)

    return value.lower() or None


# =============================================================================
# IDENTIFIER EXTRACTION FROM RAW REFERENCE TEXT
# =============================================================================

def extract_identifiers_from_text(text: str) -> Dict[str, Optional[str]]:

    doi = None
    pmid = None
    pmc = None
    url = None

    doi_match = re.search(
        r"(?:https?://doi\.org/|doi:\s*)?"
        r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)",
        text,
        re.IGNORECASE,
    )

    if doi_match:
        doi = normalize_doi(doi_match.group(1))

    pmid_match = re.search(
        r"(?:PMID\s*[:#]?\s*)(\d{5,9})",
        text,
        re.IGNORECASE,
    )

    if pmid_match:
        pmid = normalize_pmid(pmid_match.group(1))

    pmc_match = re.search(
        r"(?:PMCID\s*[:#]?\s*)(PMC\d+)",
        text,
        re.IGNORECASE,
    )

    if pmc_match:
        pmc = normalize_pmc(pmc_match.group(1))

    url_match = re.search(
        r"https?://[^\s<>\]}]+",
        text,
        re.IGNORECASE,
    )

    if url_match:
        url = url_match.group(0).rstrip(".,;)]}")

    return {
        "doi": doi,
        "pmid": pmid,
        "pmc": pmc,
        "url": url,
    }


# =============================================================================
# WIKIPEDIA REFERENCE EXTRACTION - <ref> TAGS
# =============================================================================

REF_TAG_PATTERN = re.compile(
    r"<ref\b([^>]*)>(.*?)</ref\s*>"
    r"|<ref\b([^>]*)/\s*>",
    re.IGNORECASE | re.DOTALL,
)


def extract_all_references(
    wikitext: str,
) -> List[Dict[str, Any]]:

    refs: List[Dict[str, Any]] = []

    catalog: Dict[str, str] = {}

    for match in REF_TAG_PATTERN.finditer(wikitext):

        attributes = match.group(1) or match.group(3) or ""
        content = match.group(2) or ""

        content = content.strip()

        name_match = re.search(
            r"""\bname\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""",
            attributes,
            re.IGNORECASE,
        )

        name = None

        if name_match:
            name = (
                name_match.group(1)
                or name_match.group(2)
                or name_match.group(3)
            )

        if name:
            name = name.strip()

        group_match = re.search(
            r"""\bgroup\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""",
            attributes,
            re.IGNORECASE,
        )

        group = None

        if group_match:
            group = (
                group_match.group(1)
                or group_match.group(2)
                or group_match.group(3)
            )

        # ---------------------------------------------------------------------
        # Reused reference
        # ---------------------------------------------------------------------

        if name and not content:

            resolved = catalog.get(name, "")

            refs.append(
                {
                    "index": len(refs) + 1,
                    "name": name,
                    "group": group,
                    "is_reused": True,
                    "content": resolved,
                    "status": (
                        "resolved"
                        if resolved
                        else "unresolved_dangling"
                    ),
                    "reference_type": "ref_tag_reused",
                }
            )

            continue

        # ---------------------------------------------------------------------
        # Empty reference
        # ---------------------------------------------------------------------

        if not content:

            refs.append(
                {
                    "index": len(refs) + 1,
                    "name": name,
                    "group": group,
                    "is_reused": False,
                    "content": "",
                    "status": "empty",
                }
            )

            continue

        if name:
            catalog[name] = content

        # ---------------------------------------------------------------------
        # Determine reference type.
        # ---------------------------------------------------------------------

        if re.search(
            r"\{\{\s*(?:cite|vcite|citation)\b",
            content,
            re.IGNORECASE,
        ):
            reference_type = "citation_template"

        elif re.search(
            r"https?://",
            content,
            re.IGNORECASE,
        ):
            reference_type = "bare_url"

        elif re.search(
            r"(?:doi|pmid|pmcid)\s*[:#]?",
            content,
            re.IGNORECASE,
        ):
            reference_type = "identifier_reference"

        else:
            reference_type = "plain_bibliographic"

        refs.append(
            {
                "index": len(refs) + 1,
                "name": name,
                "group": group,
                "is_reused": False,
                "content": content,
                "status": "resolved",
                "reference_type": reference_type,
            }
        )

    return refs


# =============================================================================
# WIKIPEDIA REFERENCE EXTRACTION - BIBLIOGRAPHY / "WORKS CITED" LISTS
#
# Many articles keep their full bibliography as bare {{cite ...}} templates
# in a "Works cited"/"Bibliography"/"Further reading" section (often wrapped
# in {{Refbegin}}...{{Refend}}), completely outside any <ref> tag. Citations
# in the article body then point at these entries via {{sfn}}/{{harv}}.
# =============================================================================

BIBLIOGRAPHY_SECTION_PATTERN = re.compile(
    r"(={2,5})\s*(works cited|bibliography|further reading|sources)\s*={2,5}",
    re.IGNORECASE,
)

HEADING_PATTERN = re.compile(r"\n(={2,5})[^=\n]+={2,5}\s*\n")


def find_section_end(text: str, start: int, heading_level: int) -> int:
    """
    Find where a section (opened at `start` with `heading_level` '=' signs)
    ends: at the next heading of equal or shallower depth. Deeper headings
    are subsections (e.g. "==== Books ====" under "=== Works cited ===")
    and must NOT end the section.
    """

    for heading_match in HEADING_PATTERN.finditer(text, start):

        if len(heading_match.group(1)) <= heading_level:
            return heading_match.start()

    return len(text)

CITE_TEMPLATE_START_PATTERN = re.compile(
    r"\{\{\s*(cite|vcite|citation)\b",
    re.IGNORECASE,
)


def strip_ref_tags(wikitext: str) -> str:
    """Remove <ref>...</ref> spans so they aren't double-counted as bibliography entries."""

    return REF_TAG_PATTERN.sub(" ", wikitext)


def extract_balanced_template(text: str, start: int) -> Tuple[str, int]:
    """Given text[start:] beginning with '{{', return (template_text, end_index)."""

    depth = 0
    i = start

    while i < len(text) - 1:

        if text[i : i + 2] == "{{":
            depth += 1
            i += 2
            continue

        if text[i : i + 2] == "}}":
            depth -= 1
            i += 2

            if depth == 0:
                return text[start:i], i

            continue

        i += 1

    return text[start:], len(text)


def extract_bibliography_entries(
    wikitext: str,
) -> List[Dict[str, Any]]:
    """
    Find {{cite ...}}/{{citation}} templates that live outside <ref> tags,
    scoped to bibliography-like sections so we don't pick up unrelated
    infobox/navbox citation templates elsewhere on the page.
    """

    entries: List[Dict[str, Any]] = []

    without_refs = strip_ref_tags(wikitext)

    section_matches = list(
        BIBLIOGRAPHY_SECTION_PATTERN.finditer(without_refs)
    )

    if not section_matches:
        return entries

    for section_match in section_matches:

        heading_level = len(section_match.group(1))

        section_start = section_match.end()

        section_end = find_section_end(
            without_refs, section_start, heading_level
        )

        section_text = without_refs[section_start:section_end]

        for cite_match in CITE_TEMPLATE_START_PATTERN.finditer(section_text):

            template_text, _ = extract_balanced_template(
                section_text, cite_match.start()
            )

            entries.append(
                {
                    "content": template_text,
                    "reference_type": "bibliography_entry",
                }
            )

    return entries


def bibliography_entry_key(entry_content: str) -> Optional[str]:
    """Build a (surname, year) match key from a bibliography {{cite ...}} template."""

    citation = parse_citation(entry_content)

    surname = None

    if citation.get("authors"):
        surname = citation["authors"][0].split()[-1]

    year = None

    year_source = citation.get("year") or citation.get("date")

    if year_source:
        year_match = re.search(r"(19|20)\d{2}", year_source)

        if year_match:
            year = year_match.group(0)

    surname_key = normalize_key_fragment(surname)

    if not surname_key or not year:
        return None

    return f"{surname_key}_{year}"


# =============================================================================
# WIKIPEDIA REFERENCE EXTRACTION - SHORTENED FOOTNOTES ({{sfn}} / {{harv*}})
# =============================================================================

SFN_PATTERN = re.compile(
    r"\{\{\s*(sfn|sfnp|harv|harvnb|harvtxt)\s*\|([^{}]*)\}\}",
    re.IGNORECASE,
)


def parse_sfn_template(params_text: str) -> Optional[str]:
    """Return a (surname, year) match key from an {{sfn|...}}-style template, or None."""

    parts = [p.strip() for p in params_text.split("|")]

    surname = None
    year = None

    for part in parts:

        if "=" in part:
            # Named parameter (p=, pp=, loc=, ref=, ...) - not part of the key.
            continue

        year_match = re.fullmatch(r"(19|20)\d{2}[a-z]?", part)

        if year_match:
            year = re.match(r"(19|20)\d{2}", part).group(0)
            continue

        if surname is None and part:
            surname = part

    surname_key = normalize_key_fragment(surname)

    if not surname_key or not year:
        return None

    return f"{surname_key}_{year}"


def extract_shortened_footnotes(
    wikitext: str,
) -> List[Dict[str, Any]]:
    """Find every {{sfn}}/{{harv*}} in-text pointer and its match key."""

    pointers = []

    for match in SFN_PATTERN.finditer(wikitext):

        key = parse_sfn_template(match.group(2))

        pointers.append(
            {
                "raw": match.group(0),
                "key": key,
            }
        )

    return pointers


def extract_shortened_footnote_references(
    wikitext: str,
) -> List[Dict[str, Any]]:
    """
    Build reference-shaped records for the shortened-footnote pattern:
    match each unique {{sfn}}/{{harv*}} target to its bibliography entry.
    One reference record is produced PER UNIQUE bibliography key (not per
    in-text pointer) so a book cited 40 times is only audited once.
    """

    bibliography_entries = extract_bibliography_entries(wikitext)

    keyed_entries: Dict[str, str] = {}

    for entry in bibliography_entries:

        key = bibliography_entry_key(entry["content"])

        if key and key not in keyed_entries:
            keyed_entries[key] = entry["content"]

    pointers = extract_shortened_footnotes(wikitext)

    if not pointers and not keyed_entries:
        return []

    citation_counts: Dict[Optional[str], int] = {}

    for pointer in pointers:
        citation_counts[pointer["key"]] = (
            citation_counts.get(pointer["key"], 0) + 1
        )

    refs: List[Dict[str, Any]] = []

    seen_keys = set()

    for pointer in pointers:

        key = pointer["key"]

        if key in seen_keys:
            continue

        seen_keys.add(key)

        if key is None:

            refs.append(
                {
                    "index": len(refs) + 1,
                    "name": None,
                    "group": None,
                    "is_reused": False,
                    "content": pointer["raw"],
                    "status": "unresolved_dangling",
                    "reference_type": "shortened_footnote_unparseable",
                    "in_text_citation_count": citation_counts[key],
                }
            )

            continue

        content = keyed_entries.get(key)

        if content is None:

            refs.append(
                {
                    "index": len(refs) + 1,
                    "name": key,
                    "group": None,
                    "is_reused": False,
                    "content": pointer["raw"],
                    "status": "unresolved_dangling",
                    "reference_type": "shortened_footnote_no_bibliography_match",
                    "in_text_citation_count": citation_counts[key],
                }
            )

            continue

        refs.append(
            {
                "index": len(refs) + 1,
                "name": key,
                "group": None,
                "is_reused": False,
                "content": content,
                "status": "resolved",
                "reference_type": "shortened_footnote_matched",
                "in_text_citation_count": citation_counts[key],
            }
        )

    # Bibliography entries that exist but are never pointed at by any {{sfn}}
    # (e.g. "Further reading") are still worth auditing - append them too.

    pointed_keys = {p["key"] for p in pointers if p["key"]}

    for key, content in keyed_entries.items():

        if key in pointed_keys:
            continue

        refs.append(
            {
                "index": len(refs) + 1,
                "name": key,
                "group": None,
                "is_reused": False,
                "content": content,
                "status": "resolved",
                "reference_type": "bibliography_entry_unreferenced",
                "in_text_citation_count": 0,
            }
        )

    return refs


# =============================================================================
# CITATION PARSER
# =============================================================================

def parse_citation(text: str) -> Dict[str, Any]:

    result = {
        "title": None,
        "journal": None,
        "date": None,
        "year": None,
        "doi": None,
        "pmid": None,
        "pmc": None,
        "url": None,
        "authors": [],
        "publisher": None,
        "volume": None,
        "issue": None,
        "pages": None,
        "citation_template": None,
        "template_type": None,
        "parse_method": None,
    }

    # -------------------------------------------------------------------------
    # First extract identifiers directly from raw text.
    # This works even if there is NO citation template.
    # -------------------------------------------------------------------------

    raw_identifiers = extract_identifiers_from_text(text)

    result["doi"] = raw_identifiers["doi"]
    result["pmid"] = raw_identifiers["pmid"]
    result["pmc"] = raw_identifiers["pmc"]
    result["url"] = raw_identifiers["url"]

    # -------------------------------------------------------------------------
    # Template parsing
    # -------------------------------------------------------------------------

    if mwparserfromhell is not None:

        try:
            code = mwparserfromhell.parse(text)

            for template in code.filter_templates(recursive=True):

                name = str(template.name).strip().lower()

                if not (
                    name.startswith("cite")
                    or name.startswith("vcite")
                    or name == "citation"
                ):
                    continue

                result["citation_template"] = name

                if name.startswith("cite "):
                    result["template_type"] = name[5:].strip()

                elif name.startswith("vcite "):
                    result["template_type"] = name[6:].strip()

                else:
                    result["template_type"] = name

                fields: Dict[str, Optional[str]] = {}

                for param in template.params:

                    key = str(param.name).strip().lower()

                    value = clean_value(
                        str(param.value)
                    )

                    fields[key] = value

                def get(*keys: str) -> Optional[str]:

                    for key in keys:

                        if fields.get(key):
                            return fields[key]

                    return None

                result["title"] = get(
                    "title",
                    "article",
                )

                result["journal"] = get(
                    "journal",
                    "magazine",
                    "work",
                    "website",
                    "periodical",
                )

                result["date"] = get("date")

                result["year"] = get("year")

                result["doi"] = (
                    normalize_doi(get("doi"))
                    or result["doi"]
                )

                result["pmid"] = (
                    normalize_pmid(get("pmid"))
                    or result["pmid"]
                )

                result["pmc"] = (
                    normalize_pmc(
                        get(
                            "pmc",
                            "pmcid",
                        )
                    )
                    or result["pmc"]
                )

                result["url"] = (
                    get("url")
                    or result["url"]
                )

                result["publisher"] = get(
                    "publisher"
                )

                result["volume"] = get(
                    "volume"
                )

                result["issue"] = get(
                    "issue"
                )

                result["pages"] = get(
                    "pages",
                    "page",
                    "at",
                )

                for i in range(1, 50):

                    last = get(
                        f"last{i}",
                        f"author-last{i}",
                    )

                    first = get(
                        f"first{i}",
                        f"author-first{i}",
                    )

                    if last:

                        result["authors"].append(
                            (
                                f"{first} {last}".strip()
                                if first
                                else last
                            )
                        )

                if not result["authors"]:

                    last1 = get("last", "author-last")

                    if last1:

                        first1 = get("first", "author-first")

                        result["authors"].append(
                            (
                                f"{first1} {last1}".strip()
                                if first1
                                else last1
                            )
                        )

                if not result["authors"]:

                    vauthors = get("vauthors")

                    if vauthors:

                        # vauthors uses Vancouver style "Lastname Initials"
                        # (e.g. "Ferri FF") - keep just the surname so it
                        # lines up with the "Lastname" convention used by
                        # last1=/first1= elsewhere in this parser.
                        result["authors"] = [
                            x.strip().split()[0]
                            for x in vauthors.split(",")
                            if x.strip()
                        ]

                if not result["authors"]:

                    authors_field = get("author", "authors")

                    if authors_field:

                        result["authors"] = [
                            x.strip()
                            for x in re.split(r";|,| and ", authors_field)
                            if x.strip()
                        ]

                result["parse_method"] = (
                    "mediawiki_citation_template"
                )

                return result

        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Plain reference fallback
    # -------------------------------------------------------------------------

    result["parse_method"] = "raw_reference_fallback"

    # Try to remove obvious markup.
    plain = re.sub(
        r"<[^>]+>",
        " ",
        text,
    )

    plain = re.sub(
        r"\{\{.*?\}\}",
        " ",
        plain,
        flags=re.DOTALL,
    )

    plain = re.sub(
        r"\[\[|\]\]",
        "",
        plain,
    )

    plain = clean_value(plain) or ""

    # Try to detect a title around quotation marks.
    quoted = re.search(
        r'["“](.+?)["”]',
        plain,
    )

    if quoted:
        result["title"] = clean_value(
            quoted.group(1)
        )

    # Try to detect a likely article title from italic markup
    # before stripping it completely.
    if not result["title"]:

        italic = re.search(
            r"''([^']{20,300})''",
            text,
        )

        if italic:
            result["title"] = clean_value(
                italic.group(1)
            )

    # Detect year.
    year_match = re.search(
        r"\b(19|20)\d{2}\b",
        plain,
    )

    if year_match:
        result["year"] = year_match.group(0)

    # If no title can be safely extracted, leave it None.
    # The resolver can still use DOI / PMID / URL.

    return result


# =============================================================================
# COMPARISON
# =============================================================================

def compare_exact(
    wikipedia_value: Optional[str],
    candidate_value: Optional[str],
) -> str:

    if not wikipedia_value or not candidate_value:
        return "unknown"

    if normalize_text(wikipedia_value) == normalize_text(
        candidate_value
    ):
        return "match"

    return "conflict"


def compare_year(
    wikipedia_year: Optional[str],
    candidate_year: Optional[str],
) -> str:

    if not wikipedia_year or not candidate_year:
        return "unknown"

    a = re.search(
        r"\b(19|20)\d{2}\b",
        wikipedia_year,
    )

    b = re.search(
        r"\b(19|20)\d{2}\b",
        candidate_year,
    )

    if not a or not b:
        return "unknown"

    year_a = int(a.group(0))
    year_b = int(b.group(0))

    if year_a == year_b:
        return "match"

    if abs(year_a - year_b) <= 1:
        return "match"

    return "conflict"


def compare_title(
    wikipedia_title: Optional[str],
    candidate_title: Optional[str],
) -> str:

    if not wikipedia_title or not candidate_title:
        return "unknown"

    a = normalize_text(wikipedia_title)
    b = normalize_text(candidate_title)

    if not a or not b:
        return "unknown"

    if a == b:
        return "match"

    if len(a) >= 40 and len(b) >= 40:

        if a.startswith(b) or b.startswith(a):
            return "match"

    return "conflict"


def compare_journal(
    wikipedia_journal: Optional[str],
    candidate_journal: Optional[str],
) -> str:

    if not wikipedia_journal or not candidate_journal:
        return "unknown"

    a = set(
        normalize_text(
            wikipedia_journal
        ).split()
    )

    b = set(
        normalize_text(
            candidate_journal
        ).split()
    )

    if a == b:
        return "match"

    if a.issubset(b) or b.issubset(a):
        return "match"

    return "conflict"


def compare_author(
    wikipedia_authors: List[str],
    candidate_authors: List[str],
) -> str:

    if not wikipedia_authors or not candidate_authors:
        return "unknown"

    wiki = normalize_text(
        wikipedia_authors[0]
    )

    candidate = normalize_text(
        candidate_authors[0]
    )

    if not wiki or not candidate:
        return "unknown"

    if wiki.split()[-1] == candidate.split()[-1]:
        return "match"

    return "conflict"


def compare_candidate(
    citation: Dict[str, Any],
    candidate: Dict[str, Any],
) -> Dict[str, str]:

    return {
        "title": compare_title(
            citation.get("title"),
            candidate.get("title"),
        ),
        "author": compare_author(
            citation.get("authors", []),
            candidate.get("authors", []),
        ),
        "year": compare_year(
            citation.get("year")
            or citation.get("date"),
            candidate.get("year")
            or candidate.get("date"),
        ),
        "journal": compare_journal(
            citation.get("journal"),
            candidate.get("journal"),
        ),
    }


def candidate_is_strong(
    comparisons: Dict[str, str],
) -> bool:

    return (
        comparisons["title"] == "match"
        and comparisons["author"] == "match"
        and comparisons["year"] == "match"
        and comparisons["journal"] != "conflict"
    )


# =============================================================================
# CROSSREF
# =============================================================================

def crossref_get_doi(
    doi: str,
) -> Optional[Dict[str, Any]]:

    doi = normalize_doi(doi)

    if not doi:
        return None

    time.sleep(POLITE_DELAY_SECONDS)

    try:

        response = requests.get(
            f"{CROSSREF_WORK_URL}/{doi}",
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return None

        return response.json().get("message")

    except requests.RequestException:
        return None


def crossref_search(
    title: Optional[str],
    author: Optional[str] = None,
) -> List[Dict[str, Any]]:

    if not title:
        return []

    params = {
        "query.title": title,
        "rows": 10,
    }

    if author:
        params["query.author"] = author

    time.sleep(POLITE_DELAY_SECONDS)

    try:

        response = requests.get(
            CROSSREF_WORK_URL,
            params=params,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return []

        return (
            response.json()
            .get("message", {})
            .get("items", [])
        )

    except requests.RequestException:
        return []


# =============================================================================
# PUBMED
# =============================================================================

def pubmed_get(
    pmid: str,
) -> Optional[Dict[str, Any]]:

    pmid = normalize_pmid(pmid)

    if not pmid:
        return None

    time.sleep(POLITE_DELAY_SECONDS)

    try:

        response = requests.get(
            PUBMED_ESUMMARY,
            params={
                "db": "pubmed",
                "id": pmid,
                "retmode": "json",
            },
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return None

        return (
            response.json()
            .get("result", {})
            .get(pmid)
        )

    except requests.RequestException:
        return None


def pubmed_search(
    title: Optional[str],
    author: Optional[str] = None,
) -> List[Dict[str, Any]]:

    if not title:
        return []

    query = f'"{title}"[Title]'

    if author:
        query += f" AND {author}[Author]"

    url = (
        "https://eutils.ncbi.nlm.nih.gov/"
        "entrez/eutils/esearch.fcgi"
    )

    time.sleep(POLITE_DELAY_SECONDS)

    try:

        response = requests.get(
            url,
            params={
                "db": "pubmed",
                "term": query,
                "retmode": "json",
                "retmax": 10,
            },
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return []

        ids = (
            response.json()
            .get("esearchresult", {})
            .get("idlist", [])
        )

        results = []

        for pmid in ids:

            item = pubmed_get(pmid)

            if item:
                results.append(item)

        return results

    except requests.RequestException:
        return []


# =============================================================================
# EUROPE PMC
# =============================================================================

def europepmc_search(
    title: Optional[str],
    author: Optional[str] = None,
) -> List[Dict[str, Any]]:

    if not title:
        return []

    query = f'TITLE:"{title}"'

    if author:
        query += f' AND AUTHOR:"{author}"'

    time.sleep(POLITE_DELAY_SECONDS)

    try:

        response = requests.get(
            EUROPEPMC_SEARCH,
            params={
                "query": query,
                "format": "json",
                "pageSize": 10,
            },
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return []

        return (
            response.json()
            .get("resultList", {})
            .get("result", [])
        )

    except requests.RequestException:
        return []


# =============================================================================
# CANDIDATE CONVERSION
# =============================================================================

def crossref_candidate(
    candidate: Dict[str, Any],
) -> Dict[str, Any]:

    year = None

    published = (
        candidate.get("published-print")
        or candidate.get("published")
    )

    if published:

        parts = published.get(
            "date-parts",
            [[None]],
        )

        if parts and parts[0]:
            year = str(parts[0][0])

    return {
        "title": (
            candidate.get("title", [""])[0]
            if candidate.get("title")
            else None
        ),
        "journal": (
            candidate.get(
                "container-title",
                [""],
            )[0]
            if candidate.get("container-title")
            else None
        ),
        "year": year,
        "authors": [
            (
                f"{a.get('given', '')} "
                f"{a.get('family', '')}"
            ).strip()
            for a in candidate.get(
                "author",
                [],
            )
        ],
        "doi": candidate.get("DOI"),
        "publisher": candidate.get("publisher"),
    }


def pubmed_candidate(
    candidate: Dict[str, Any],
) -> Dict[str, Any]:

    return {
        "title": candidate.get("title"),
        "journal": (
            candidate.get("fulljournalname")
            or candidate.get("source")
        ),
        "year": candidate.get("pubdate"),
        "authors": [
            a.get("name", "")
            for a in candidate.get(
                "authors",
                [],
            )
        ],
    }


def europepmc_candidate(
    candidate: Dict[str, Any],
) -> Dict[str, Any]:

    return {
        "title": candidate.get("title"),
        "journal": candidate.get("journalTitle"),
        "year": candidate.get("pubYear"),
        "authors": (
            candidate.get(
                "authorString",
                "",
            ).split(",")
            if candidate.get("authorString")
            else []
        ),
        "doi": candidate.get("doi"),
        "pmid": candidate.get("pmid"),
        "pmcid": candidate.get("pmcid"),
    }


# =============================================================================
# RESOLUTION
# =============================================================================

def resolve_source(
    citation: Dict[str, Any],
) -> Dict[str, Any]:

    audit = {
        "identifiers": {
            "doi": normalize_doi(
                citation.get("doi")
            ),
            "pmid": normalize_pmid(
                citation.get("pmid")
            ),
            "pmc": normalize_pmc(
                citation.get("pmc")
            ),
            "url": citation.get("url"),
        },
        "queries_attempted": [],
        "candidates": [],
        "status": STATUS_UNRESOLVED,
        "reason": "",
    }

    # =========================================================================
    # DOI
    # =========================================================================

    if citation.get("doi"):

        doi = normalize_doi(
            citation["doi"]
        )

        audit["queries_attempted"].append(
            f"Crossref DOI lookup: {doi}"
        )

        candidate = crossref_get_doi(doi)

        if candidate:

            data = crossref_candidate(candidate)

            comparisons = compare_candidate(
                citation,
                data,
            )

            audit["candidates"].append(
                {
                    "source": "Crossref DOI",
                    "metadata": data,
                    "comparisons": comparisons,
                }
            )

            conflicts = [
                field
                for field, value in comparisons.items()
                if value == "conflict"
            ]

            if not conflicts:

                audit["status"] = STATUS_IDENTIFIED

                audit["reason"] = (
                    "DOI resolved successfully and no supplied "
                    "bibliographic field conflicts with Crossref."
                )

                return audit

            audit["status"] = STATUS_CONFLICTING

            audit["reason"] = (
                "DOI resolved, but metadata conflicts with "
                "the supplied citation."
            )

            return audit

    # =========================================================================
    # PMID
    # =========================================================================

    if citation.get("pmid"):

        pmid = normalize_pmid(
            citation["pmid"]
        )

        audit["queries_attempted"].append(
            f"PubMed PMID lookup: {pmid}"
        )

        candidate = pubmed_get(pmid)

        if candidate:

            data = pubmed_candidate(candidate)

            comparisons = compare_candidate(
                citation,
                data,
            )

            audit["candidates"].append(
                {
                    "source": "PubMed PMID",
                    "metadata": data,
                    "comparisons": comparisons,
                }
            )

            conflicts = [
                field
                for field, value in comparisons.items()
                if value == "conflict"
            ]

            if not conflicts:

                audit["status"] = STATUS_IDENTIFIED

                audit["reason"] = (
                    "PMID resolved successfully and no supplied "
                    "bibliographic field conflicts with PubMed."
                )

                return audit

            audit["status"] = STATUS_CONFLICTING

            audit["reason"] = (
                "PMID resolved, but metadata conflicts with "
                "the supplied citation."
            )

            return audit

    # =========================================================================
    # TITLE DISCOVERY
    # =========================================================================

    title = citation.get("title")

    first_author = (
        citation["authors"][0]
        if citation.get("authors")
        else None
    )

    # -------------------------------------------------------------------------
    # Crossref
    # -------------------------------------------------------------------------

    if title:

        audit["queries_attempted"].append(
            "Crossref title discovery"
        )

        candidates = crossref_search(
            title,
            first_author,
        )

        strong = []

        for candidate in candidates:

            data = crossref_candidate(candidate)

            comparisons = compare_candidate(
                citation,
                data,
            )

            entry = {
                "source": "Crossref title search",
                "metadata": data,
                "comparisons": comparisons,
            }

            audit["candidates"].append(entry)

            if candidate_is_strong(comparisons):
                strong.append(entry)

        if len(strong) == 1:

            audit["status"] = STATUS_IDENTIFIED

            audit["reason"] = (
                "Exactly one Crossref candidate satisfied "
                "the strict bibliographic criteria."
            )

            return audit

        if len(strong) > 1:

            audit["status"] = STATUS_POSSIBLE

            audit["reason"] = (
                "Multiple Crossref candidates satisfied the "
                "strict bibliographic criteria."
            )

            return audit

    # -------------------------------------------------------------------------
    # PubMed
    # -------------------------------------------------------------------------

    if title:

        audit["queries_attempted"].append(
            "PubMed title discovery"
        )

        candidates = pubmed_search(
            title,
            first_author,
        )

        strong = []

        for candidate in candidates:

            data = pubmed_candidate(candidate)

            comparisons = compare_candidate(
                citation,
                data,
            )

            entry = {
                "source": "PubMed title search",
                "metadata": data,
                "comparisons": comparisons,
            }

            audit["candidates"].append(entry)

            if candidate_is_strong(comparisons):
                strong.append(entry)

        if len(strong) == 1:

            audit["status"] = STATUS_IDENTIFIED

            audit["reason"] = (
                "Exactly one PubMed candidate satisfied "
                "the strict bibliographic criteria."
            )

            return audit

        if len(strong) > 1:

            audit["status"] = STATUS_POSSIBLE

            audit["reason"] = (
                "Multiple PubMed candidates satisfied the "
                "strict bibliographic criteria."
            )

            return audit

    # -------------------------------------------------------------------------
    # Europe PMC
    # -------------------------------------------------------------------------

    if title:

        audit["queries_attempted"].append(
            "Europe PMC title discovery"
        )

        candidates = europepmc_search(
            title,
            first_author,
        )

        strong = []

        for candidate in candidates:

            data = europepmc_candidate(candidate)

            comparisons = compare_candidate(
                citation,
                data,
            )

            entry = {
                "source": "Europe PMC title search",
                "metadata": data,
                "comparisons": comparisons,
            }

            audit["candidates"].append(entry)

            if candidate_is_strong(comparisons):
                strong.append(entry)

        if len(strong) == 1:

            audit["status"] = STATUS_IDENTIFIED

            audit["reason"] = (
                "Exactly one Europe PMC candidate satisfied "
                "the strict bibliographic criteria."
            )

            return audit

        if len(strong) > 1:

            audit["status"] = STATUS_POSSIBLE

            audit["reason"] = (
                "Multiple Europe PMC candidates satisfied "
                "the strict bibliographic criteria."
            )

            return audit

    # =========================================================================
    # UNRESOLVED
    # =========================================================================

    if not (
        citation.get("title")
        or citation.get("doi")
        or citation.get("pmid")
        or citation.get("pmc")
        or citation.get("url")
    ):

        audit["status"] = STATUS_UNRESOLVED

        audit["reason"] = (
            "Reference was extracted, but no usable title, "
            "identifier, or URL could be safely extracted."
        )

    else:

        audit["status"] = STATUS_UNRESOLVED

        audit["reason"] = (
            "Usable reference information was extracted, but "
            "available deterministic identifiers and strict "
            "bibliographic discovery methods did not establish "
            "a unique source."
        )

    return audit


# =============================================================================
# EXPLANATION
# =============================================================================

def determine_confidence(
    status: str,
) -> str:

    if status == STATUS_IDENTIFIED:
        return "high"

    if status == STATUS_POSSIBLE:
        return "medium"

    if status == STATUS_CONFLICTING:
        return "high"

    if status == STATUS_UNRESOLVED:
        return "none"

    if status == STATUS_INVALID_IDENTIFIER:
        return "high"

    if status == STATUS_OUT_OF_SCOPE:
        return "not_applicable"

    return "unknown"


def build_resolution_explanation(
    citation: Dict[str, Any],
    result: Dict[str, Any],
) -> Dict[str, Any]:

    status = result["status"]

    candidates = result.get(
        "candidates",
        [],
    )

    strong_candidates = [
        c
        for c in candidates
        if c.get("comparisons")
        and candidate_is_strong(
            c["comparisons"]
        )
    ]

    missing = []

    if not citation.get("title"):
        missing.append("title")

    if not citation.get("authors"):
        missing.append("authors")

    if not citation.get("year") and not citation.get("date"):
        missing.append("year/date")

    if not citation.get("journal"):
        missing.append("journal")

    if not citation.get("doi"):
        missing.append("DOI")

    if not citation.get("pmid"):
        missing.append("PMID")

    if status == STATUS_IDENTIFIED:

        explanation = (
            "The resolver established a source using a deterministic "
            "identifier or a unique strict bibliographic match."
        )

    elif status == STATUS_POSSIBLE:

        explanation = (
            f"{len(strong_candidates)} strong candidate(s) were found, "
            "but uniqueness was not established. The resolver therefore "
            "refused to choose automatically."
        )

    elif status == STATUS_CONFLICTING:

        explanation = (
            "A deterministic identifier resolved to a source, but one "
            "or more supplied bibliographic fields conflict with the "
            "external record."
        )

    else:

        explanation = (
            "The reference was retained and audited, but the available "
            "evidence was insufficient to establish one unique source."
        )

    return {
        "decision": result.get("reason"),
        "confidence": determine_confidence(status),
        "explanation": explanation,
        "missing_or_unavailable_fields": missing,
        "methods_attempted": result.get(
            "queries_attempted",
            [],
        ),
        "candidate_count": len(candidates),
        "strong_candidate_count": len(
            strong_candidates
        ),
    }


# =============================================================================
# AUDIT RECORD
# =============================================================================

def build_citation_audit_record(
    number: int,
    reference: Dict[str, Any],
    citation: Dict[str, Any],
    result: Dict[str, Any],
) -> Dict[str, Any]:

    explanation = build_resolution_explanation(
        citation,
        result,
    )

    return {
        "citation_number": number,

        "wikipedia_reference": {
            "reference_index": reference["index"],
            "name": reference.get("name"),
            "group": reference.get("group"),
            "is_reused": reference.get(
                "is_reused",
                False,
            ),
            "extraction_status": reference.get(
                "status"
            ),
            "reference_type": reference.get(
                "reference_type"
            ),
            "in_text_citation_count": reference.get(
                "in_text_citation_count"
            ),
            "raw_content": reference.get(
                "content"
            ),
        },

        "extracted_citation": citation,

        "resolution": {
            "status": result["status"],
            "confidence": explanation["confidence"],
            "decision": explanation["decision"],
            "explanation": explanation["explanation"],
            "missing_or_unavailable_fields": (
                explanation[
                    "missing_or_unavailable_fields"
                ]
            ),
            "resolver_reason": result.get(
                "reason"
            ),
        },

        "search": {
            "methods_attempted": result.get(
                "queries_attempted",
                []
            ),
            "candidate_count": len(
                result.get(
                    "candidates",
                    []
                )
            ),
            "strong_candidate_count": (
                explanation[
                    "strong_candidate_count"
                ]
            ),
        },

        "candidates": result.get(
            "candidates",
            []
        ),
    }


# =============================================================================
# WIKIPEDIA
# =============================================================================

def fetch_wikipedia(
    page: str,
) -> Optional[str]:

    try:

        response = requests.get(
            WIKI_API_URL,
            params={
                "action": "parse",
                "format": "json",
                "page": page,
                "prop": "wikitext",
            },
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            return None

        return (
            response.json()
            .get("parse", {})
            .get("wikitext", {})
            .get("*", "")
        )

    except requests.RequestException:
        return None


# =============================================================================
# MAIN
# =============================================================================

def main() -> None:

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    page = "Parkinson's disease"

    limit = None

    if "--limit" in sys.argv:

        try:

            position = sys.argv.index(
                "--limit"
            )

            limit = int(
                sys.argv[position + 1]
            )

            if limit <= 0:
                raise ValueError

        except (ValueError, IndexError):

            print(
                "Usage: python citation_auditor.py --limit 20"
            )

            return

    started = current_timestamp()

    print("=" * 75)
    print("MEDICAL KNOWLEDGE DRIFT")
    print("SOURCE EXTRACTION + RESOLUTION")
    print("=" * 75)

    print(
        f"Resolver version: {RESOLVER_VERSION}"
    )

    print(
        f"Page: {page}"
    )

    print()

    wikitext = fetch_wikipedia(page)

    if not wikitext:

        print(
            "ERROR: Could not retrieve Wikipedia page."
        )

        return

    ref_tag_references = extract_all_references(
        wikitext
    )

    shortened_footnote_references = (
        extract_shortened_footnote_references(wikitext)
    )

    # Re-index the combined list so citation_number stays contiguous.

    references = ref_tag_references + shortened_footnote_references

    for i, reference in enumerate(references, 1):
        reference["index"] = i

    usable_references = [
        r
        for r in references
        if r.get("content")
    ]

    total_references = len(
        references
    )

    total_usable = len(
        usable_references
    )

    if limit:
        usable_references = (
            usable_references[:limit]
        )

    print(
        f"<ref>-tag references extracted: "
        f"{len(ref_tag_references)}"
    )

    print(
        f"Shortened-footnote ({{sfn}}/harv) references extracted: "
        f"{len(shortened_footnote_references)}"
    )

    print(
        f"Total references extracted: "
        f"{total_references}"
    )

    print(
        f"Usable references detected: "
        f"{total_usable}"
    )

    print(
        f"References selected for audit: "
        f"{len(usable_references)}"
    )

    print()

    results = []

    # -------------------------------------------------------------------------
    # Cache resolution by normalized content, so references that resolve to
    # byte-identical bibliographic text (reused <ref name=...> entries,
    # duplicate {{sfn}} targets already deduped above, etc.) don't trigger
    # redundant external API calls.
    # -------------------------------------------------------------------------

    resolution_cache: Dict[str, Tuple[Dict[str, Any], Dict[str, Any]]] = {}

    for number, reference in enumerate(
        usable_references,
        1,
    ):

        cache_key = normalize_text(reference["content"]) or reference["content"]

        cached = resolution_cache.get(cache_key)

        if cached:
            citation, result = cached
        else:
            citation = parse_citation(reference["content"])
            result = resolve_source(citation)
            resolution_cache[cache_key] = (citation, result)

        title = (
            citation.get("title")
            or citation.get("url")
            or "Unparsed / no title"
        )

        print(
            f"[{number}/{len(usable_references)}] "
            f"{title}"
        )

        record = build_citation_audit_record(
            number,
            reference,
            citation,
            result,
        )

        results.append(record)

        print(
            f"    TYPE: "
            f"{reference.get('reference_type')}"
        )

        print(
            f"    STATUS: "
            f"{result['status']}"
        )

        print(
            f"    CONFIDENCE: "
            f"{record['resolution']['confidence']}"
        )

        print(
            f"    CANDIDATES: "
            f"{record['search']['candidate_count']}"
        )

        print(
            f"    REASON: "
            f"{result['reason']}"
        )

        print()

    # =========================================================================
    # SUMMARY
    # =========================================================================

    counts = {
        STATUS_IDENTIFIED: 0,
        STATUS_POSSIBLE: 0,
        STATUS_CONFLICTING: 0,
        STATUS_UNRESOLVED: 0,
        STATUS_INVALID_IDENTIFIER: 0,
        STATUS_OUT_OF_SCOPE: 0,
    }

    reference_types: Dict[str, int] = {}

    for record in results:

        status = record[
            "resolution"
        ][
            "status"
        ]

        counts[status] = (
            counts.get(status, 0) + 1
        )

        reference_type = (
            record[
                "wikipedia_reference"
            ].get(
                "reference_type"
            )
            or "unknown"
        )

        reference_types[reference_type] = (
            reference_types.get(
                reference_type,
                0,
            )
            + 1
        )

    finished = current_timestamp()

    # =========================================================================
    # AUDIT JSON
    # =========================================================================

    audit_document = {

        "audit_metadata": {
            "project": "Medical Knowledge Drift",
            "resolver": (
                "Citation Auditor / Source Resolver"
            ),
            "resolver_version": RESOLVER_VERSION,
            "generated_at_utc": finished,
            "started_at_utc": started,
            "wikipedia_page": page,
            "data_source": "English Wikipedia",
            "purpose": (
                "Audit every usable Wikipedia reference and determine "
                "whether it can be safely resolved to a unique source."
            ),
            "decision_policy": (
                "The resolver never guesses. Ambiguous or insufficient "
                "evidence remains unresolved."
            ),
        },

        "input": {

            "page": page,

            "ref_tag_references_extracted": len(
                ref_tag_references
            ),

            "shortened_footnote_references_extracted": len(
                shortened_footnote_references
            ),

            "total_references_extracted": (
                total_references
            ),

            "usable_references_detected": (
                total_usable
            ),

            "references_audited": len(
                results
            ),

            "limit_applied": limit,
        },

        "reference_type_distribution": (
            reference_types
        ),

        "summary": {

            "references_examined": len(
                results
            ),

            "identified": counts[
                STATUS_IDENTIFIED
            ],

            "possible": counts[
                STATUS_POSSIBLE
            ],

            "conflicting": counts[
                STATUS_CONFLICTING
            ],

            "unresolved": counts[
                STATUS_UNRESOLVED
            ],

            "invalid_identifier": counts[
                STATUS_INVALID_IDENTIFIER
            ],

            "out_of_scope": counts[
                STATUS_OUT_OF_SCOPE
            ],
        },

        "citations": results,
    }

    with open(
        "audit.json",
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            audit_document,
            file,
            indent=4,
            ensure_ascii=False,
        )

    # =========================================================================
    # FINAL TERMINAL SUMMARY
    # =========================================================================

    print("=" * 75)
    print("FINAL SUMMARY")
    print("=" * 75)

    print(
        f"References extracted: "
        f"{total_references}"
    )

    print(
        f"References audited: "
        f"{len(results)}"
    )

    print()

    print(
        f"identified: "
        f"{counts[STATUS_IDENTIFIED]}"
    )

    print(
        f"possible: "
        f"{counts[STATUS_POSSIBLE]}"
    )

    print(
        f"conflicting: "
        f"{counts[STATUS_CONFLICTING]}"
    )

    print(
        f"unresolved: "
        f"{counts[STATUS_UNRESOLVED]}"
    )

    print(
        f"invalid_identifier: "
        f"{counts[STATUS_INVALID_IDENTIFIER]}"
    )

    print(
        f"out_of_scope: "
        f"{counts[STATUS_OUT_OF_SCOPE]}"
    )

    print()

    print(
        "Reference types:"
    )

    for ref_type, count in sorted(
        reference_types.items()
    ):

        print(
            f"    {ref_type}: {count}"
        )

    print()

    print(
        "Full audit trail saved to: audit.json"
    )

    print(
        f"Audit timestamp: {finished}"
    )


if __name__ == "__main__":
    main()