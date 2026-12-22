# Notes on WebRouter

Tested with WebRouter 0.19.0, Python 3.12 and Windows 11, on December 22, 2026. Every point below comes from a real
run or a small test. The most important ones are first.

## What broke

### 1. A budget error stops the agent loop

When nothing fits the budget, `tools.call()` raises `BudgetExceededError`. Other failures come back as an error result
that the model can read. This one does not, so a loop written like the docs example crashes in the middle of a run.

```
BudgetExceededError: Nothing fits the budget: extract:nimble skipped: est. $0.001 > $0.0001 left;
extract:tavily skipped: est. $0.008 > $0.0001 left; extract:jina skipped: price unknown under a cost cap; ...
```

- Cause: `TOOL_FAILURES` in `integrations/errors.py` holds `ProviderError` and `DeadlineExceededError` only.
- Workaround here: catch it and tell the model that the budget is used up.
- Suggestion: return it as an error result, or show the `try` in the OpenAI example.

### 2. A new thread ignores the budget, with no warning

Agents often run tool calls side by side. Inside `with router.budget(Budget(max_cost_usd=0.0001))`:

| Where the same call ran | Result |
| --- | --- |
| Main thread | `BudgetExceededError`, as expected |
| New `threading.Thread` | The call ran, with no cap |
| New thread with `contextvars.copy_context()` | `BudgetExceededError`, as expected |

The fix is documented, but on the "Running in production" page. The budget page only says that a thread must call
through `b`, and that does not work with the OpenAI tools, because `WebRouterTools` does not accept `b`:

```
WebRouterTools(b)
AttributeError: 'BudgetScope' object has no attribute 'default_provider'
```

A cost limit that turns off silently is the riskiest point in this list.

- Workaround here: run each job with `contextvars.copy_context().run`.
- Suggestion: put the `copy_context` example on the budget page and in the OpenAI example, and let `WebRouterTools` take
  the budget scope.

### 3. Source code comes back damaged

Page reading returns markdown by default. For a raw code file, Nimble joined the lines and escaped the underscores:

```
import json import os from typing import Literal ... def \_\_init\_\_(self, query, headers=None, ...
```

The model can still guess the meaning, but line numbers and exact matches are lost. `format="text"` was served by Tavily.
It kept the line breaks, lost the indentation and still escaped the underscores. `format="html"` returned the file
exactly as it is, which is not an obvious choice for a `.py` file.

- Suggestion: return `text/plain` pages as they are.

### 4. `format="html"` leaves only two free providers

With no key, only Nimble and Firecrawl were tried for `format="html"`. In one run Nimble reached its rate limit and
Firecrawl refused the address, so **152 of 158 page reads failed**.

```
[auto] no backend in the chain could serve the request:
nimble: [nimble] cooling down after a 429 for 416.4s more; auto passed it over without calling it;
firecrawl: [firecrawl] HTTP 403: Unfortunately, your IP address looks like a VPN or proxy, so Firecrawl
can't be used without an API key from here.
```

The message is clear. The surprise is that one option quietly shortens the fallback list from five providers to two.
With a free Nimble key the next run had no failed page reads.

- Suggestion: name the providers that were skipped because of `format` in the same message.

### 5. The model reads the GitHub menu, not the README

Each page is cut at 8,000 characters for the model. The page of `assafelovic/gpt-researcher` had 47,482 characters, and
the README text started at about 23,900. The model got the site menu and none of the README. There is no way to ask for
the next part.

- Workaround here: read files from `raw.githubusercontent.com` and raise `document_chars`.
- Suggestion: remove menus before the cut, or add an `offset` argument to the extract tool.

## What was confusing

- **Keyless providers and the budget.** A free Nimble call costs $0 but is checked at its paid price ($0.001 a page). With
  almost no budget left, free page reads are refused too. The docs explain this, but it is easy to miss.
- **Jina under a cap.** Free Jina is skipped with `price unknown under a cost cap`. A cap makes a free provider unusable.
- **Jina's cost.** The free access page says a free call reports `cost_usd == 0.0`. A free Jina call reported `None`.
- **You.com without a key.** `provider="you-mcp"` failed with `HTTP 307` and `kind=bad_request`. It looks like a redirect
  that is not followed.
- **Naming a keyless provider.** `auto` uses Keenable with no key, but `provider="keenable"` raises
  `No API key for provider 'keenable'`. The message does not mention `allow_keyless=True`.

## What worked well

- The first search worked right after `pip install`, with no key and no account.
- Fallback did its job for search. In one run five different providers answered, with no extra code.
- `tools.definitions()`, `tools.guide()` and `tools.call()` fit the Responses API directly. The tool loop is short.
- Adding the Nimble key needed no code change. `PreferredRouter("cheap")` then kept search on free providers and used
  Nimble for reading files.
- Every response names its provider and cost, so the call log was easy to write.
- The error messages are specific. Most of these notes needed only the message, not a debugger.
