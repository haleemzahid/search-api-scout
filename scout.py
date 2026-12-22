"""Find open-source AI agent projects on GitHub and the web search API each one calls.

    python scout.py --target 40

1. Discover: for each API, the model searches the web and names GitHub repositories.
2. Verify: for each repository, the model reads source files and points at the call.
   A row is kept only when this script finds the call in a file the agent has read.
3. Rank: the model picks the ten projects where WebRouter would be easiest to swap in.

All web access goes through WebRouter, inside one Budget. GitHub's own API gives the
file list, stars, language and dates.
"""

from __future__ import annotations

import argparse
import contextvars
import csv
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from openai import OpenAI
from web_router import Budget, BudgetExceededError, PreferredRouter, WebRouter
from web_router.integrations.openai import WebRouterTools

from apis import PATTERNS, VENDOR_OWNERS, find_call, is_code

COLUMNS = [
    "repo",
    "url",
    "stars",
    "language",
    "description",
    "search_api",
    "evidence_url",
    "last_updated",
    "checked_at",
]
SEARCHED_APIS = ["Tavily", "SerpAPI", "Serper", "Exa", "Brave", "Firecrawl", "Jina", "Linkup"]
KINDS = [
    "deep research and AI search agents that are popular and have many stars",
    "personal assistants, chat apps and multi-agent frameworks that are popular and have many stars",
    "agents for one job, such as company research, news, finance, sales, travel, writing or coding",
]
REPO_URL = re.compile(r"(?:github\.com|raw\.githubusercontent\.com|api\.github\.com/repos)/([\w.-]+)/([\w.-]+)")
RAW_URL = re.compile(r"https://raw\.githubusercontent\.com/([^/]+/[^/]+)/(?:refs/heads/)?([^/]+)/(.+)")
NOT_OWNERS = {
    "features",
    "topics",
    "search",
    "orgs",
    "login",
    "sponsors",
    "marketplace",
    "about",
    "collections",
    "apps",
}

DISCOVER = """
Your job: find open-source AI agent projects on GitHub whose own code calls the {api} API.
This time look for: {kind}.
Skip: the vendor's own repositories, SDKs, MCP servers that only wrap the API, link lists, tutorials and course notes.
Run 5 to 7 different searches. Vary the words, the language (Python, TypeScript) and code phrases such as an import
line or the endpoint. Well-known projects matter more than small demos. You may read a list page (an "awesome" list or a
comparison article) with web_router_extract to find more names. Then call submit_candidates once with every fitting repository you saw in the results.
Give "owner/name" exactly as it appears in a result URL. Never add a repository from memory.
"""

VERIFY = """
Your job: decide whether one GitHub repository is an AI agent project that calls a web search or scraping API directly.
"Directly" means the vendor's HTTP endpoint or the vendor's own SDK. A framework wrapper, such as LangChain's
TavilySearchResults or a CrewAI tool, does not count.
APIs we track: {apis}.

Steps:
1. Call list_files with a keyword (for example "search", "tavily", "tool") to find likely source files.
2. Read files with web_router_extract, using raw URLs: https://raw.githubusercontent.com/OWNER/REPO/BRANCH/PATH
   Read the README once if you are not sure the project is an agent.
3. Call submit_project with the source file that makes the call, or reject_project with the reason.
A course, a tutorial or a collection of examples is not an agent project. Reject it.
The file must be program code you have read, not a README, config, test or docs page.
If submit_project answers with an error, read another file and try again.
"""

RANK = """
WebRouter is a Python library with one interface for search and extract across many providers:
    router.search(query, max_results=5)   ->  .results[].url / .title / .content
    router.extract(urls)                  ->  .documents[].content
It also has a command line and an MCP server for projects in other languages.

Below are projects that call a search API directly, each with the code around the call.
Pick the 10 where swapping in WebRouter would be easiest. Prefer Python, one small call site, a plain
query-in, results-out function, and few vendor-only options. Avoid a file that is one vendor's plugin inside a
framework with a plugin for each vendor: there the project would add WebRouter, not swap it in. For each, give one short plain sentence on why.
The sentence must name something visible in the code shown. Do not guess about code you cannot see.
"""


def function(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    """A strict function tool in the Responses API shape."""
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TEXT = {"type": "string"}


class Log:
    """One JSON line per WebRouter tool call: who answered, what it cost, how long it took."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.rows: list[dict[str, Any]] = []
        path.write_text("", encoding="utf-8")

    def add(self, **row: Any) -> None:
        row = {"at": datetime.now(UTC).isoformat(timespec="seconds"), **row}
        with self.lock:
            self.rows.append(row)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")


class GitHub:
    """The few GitHub API calls we need. Set GITHUB_TOKEN to go past 60 requests an hour."""

    def __init__(self) -> None:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "search-api-scout"}
        if token := os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(base_url="https://api.github.com", headers=headers, timeout=30, follow_redirects=True)

    def repo(self, name: str) -> dict[str, Any] | None:
        response = self.http.get(f"/repos/{name}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def files(self, name: str, branch: str) -> list[str]:
        response = self.http.get(f"/repos/{name}/git/trees/{branch}", params={"recursive": "1"})
        response.raise_for_status()
        return [item["path"] for item in response.json()["tree"] if item["type"] == "blob"]


class Agent:
    """A tool loop on the OpenAI Responses API. WebRouter runs the web tools, ``local`` runs the rest."""

    def __init__(self, client: OpenAI, model: str, log: Log | None) -> None:
        self.client, self.model, self.log = client, model, log
        self.lock = threading.Lock()
        self.tokens = {"requests": 0, "input": 0, "cached": 0, "output": 0}

    def ask(self, **request: Any) -> Any:
        response = self.client.responses.create(model=self.model, reasoning={"effort": "low"}, **request)
        usage = response.usage
        with self.lock:
            self.tokens["requests"] += 1
            self.tokens["input"] += usage.input_tokens
            self.tokens["cached"] += usage.input_tokens_details.cached_tokens
            self.tokens["output"] += usage.output_tokens
        return response

    def web(self, tools: WebRouterTools, task: str, name: str, arguments: str) -> Any:
        """One WebRouter call, logged. Returns (text for the model, response or None)."""
        started = time.monotonic()
        row: dict[str, Any] = {"task": task, "tool": name, "arguments": arguments}
        try:
            result = tools.call(name, arguments)
        except BudgetExceededError as error:
            # tools.call() raises this instead of returning an error result, so the model is told here.
            self.log.add(**row, provider=None, cost_usd=None, outcome="budget", error=str(error))
            return json.dumps({"error": "The web budget is used up. Finish with what you have."}), None
        response = result.response
        self.log.add(
            **row,
            provider=result.provider,
            cost_usd=getattr(response, "cost_usd", None),
            cost_source=getattr(response, "cost_source", None),
            seconds=round(time.monotonic() - started, 2),
            outcome="error" if result.is_error else "ok",
            error=str(result.error)[:600] if result.error else (result.content[:600] if result.is_error else None),
        )
        return result.content, response

    def run(
        self,
        task: str,
        instructions: str,
        prompt: str,
        tools: WebRouterTools,
        local: dict[str, tuple[dict[str, Any], Callable[..., tuple[str, bool]]]],
        on_web: Callable[[str, Any], None],
        max_steps: int,
    ) -> None:
        """Loop until a local tool says it is done, the model stops, or the steps run out."""
        request = {
            "instructions": tools.guide() + "\n\n" + instructions,
            "tools": [*tools.definitions(), *(definition for definition, _ in local.values())],
        }
        response = self.ask(input=prompt, **request)
        for _ in range(max_steps):
            calls = [item for item in response.output if item.type == "function_call"]
            if not calls:
                return
            outputs, done = [], False
            for call in calls:
                if call.name in local:
                    text, finished = local[call.name][1](**json.loads(call.arguments))
                    done = done or finished
                else:
                    text, web_response = self.web(tools, task, call.name, call.arguments)
                    on_web(text, web_response)
                outputs.append({"type": "function_call_output", "call_id": call.call_id, "output": text})
            if done:
                return
            response = self.ask(input=outputs, previous_response_id=response.id, **request)


def discover(agent: Agent, tools: WebRouterTools, api: str, kind: str) -> list[str]:
    """Repositories the model picked from search results. A name that no result showed is dropped."""
    seen: dict[str, str] = {}
    picked: list[str] = []

    def on_web(text: str, _response: Any) -> None:
        for owner, name in REPO_URL.findall(text):
            name = name.removesuffix(".git").rstrip(".")
            if owner.lower() not in NOT_OWNERS:
                seen.setdefault(f"{owner}/{name}".lower(), f"{owner}/{name}")

    def submit(repos: list[str]) -> tuple[str, bool]:
        picked.extend(seen[repo.lower()] for repo in repos if repo.lower() in seen)
        return "saved", True

    definition = function(
        "submit_candidates",
        "Save the repositories you found. Call this once, at the end.",
        {"repos": {"type": "array", "items": TEXT, "description": "owner/name of each repository"}},
    )
    agent.run(
        f"discover:{api}",
        DISCOVER.format(api=api, kind=kind),
        f"Find {kind}, that call {api}.",
        tools,
        {"submit_candidates": (definition, submit)},
        on_web,
        max_steps=12,
    )
    return picked


def screen(info: dict[str, Any], min_stars: int) -> str | None:
    """Why a repository is not worth reading, or None. Costs no model call."""
    if info["fork"] or info["archived"]:
        return "fork or archived"
    if info["owner"]["login"].lower() in VENDOR_OWNERS:
        return "owned by a search vendor"
    if info["stargazers_count"] < min_stars:
        return f"fewer than {min_stars} stars"
    return None


def verify(agent: Agent, tools: WebRouterTools, github: GitHub, info: dict[str, Any]) -> dict[str, Any]:
    """Read one repository. Returns a record with ``status`` kept or rejected."""
    name, branch = info["full_name"], info["default_branch"]
    paths = github.files(name, branch)
    read: dict[str, str] = {}
    record: dict[str, Any] = {"repo": name, "status": "rejected", "reason": "no decision in the step limit"}

    def on_web(_text: str, response: Any) -> None:
        for document in getattr(response, "documents", None) or []:
            match = RAW_URL.match(document.url)
            if match and match[1].lower() == name.lower() and document.content:
                read[match[3]] = document.content

    def list_files(keyword: str) -> tuple[str, bool]:
        hits = [path for path in paths if keyword.lower() in path.lower()]
        hits.sort(key=lambda path: (not is_code(path), path.count("/"), path))
        return json.dumps({"branch": branch, "matches": len(hits), "paths": hits[:60]}), False

    def submit(search_api: str, path: str, summary: str) -> tuple[str, bool]:
        if path not in read:
            return f"error: you have not read {path}. Read its raw URL first.", False
        if not is_code(path):
            return f"error: {path} is docs, config or a test. Point at program code.", False
        found = {
            "search_api": search_api,
            "evidence_url": f"{info['html_url']}/blob/{branch}/{path}",
            "raw_url": f"https://raw.githubusercontent.com/{name}/{branch}/{path}",
        }
        if not point_at(found, read[path]):
            return (
                f"error: {path} has no direct {search_api} call (an import alone is not enough). "
                "Read the file that makes the call, or reject."
            ), False
        record.update(
            found,
            status="kept",
            reason="",
            url=info["html_url"],
            stars=info["stargazers_count"],
            language=info["language"] or "",
            description=info["description"] or summary,
            last_updated=info["pushed_at"][:10],
            archived=info["archived"],
            checked_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        return "saved", True

    def reject(reason: str) -> tuple[str, bool]:
        record["reason"] = reason
        return "saved", True

    local = {
        "list_files": (
            function("list_files", "List the repository's files whose path contains a keyword.", {"keyword": TEXT}),
            list_files,
        ),
        "submit_project": (
            function(
                "submit_project",
                "Keep this project. Needs a source file you have read.",
                {
                    "search_api": {"type": "string", "enum": list(PATTERNS)},
                    "path": {"type": "string", "description": "Path of the source file that makes the call"},
                    "summary": {"type": "string", "description": "What the project does, in one short sentence"},
                },
            ),
            submit,
        ),
        "reject_project": (function("reject_project", "Drop this project.", {"reason": TEXT}), reject),
    }
    prompt = f"Repository: {name}\nBranch: {branch}\nDescription: {info['description']}\nFiles: {len(paths)}"
    agent.run(f"verify:{name}", VERIFY.format(apis=", ".join(PATTERNS)), prompt, tools, local, on_web, max_steps=16)
    if record["status"] == "rejected" and not read:
        record.update(status="unread", reason="no file could be read: " + record["reason"])
    return record


def rank(agent: Agent, kept: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The model's ten easiest swaps, with one reason each."""
    size = min(10, len(kept))
    projects = "\n\n".join(
        f"## {row['repo']} ({row['language']}, {row['search_api']})\n{row['evidence_url']}\n```\n{row['excerpt']}\n```"
        for row in kept
    )
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["repo", "why"],
        "properties": {"repo": {"type": "string", "enum": [row["repo"] for row in kept]}, "why": TEXT},
    }
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["top"],
        "properties": {"top": {"type": "array", "minItems": size, "maxItems": size, "items": item}},
    }
    response = agent.ask(
        instructions=RANK,
        input=projects,
        text={"format": {"type": "json_schema", "name": "top10", "strict": True, "schema": schema}},
    )
    return json.loads(response.output_text)["top"]


def point_at(record: dict[str, Any], text: str) -> bool:
    """Set the evidence link and the code around it from the file's text. False when the call is not there."""
    hit = find_call(record["search_api"], text)
    if hit is None:
        return False
    lines = text.splitlines()
    record["line"] = hit[1]
    record["evidence_url"] = record["evidence_url"].split("#")[0] + f"#L{hit[0]}"
    record["excerpt"] = "\n".join(lines[max(0, hit[0] - 21) : hit[0] + 30])[:3500]
    return True


def finish(agent: Agent, out: Path, excluded: dict[str, str]) -> None:
    """Rebuild the CSV and the top 10 from records.json. No web calls through WebRouter, one model call."""
    records = json.loads((out / "records.json").read_text(encoding="utf-8"))
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        for row in records:
            if row["status"] != "kept":
                continue
            if row["archived"]:
                row.update(status="rejected", reason="archived")
            elif row["repo"] in excluded:
                row.update(status="excluded", reason=excluded[row["repo"]])
            elif not point_at(row, http.get(row["raw_url"]).raise_for_status().text):
                row.update(status="rejected", reason="the call is no longer in the file")
    kept = sorted((row for row in records if row["status"] == "kept"), key=lambda row: -row["stars"])
    write_outputs(out, kept, rank(agent, kept))
    save_records(out, records)
    print(f"{len(kept)} projects kept, {len(excluded)} excluded after review")


def in_threads(workers: int, jobs: dict[str, Callable[[], Any]]) -> Any:
    """Run jobs side by side and yield (name, result). A failed job is reported and skipped.

    Each job gets a copy of the current context. Without it, WebRouter does not see the
    active Budget in a worker thread, and calls run with no cap.
    """
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(contextvars.copy_context().run, job): name for name, job in jobs.items()}
        for future in as_completed(futures):
            try:
                yield futures[future], future.result()
            except Exception as error:  # noqa: BLE001  one bad repository must not stop the run
                print(f"  failed  {futures[future]}: {type(error).__name__}: {error}", file=sys.stderr)
                yield futures[future], None


def save_records(out: Path, records: list[dict[str, Any]]) -> None:
    """Every repository that was looked at, with the decision. The code excerpts belong to others and stay out."""
    clean = [{key: value for key, value in row.items() if key != "excerpt"} for row in records]
    (out / "records.json").write_text(json.dumps(clean, indent=1, ensure_ascii=False), encoding="utf-8")


def write_outputs(out: Path, kept: list[dict[str, Any]], top: list[dict[str, str]]) -> None:
    with (out / "projects.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(kept)
    by_name = {row["repo"]: row for row in kept}
    lines = ["# Top 10 as the model ranked it", "", "The checked list is in TOP10.md.", ""]
    for place, item in enumerate(top, 1):
        row = by_name[item["repo"]]
        lines.append(
            f"{place}. [{row['repo']}]({row['url']}) ({row['search_api']}, {row['language']}). "
            f"{item['why']} [Code]({row['evidence_url']})"
        )
    (out / "top10-draft.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", type=int, default=40, help="stop after this many confirmed projects")
    parser.add_argument("--budget", type=float, default=1.0, help="WebRouter cost cap in dollars")
    parser.add_argument("--model", default="gpt-5.4-mini")
    parser.add_argument("--min-stars", type=int, default=10)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--finish-only", action="store_true", help="rebuild the CSV and top 10 from records.json")
    parser.add_argument("--candidates", type=Path, help="reuse a candidates.json from an earlier run, skip step 1")
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)

    if args.finish_only:
        excluded = json.loads(Path("excluded.json").read_text(encoding="utf-8"))
        finish(Agent(OpenAI(max_retries=5), args.model, None), args.out, excluded)
        return

    started = time.monotonic()
    log = Log(args.out / "calls.jsonl")
    agent = Agent(OpenAI(max_retries=5), args.model, log)
    github = GitHub()
    # Free search backends first, then the cheapest paid one. This keeps the cap for reading files.
    router = WebRouter(router=PreferredRouter("cheap"))
    router.log_spend(args.out / "spend.jsonl")
    pages = WebRouterTools(router, max_results=10)
    # The default markdown format joins code lines and escapes underscores. "html" returns raw files as they are.
    source = WebRouterTools(router, format="html", document_chars=12_000)

    records: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    with router.budget(Budget(max_cost_usd=args.budget)) as budget:
        found: dict[str, list[str]] = {}
        jobs = {
            f"{api}/{number}": (lambda api=api, kind=kind: discover(agent, pages, api, kind))
            for api in SEARCHED_APIS
            for number, kind in enumerate(KINDS, 1)
        }
        if args.candidates:
            found, jobs = json.loads(args.candidates.read_text(encoding="utf-8")), {}
        for label, repos in in_threads(args.workers, jobs):
            print(f"{label}: {len(repos or [])} candidates")
            for repo in repos or []:
                found.setdefault(repo.lower(), [repo]).append(label)
        print(f"{len(found)} different candidates")
        (args.out / "candidates.json").write_text(json.dumps(found, indent=1), encoding="utf-8")

        # Facts first, so the best-known projects are read first and small demos cost nothing.
        infos: dict[str, dict[str, Any]] = {}
        for repo, info in in_threads(args.workers, {n[0]: (lambda n=n: github.repo(n[0])) for n in found.values()}):
            if info is None:
                records.append({"repo": repo, "status": "rejected", "reason": "not found on GitHub"})
            elif reason := screen(info, args.min_stars):
                records.append({"repo": info["full_name"], "status": "rejected", "reason": reason})
            else:
                infos[info["full_name"]] = info  # a renamed repository comes back under one name
        queue = sorted(infos.values(), key=lambda info: -info["stargazers_count"])
        print(f"{len(queue)} worth reading\n")

        while queue and len(kept) < args.target:
            batch, queue = queue[: args.workers * 2], queue[args.workers * 2 :]
            jobs = {info["full_name"]: (lambda info=info: verify(agent, source, github, info)) for info in batch}
            for repo, record in in_threads(args.workers, jobs):
                record = record or {"repo": repo, "status": "failed", "reason": "error, see stderr"}
                records.append(record)
                if record["status"] == "kept":
                    kept.append(record)
                print(f"  {record['status']:8} {record['repo']}: {record.get('search_api') or record['reason']}")
        status = budget.status()

    kept.sort(key=lambda row: -row["stars"])
    write_outputs(args.out, kept, rank(agent, kept) if kept else [])
    save_records(args.out, records)
    summary = {
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "minutes": round((time.monotonic() - started) / 60, 1),
        "model": args.model,
        "tokens": agent.tokens,
        "candidates": len(found),
        "worth_reading": len(infos),
        "read": sum(row["repo"] in infos for row in records),
        "kept": len(kept),
        "web_calls": len(log.rows),
        "web_spent_usd": status.spent_usd,
        "web_budget_usd": args.budget,
    }
    (args.out / "run.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print("\n" + json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
