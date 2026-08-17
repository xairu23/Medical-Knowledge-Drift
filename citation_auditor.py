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

response = requests.get(url, headers=headers, params=params)

if response.status_code == 200:
    data = response.json()
    wikitext = data["parse"]["wikitext"]["*"]

    references = re.findall(r"<ref(?:\s+[^>]*)?>(.*?)</ref>", wikitext, re.DOTALL)

    print("Parkinson's disease")
    print("References found:", len(references))

    for number, reference in enumerate(references, 1):
        print("\nReference", number)
        print(reference[:500])
else:
    print("Request failed:", response.status_code)