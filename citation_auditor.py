import requests
import re

url = "https://en.wikipedia.org/w/api.php"
headers = {"User-Agent": "CitationAuditor/1.0 (educational project)"}

params = {
    "action": "parse",
    "format": "json",
    "page": "Parkinson's disease",
    "prop": "wikitext"
}


def get_field(field_name, text):
    """Look for |field_name=value inside a citation template and return the value, or None."""
    match = re.search(r"\|\s*" + field_name + r"\s*=\s*([^|}]+)", text)
    if match:
        return match.group(1).strip()
    return None


def parse_reference_fields(ref_text):
    """Turn one raw <ref> string into a dictionary of whatever fields it actually has."""

    # journal / magazine / work / website all mean roughly "where was this published"
    journal = (
        get_field("journal", ref_text)
        or get_field("magazine", ref_text)
        or get_field("work", ref_text)
        or get_field("website", ref_text)
    )

    # Authors are usually spread across first1=/last1=, first2=/last2=, etc.
    first_names = re.findall(r"\|\s*first\d*\s*=\s*([^|}]+)", ref_text)
    last_names = re.findall(r"\|\s*last\d*\s*=\s*([^|}]+)", ref_text)

    authors = []
    for first, last in zip(first_names, last_names):
        authors.append(first.strip() + " " + last.strip())

    # Some references use a single "vauthors=" field instead, like:
    # vauthors=Hirohisa W, Dijkstra M, Toshiharu N
    if not authors:
        vauthors = get_field("vauthors", ref_text)
        if vauthors:
            authors = [name.strip() for name in vauthors.split(",")]

    return {
        "title": get_field("title", ref_text),
        "journal": journal,
        "date": get_field("date", ref_text),
        "doi": get_field("doi", ref_text),
        "pmid": get_field("pmid", ref_text),
        "pmc": get_field("pmc", ref_text),
        "url": get_field("url", ref_text),
        "authors": authors,
        "raw": ref_text
    }


response = requests.get(url, headers=headers, params=params)

if response.status_code == 200:
    data = response.json()
    wikitext = data["parse"]["wikitext"]["*"]

    # 1. Explicit <ref>...</ref> citations (extraction unchanged)
    references = re.findall(r"<ref(?:\s+[^>]*)?>(.*?)</ref>", wikitext, re.DOTALL)

    # 1b. Turn each raw reference into a structured dictionary
    parsed_references = [parse_reference_fields(ref) for ref in references]

    # 2. Internal wiki links, like [[Levodopa]] or [[Levodopa|the drug]]
    non_article_namespaces = [
        "File", "Image", "Category", "Help", "Template",
        "Wikipedia", "WP", "Talk", "User", "Portal", "Special", "Module"
    ]

    raw_internal_links = re.findall(r"\[\[([^\]|]+)", wikitext)

    internal_links = []
    for link in raw_internal_links:
        link = link.strip()
        parts = link.split(":", 1)
        if len(parts) == 2 and parts[0].strip() in non_article_namespaces:
            continue
        internal_links.append(link)

    internal_links = list(dict.fromkeys(internal_links))

    # 3. External links with an optional label, like [https://example.com Some Source]
    external_links = re.findall(r"\[(https?://[^\s\]]+)(?:\s+([^\]]+))?\]", wikitext)
    external_links = list(dict.fromkeys(external_links))

    # 4. Plain URLs not wrapped in [ ] and not part of a |url= template parameter
    plain_urls = re.findall(r"(?<!\[)(?<!=)https?://[^\s\]<>\"]+", wikitext)
    plain_urls = list(dict.fromkeys(plain_urls))

    print("Parkinson's disease")
    print("References found (<ref> tags):", len(references))
    print("Internal wiki links found (unique, article namespace only):", len(internal_links))
    print("External links found (unique):", len(external_links))
    print("Plain URLs found (unique):", len(plain_urls))

    print("\n--- <ref> citations (structured) ---")
    for number, citation in enumerate(parsed_references, 1):
        print("\nReference", number)
        print("Title:", citation["title"])
        print("Journal/Source:", citation["journal"])
        print("Date:", citation["date"])
        print("DOI:", citation["doi"])
        print("PMID:", citation["pmid"])
        print("PMC:", citation["pmc"])
        print("URL:", citation["url"])
        print("Authors:", citation["authors"] if citation["authors"] else None)

    print("\n--- Internal wiki links ---")
    for number, link in enumerate(internal_links[:20], 1):
        print(number, "-", link)

    print("\n--- External links ---")
    for number, (link_url, label) in enumerate(external_links[:20], 1):
        print(number, "-", link_url, "|", label if label else "(no label)")

    print("\n--- Plain URLs ---")
    for number, plain_url in enumerate(plain_urls[:20], 1):
        print(number, "-", plain_url)

else:
    print("Request failed:", response.status_code)