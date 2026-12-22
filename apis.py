"""The search and scraping APIs we look for, and the code that proves a project calls one.

A pattern matches a direct call only: the vendor's endpoint or the vendor's own SDK.
Framework wrappers (for example LangChain's TavilySearchResults) do not match on purpose.
"""

import re

PATTERNS: dict[str, str] = {
    "Tavily": r"api\.tavily\.com|\bfrom tavily import|\bimport tavily\b|\b(?:Async)?TavilyClient\(|@tavily/core",
    "SerpAPI": r"serpapi\.com/search|\bfrom serpapi import|\bimport serpapi\b|[\"']serpapi[\"']|google-search-results-nodejs",
    "Serper": r"(?:google|scrape)\.serper\.dev",
    "Exa": r"api\.exa\.ai|\bfrom exa_py import|\bimport exa_py\b|[\"']exa-js[\"']",
    "Brave": r"api\.search\.brave\.com",
    "Firecrawl": r"api\.firecrawl\.dev|\bfrom firecrawl import|\bimport firecrawl\b|@mendable/firecrawl-js|[\"']firecrawl[\"']",
    "Jina": r"\b[rs]\.jina\.ai",
    "SearchApi": r"searchapi\.io/api",
    "Linkup": r"api\.linkup\.so|\bfrom linkup import|[\"']linkup-sdk[\"']",
    "Perplexity": r"api\.perplexity\.ai/search",
    "Bing": r"api\.bing\.microsoft\.com",
    "Google CSE": r"googleapis\.com/customsearch",
    "ScrapingBee": r"app\.scrapingbee\.com|\bfrom scrapingbee import",
    "Bright Data": r"api\.brightdata\.com",
    "You.com": r"(?:api\.ydc-index\.io|ydc-index\.io)",
}

# The vendors' own organisations. Their demos would never swap to another provider.
VENDOR_OWNERS = {
    "tavily-ai",
    "serpapi",
    "serper-dev",
    "exa-labs",
    "brave",
    "firecrawl",
    "mendableai",
    "jina-ai",
    "searchapi",
    "linkupplatform",
    "perplexityai",
    "brightdata",
    "luminati-io",
    "nimbleway",
    "scrapingbee",
    "youdotcom-oss",
}

# Files that mention an API without calling it.
NOT_CODE = re.compile(
    r"(?:\.(?:md|mdx|rst|txt|lock|toml|ya?ml|json|env|example|sample|html|csv|svg)$)|(?:^|/)(?:docs?|tests?|__tests__|node_modules)/",
    re.IGNORECASE,
)

COMMENT = re.compile(r"^\s*(?:#|//|\*|/\*)")


def is_code(path: str) -> bool:
    """True when the path looks like program code, not docs, config or tests."""
    return not NOT_CODE.search(path)


# An SDK import alone proves nothing. The file must also create the client or call it.
ENDPOINT = re.compile(r"https?://|\bapi\.|\.dev\b|\.io/")
CLIENT = re.compile(
    r"\b(?:Async)?(?:TavilyClient|Firecrawl(?:App)?|Exa|LinkupClient|GoogleSearch|ScrapingBeeClient)\(|\btavily\(|\bserpapi\.(?:Client|search)\("
)
METHOD = re.compile(
    r"(?<!\bre)\.(?:search|search_and_contents|searchAndContents|find_similar\w*|qna_search|get_search_context|get_dict|getJson"
    r"|scrape\w*|crawl\w*|extract|get_contents|getContents)\("
)


def find_call(api: str, text: str) -> tuple[int, str] | None:
    """The line where the file uses ``api``: (line number, line), or None.

    A method call on the vendor's SDK client comes first, then the vendor's endpoint, then the
    line that creates the client. Commented-out lines do not count.
    """
    pattern = re.compile(PATTERNS[api])
    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if not COMMENT.match(line)]
    named = [(n, line) for n, line in lines if pattern.search(line)]
    if not named:
        return None
    endpoint = [(n, line) for n, line in named if ENDPOINT.search(line)]
    clients = [(n, line) for n, line in lines if CLIENT.search(line)]
    methods = [(n, line) for n, line in lines if METHOD.search(line)] if clients else []
    for group in (methods, endpoint, clients):
        if group:
            number, line = group[0]
            return number, line.strip()[:200]
    return None
