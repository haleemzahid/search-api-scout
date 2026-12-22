# Top 10: easiest places to swap in WebRouter

The agent ranked the projects first ([its draft](results/top10-draft.md)). This final order was set after reading
the code behind each candidate. Small single functions come first. Files that are one vendor's plugin inside a larger
framework are left out: there, WebRouter would be one more plugin, not a swap.

| # | Project | API | Why the swap is easy |
| --- | --- | --- | --- |
| 1 | [AmirLayegh/agentic-essay-writer](https://github.com/AmirLayegh/agentic-essay-writer/blob/master/agent.py#L74) | Tavily | It calls `tavily.search(query=q, max_results=2)` and reads only `content` from each result. |
| 2 | [coleam00/PydanticAI-Research-Agent](https://github.com/coleam00/PydanticAI-Research-Agent/blob/main/tools/brave_search.py#L68) | Brave | One function does the whole search and returns `title`, `url` and `description`, which WebRouter results also have. |
| 3 | [mshumer/OpenDeepResearcher](https://github.com/mshumer/OpenDeepResearcher/blob/main/open_deep_researcher.ipynb#L75) | SerpAPI, Jina | One function returns links and one returns page text, so `search` and `extract` replace both and one API key goes away. |
| 4 | [protonspy/advanced-deep-research](https://github.com/protonspy/advanced-deep-research/blob/main/researchers/tavily_search.py#L27) | Tavily | One small class with one `search(query, limit)` method that keeps only title, snippet and link. |
| 5 | [Pokee-AI/PokeeResearchOSS](https://github.com/Pokee-AI/PokeeResearchOSS/blob/main/tool_server/search.py#L123) | Serper | One async function sends the query and a result count, then keeps the organic results. |
| 6 | [Intelligent-Internet/ii-researcher](https://github.com/Intelligent-Internet/ii-researcher/blob/main/ii_researcher/tool_clients/search_client.py#L30) | Tavily, Jina, SerpAPI | It has one method per provider and an `if` to choose between them, which is the part WebRouter already does. |
| 7 | [qx-labs/agents-deep-research](https://github.com/qx-labs/agents-deep-research/blob/main/deep_researcher/tools/web_search.py#L134) | Serper | `SerperClient.search()` maps each result to url, title and description, and the filter step after it can stay as it is. |
| 8 | [langchain-ai/deepagents](https://github.com/langchain-ai/deepagents/blob/main/examples/deep_research/research_agent/tools.py#L59) (deep research example) | Tavily | The tool searches, then downloads each page itself, so `search` plus `extract` covers it. The `topic` option has no direct match. |
| 9 | [guy-hartstein/company-research-agent](https://github.com/guy-hartstein/company-research-agent/blob/main/backend/nodes/researchers/base.py#L210) | Tavily | All searches start from one line in the base class. It is async, so it needs `AsyncWebRouter`, and a second file uses Tavily too. |
| 10 | [D2I-ai/agentic_deep_research](https://github.com/D2I-ai/agentic_deep_research/blob/main/websearch/tavily_api.py#L38) | Tavily | Search and page reading live in one file. It asks for favicons and raw text, so the two parsing helpers need a small change. |
