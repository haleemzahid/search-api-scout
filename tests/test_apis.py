from apis import find_call, is_code


def test_endpoint_is_a_call():
    assert find_call("Serper", 'import requests\nr = requests.post("https://google.serper.dev/search")')[0] == 2


def test_import_alone_is_not_a_call():
    assert find_call("Tavily", "from tavily import TavilyClient\n") is None


def test_method_call_wins_over_the_client_line():
    code = "from tavily import TavilyClient\nclient = TavilyClient()\nclient.search('x')\n"
    assert find_call("Tavily", code) == (3, "client.search('x')")


def test_typescript_client():
    code = 'import FirecrawlApp from "@mendable/firecrawl-js";\nexport const app = new FirecrawlApp({ apiKey });\n'
    assert find_call("Firecrawl", code)[0] == 2


def test_framework_wrapper_and_comments_do_not_count():
    assert (
        find_call("Tavily", "from langchain_community.tools import TavilySearchResults\nTavilySearchResults()") is None
    )
    assert find_call("Serper", "# https://google.serper.dev/search") is None


def test_docs_and_tests_are_not_code():
    assert is_code("src/tools/search.py") and is_code("app/api/route.ts")
    assert not any(map(is_code, ["README.md", "docs/a.py", "tests/a.py", ".env.example", "package.json"]))


def test_regex_search_is_not_a_web_search():
    code = "import re\nfrom tavily import TavilyClient\nre.search('a', 'b')\nclient = TavilyClient()\n"
    assert find_call("Tavily", code)[0] == 4
