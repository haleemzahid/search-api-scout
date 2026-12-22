# search-api-scout

A small Python agent that finds open-source AI agent projects on GitHub and shows which web search API each one calls.
Every result links to the line of code that makes the call.

It runs on the OpenAI Responses API and uses [WebRouter](https://github.com/Nimbleway/webrouter) for all web search and
page reading.

**Result of the run on December 22, 2026: 39 projects, 7 search APIs, $0.24 of web calls.**

![Search API found in each project](docs/charts/search-apis.png)

| File | What is in it |
| --- | --- |
| [results/projects.csv](results/projects.csv) | The 39 projects |
| [TOP10.md](TOP10.md) | The 10 projects where WebRouter would be easiest to swap in |
| [NOTES.md](NOTES.md) | What broke and what was confusing in WebRouter, with error messages |
| [docs/report.pdf](docs/report.pdf) | The short report as a PDF |
| [results/calls.jsonl](results/calls.jsonl) | Every web call: provider, cost, time |

## Run it

You need Python 3.11 or later.

```bash
pip install -r requirements.txt

export OPENAI_API_KEY=...    # required
export NIMBLE_API_KEY=...    # recommended, the free plan is enough
export GITHUB_TOKEN=...      # recommended, GitHub allows only 60 requests an hour without it

python scout.py --target 45
```

In PowerShell, set a key with `$env:OPENAI_API_KEY = "..."`.

| Option | Default | Meaning |
| --- | --- | --- |
| `--target` | 40 | Stop after this many confirmed projects |
| `--budget` | 1.0 | WebRouter cost cap, in dollars |
| `--model` | gpt-5.4-mini | Any model that supports the Responses API |
| `--min-stars` | 10 | Skip smaller repositories |
| `--candidates FILE` | | Reuse a saved `candidates.json` and skip the search step |
| `--finish-only` | | Rebuild the CSV and the draft top 10 from `records.json` |

`python charts.py` draws the charts again. `python -m pytest` runs the tests (`pip install pytest` first).

## How it works

```mermaid
flowchart LR
    A["Search<br/>8 APIs x 3 kinds of agent"] --> B["88 candidates"]
    B --> C["Filter with GitHub data<br/>stars, forks, vendors"]
    C --> D["54 repositories"]
    D --> E["The agent reads<br/>the source files"]
    E --> F{"Is the call really<br/>in the file?"}
    F -- yes --> G["45 confirmed"]
    F -- no --> H["Rejected"]
    G --> I["Review<br/>39 in the CSV"]
```

1. **Search.** For each API the model runs its own searches and names repositories. A repository counts only if it was in
   a search result or on a page the agent read. Names from the model's memory are dropped.
2. **Read.** For each repository the model lists the files, reads the likely ones and points at the call.
3. **Check.** The script looks for the vendor's endpoint or SDK call in the file the agent read. No match, no row.
   An import alone is not enough. Framework wrappers, such as LangChain's `TavilySearchResults`, do not count.
4. **Review.** Three archived repositories were removed. Three more are listed with reasons in
   [excluded.json](excluded.json).

All 39 evidence links were then opened again with a separate script. Each one points at a line that is in the file.

## Results

![Main language of each project](docs/charts/languages.png)

![The 15 projects with the most stars](docs/charts/stars.png)

## Cost

![Which provider answered each web call](docs/charts/providers.png)

| | |
| --- | --- |
| Time | 14 minutes |
| Web calls | 552, all answered |
| Web cost | $0.24 of the $1.00 cap |
| Model | gpt-5.4-mini, 371 requests |
| Model tokens | 5.5 million in (2.3 million from cache), 65 thousand out |

The web cost is WebRouter's own estimate from list prices. The model tokens are billed by OpenAI and are not part of the
$1 cap.

## Limits

- The list is a sample, not a count of the whole market. It depends on what the search providers return.
- Many projects support several APIs, and the CSV names one. The model chose which one, and Tavily is first in its list,
  so Tavily's share may be too high.
- A new run can give a slightly different list. In a short second run, Open WebUI was listed with Jina instead of
  SearchApi, and CrewAI was rejected as a framework.
- Four repositories were dropped because the agent did not reach a decision in 16 steps. Some of them may qualify.
- `last_updated` is the date of the last push on GitHub.

## License

[MIT](LICENSE)
