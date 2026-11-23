"""Run the extraction prompt over a set of papers and save every model response.

For each paper the model gets the versioned instructions (prompts/<version>.md)
as the system prompt and "Article number: <n>" plus data/text/<n>.txt as the
user message, and must answer with JSON matching prompts/<version>.schema.json.

Each response is saved as data/extraction/<run>/responses/<n>.json with the
parsed output, the raw text, token usage, timing and the prompt's version and
hash, so a run can be audited and reassembled without new calls. A run is
tied to one prompt version, provider, model and effort (recorded in run.json);
rerunning the same command resumes it: papers with a valid response are
skipped, failed ones are tried again. The prompt files must not change during
a run (checked by hash).

After the calls, assemble.py builds dataset.csv and dataset_quotes.csv in the
run directory (skip with --no-assemble).

Providers:
    foundry-claude   Claude on Microsoft Foundry (anthropic SDK, AnthropicFoundry),
                     structured outputs, system prompt cached. .env:
                     AZURE_FOUNDRY_API_KEY plus AZURE_FOUNDRY_RESOURCE (resource
                     name) or AZURE_FOUNDRY_BASE_URL.
    azure-openai     Other models deployed on Azure (openai SDK against the
                     OpenAI-compatible v1 endpoint), strict JSON schema output.
                     .env: AZURE_OPENAI_BASE_URL (e.g.
                     https://<resource>.openai.azure.com/openai/v1/), AZURE_OPENAI_API_KEY.
    replay-old       No API: rewrites the old hand coding (VR 2015-2019) as model
                     output. Tests the runner, assembly and compare_old.py end to end.

    uv run scripts/extract.py --run tuning_v1_<model> --split tuning \\
        --provider foundry-claude --model <deployment> [--effort high] [--workers 4]
    uv run scripts/extract.py --run test_replay --split tuning --provider replay-old
    uv run scripts/extract.py --run x --split tuning --provider foundry-claude --model m --dry-run
"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import papers
import xplore

PROMPTS = xplore.ROOT / "prompts"
RUNS = xplore.DATA / "extraction"
SPLIT = xplore.ROOT / "config" / "split_2015-2019.csv"
MAX_TOKENS = 64000      # output + thinking; streamed, so no HTTP timeout concern


# ---------------------------------------------------------------- prompt

def load_prompt(version):
    md = (PROMPTS / f"{version}.md").read_text(encoding="utf-8")
    schema_text = (PROMPTS / f"{version}.schema.json").read_text(encoding="utf-8")
    sha = hashlib.sha256((md + "\0" + schema_text).encode()).hexdigest()[:16]
    out_schema = json.loads(schema_text)
    # Annotation-only keys some APIs reject at the top level.
    for k in ("$schema", "title"):
        out_schema.pop(k, None)
    return md, out_schema, sha


def user_message(an):
    text = (papers.TEXT / f"{an}.txt").read_text(encoding="utf-8")
    return f"Article number: {an}\n\n{text}"


def validate(inst, sch, path="$"):
    """Errors for the JSON Schema subset our schemas use (type, enum, anyOf,
    properties/required/additionalProperties, items). Empty list = valid."""
    if "anyOf" in sch:
        branches = [validate(inst, s, path) for s in sch["anyOf"]]
        return [] if any(not b for b in branches) else [f"{path}: matches no anyOf branch"]
    errors = []
    t = sch.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "null": type(None),
             "boolean": bool, "number": (int, float)}
    if t and not isinstance(inst, types[t]) or (t == "integer" and isinstance(inst, bool)):
        return [f"{path}: expected {t}, got {type(inst).__name__}"]
    if "enum" in sch and inst not in sch["enum"]:
        errors.append(f"{path}: {inst!r} not in {sch['enum']}")
    if t == "object":
        props = sch.get("properties", {})
        errors += [f"{path}: missing {k}" for k in sch.get("required", []) if k not in inst]
        if sch.get("additionalProperties") is False:
            errors += [f"{path}: unexpected {k}" for k in inst if k not in props]
        for k, v in inst.items():
            if k in props:
                errors += validate(v, props[k], f"{path}.{k}")
    if t == "array" and "items" in sch:
        for i, v in enumerate(inst):
            errors += validate(v, sch["items"], f"{path}[{i}]")
    return errors


# ---------------------------------------------------------------- providers

def env(var, required=True):
    """A setting from the environment, else from .env."""
    if os.environ.get(var):
        return os.environ[var]
    try:
        return xplore.load_env(var)
    except (RuntimeError, OSError):
        if required:
            sys.exit(f"{var} is not set (environment or .env)")
        return None


class FoundryClaude:
    name = "foundry-claude"

    def __init__(self, model, effort, fallback_model):
        import anthropic
        self.anthropic = anthropic
        kw = {"api_key": env("AZURE_FOUNDRY_API_KEY"), "max_retries": 6, "timeout": 900}
        base_url = env("AZURE_FOUNDRY_BASE_URL", required=False)
        if base_url:
            kw["base_url"] = base_url
        else:
            kw["resource"] = env("AZURE_FOUNDRY_RESOURCE")
        if fallback_model:
            # Foundry has no server-side refusal fallback; the SDK middleware
            # retries a refused request on the fallback deployment.
            kw["middleware"] = [anthropic.BetaRefusalFallbackMiddleware([{"model": fallback_model}])]
        self.client = anthropic.AnthropicFoundry(**kw)
        self.model, self.effort, self.fallback = model, effort, fallback_model

    def call(self, system, out_schema, user):
        output_config = {"format": {"type": "json_schema", "schema": out_schema}}
        if self.effort:
            output_config["effort"] = self.effort
        messages_api = self.client.beta.messages if self.fallback else self.client.messages
        with messages_api.stream(
            model=self.model,
            max_tokens=MAX_TOKENS,
            # Instructions are identical for every paper: cache them.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
        ) as stream:
            msg = stream.get_final_message()
            request_id = stream.request_id
        return {
            "raw_text": "".join(b.text for b in msg.content if b.type == "text"),
            "stop_reason": msg.stop_reason,
            "served_by": msg.model,
            "usage": msg.usage.to_dict(),
            "request_id": request_id,
        }


class AzureOpenAI:
    name = "azure-openai"

    def __init__(self, model, effort, fallback_model):
        import openai
        if fallback_model:
            sys.exit("--fallback-model applies to foundry-claude only")
        self.client = openai.OpenAI(base_url=env("AZURE_OPENAI_BASE_URL"),
                                    api_key=env("AZURE_OPENAI_API_KEY"),
                                    max_retries=6, timeout=900)
        self.model, self.effort = model, effort

    def call(self, system, out_schema, user):
        kw = {"reasoning_effort": self.effort} if self.effort else {}
        resp = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_schema",
                             "json_schema": {"name": "extraction", "schema": out_schema, "strict": True}},
            **kw,
        )
        choice = resp.choices[0]
        return {
            "raw_text": choice.message.content or "",
            "stop_reason": choice.finish_reason,
            "served_by": resp.model,
            "usage": resp.usage.model_dump() if resp.usage else {},
            "request_id": resp.id,
        }


class ReplayOld:
    """The old hand coding dressed up as model output (no API call)."""
    name = "replay-old"

    def __init__(self, model, effort, fallback_model):
        import compare_old
        self.co = compare_old
        self.old = papers.load_old_coding()

    def call(self, system, out_schema, user):
        an = user.split("\n", 1)[0].removeprefix("Article number: ").strip()
        if an not in self.old:
            raise RuntimeError(f"{an}: no old coding to replay")
        studies = [r for r in self.old[an] if self.co.old_is_study(r)]

        def f(v):
            return {"value": v, "quotes": []}

        def study(r, i):
            vals = {nc: self.co.old_value(r[oc]) for oc, nc in self.co.STUDY_FIELDS}
            s = {k: f("NA") for k in out_schema["properties"]["studies"]["items"]["required"]
                 if k not in ("study_number", "notes", "review_flag", "review_reason")}
            s.update(study_number=i, notes="NA", review_flag="No", review_reason="NA")
            s["study_type"] = f("Main")
            for key, col in [("total_participants", "Total participants"),
                             ("female_participants", "Female participants"),
                             ("male_participants", "Male participants"),
                             ("min_age", "Min age"), ("max_age", "Max age"),
                             ("mean_age", "Mean age"), ("age_sd", "Age SD")]:
                s[key] = f(vals[col])
            s["count_basis"] = f("NA" if vals["Total participants"] == "NA" else "Unknown")
            return s

        out = {"study_inventory": "Replay of the old hand coding.",
               "has_user_study": f("Yes" if studies else "No"),
               "studies": [study(r, i) for i, r in enumerate(studies, 1)],
               "paper_total": None}
        if len(studies) >= 2:
            pt = {k: v for k, v in out["studies"][0].items()
                  if k not in ("study_number", "study_label", "study_type", "reused_from")}
            pt.update({k: f("NA") for k, v in pt.items() if isinstance(v, dict)})
            pt.update(notes="Replay: no paper total in the old coding.", review_flag="No")
            out["paper_total"] = pt
        return {"raw_text": json.dumps(out), "stop_reason": "end_turn", "served_by": "replay-old",
                "usage": {}, "request_id": None}


PROVIDERS = {p.name: p for p in (FoundryClaude, AzureOpenAI, ReplayOld)}


# ---------------------------------------------------------------- selection

def select_papers(args):
    all_papers = {p["article_number"]: p for p in papers.load_papers()}
    if args.articles:
        ids = [a.strip() for a in args.articles.split(",") if a.strip()]
    elif args.split:
        with open(SPLIT, newline="", encoding="utf-8") as f:
            ids = [r["article_number"] for r in csv.DictReader(f) if r["split"] == args.split]
    elif args.period:
        ids = [an for an, p in all_papers.items() if p["period"] == args.period]
    else:
        ids = list(all_papers)
    unknown = [a for a in ids if a not in all_papers]
    if unknown:
        sys.exit(f"not in the dataset: {', '.join(unknown)}")
    no_text = [a for a in ids if not (papers.TEXT / f"{a}.txt").exists()]
    if no_text:
        sys.exit(f"no data/text/<n>.txt for: {', '.join(no_text)} (run xml_to_text.py)")
    ids = sorted(set(ids), key=int)
    return ids[:args.limit] if args.limit else ids


# ---------------------------------------------------------------- run

def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def is_done(path):
    if not path.exists():
        return False
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("status") == "ok"
    except json.JSONDecodeError:
        return False


def run_one(provider, an, system, out_schema, meta):
    started = dt.datetime.now(dt.timezone.utc)
    t0 = time.monotonic()
    rec = {"article_number": an, **meta, "started": started.isoformat(timespec="seconds")}
    try:
        res = provider.call(system, out_schema, user_message(an))
        rec.update(res)
        if res["stop_reason"] in ("refusal", "max_tokens", "length", "content_filter"):
            raise RuntimeError(f"stopped: {res['stop_reason']}")
        output = json.loads(res["raw_text"])
        errors = validate(output, out_schema)
        rec["output"] = output
        rec["schema_errors"] = errors
        rec["status"] = "ok" if not errors else "invalid"
    except Exception as e:      # recorded per paper; the run goes on
        rec.setdefault("output", None)
        rec["status"] = "error"
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["seconds"] = round(time.monotonic() - t0, 1)
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run name: output goes to data/extraction/<run>/")
    sel = ap.add_mutually_exclusive_group(required=True)
    sel.add_argument("--split", choices=["tuning", "test"], help="papers from config/split_2015-2019.csv")
    sel.add_argument("--period", choices=["2020+", "2015-2019"])
    sel.add_argument("--articles", help="comma-separated article numbers")
    sel.add_argument("--all", action="store_true", help="all 2,306 papers")
    ap.add_argument("--limit", type=int, help="only the first N papers (by article number)")
    ap.add_argument("--prompt", default="extract_v1", help="prompt version (file stem in prompts/)")
    ap.add_argument("--provider", required=True, choices=sorted(PROVIDERS))
    ap.add_argument("--model", help="model or deployment name (required except for replay-old)")
    ap.add_argument("--effort", help="reasoning effort passed to the model (provider-specific values)")
    ap.add_argument("--fallback-model", help="foundry-claude: deployment to retry refusals on")
    ap.add_argument("--workers", type=int, default=4, help="parallel requests")
    ap.add_argument("--dry-run", action="store_true", help="show what would be sent; no calls")
    ap.add_argument("--no-assemble", action="store_true")
    args = ap.parse_args()
    if args.provider != "replay-old" and not args.model:
        ap.error("--model is required")

    system, out_schema, sha = load_prompt(args.prompt)
    ids = select_papers(args)
    run_dir = RUNS / args.run
    resp_dir = run_dir / "responses"
    meta = {"run": args.run, "prompt_version": args.prompt, "prompt_sha": sha,
            "provider": args.provider, "model": args.model, "effort": args.effort,
            "fallback_model": args.fallback_model}

    todo = [an for an in ids if not is_done(resp_dir / f"{an}.json")]
    chars = sum((papers.TEXT / f"{an}.txt").stat().st_size for an in todo)
    print(f"Run {args.run}: {len(ids)} papers selected, {len(ids) - len(todo)} already done, "
          f"{len(todo)} to call; paper text ~{chars / 1e6:.1f}M chars "
          f"(~{chars / 4 / 1e6:.2f}M tokens, rough) + instructions {len(system):,} chars each")

    if args.dry_run:
        if todo:
            print(f"\n--- system prompt: prompts/{args.prompt}.md (sha {sha})")
            print(f"--- user message for {todo[0]} (first 600 chars):\n{user_message(todo[0])[:600]}")
        return

    run_dir.mkdir(parents=True, exist_ok=True)
    resp_dir.mkdir(exist_ok=True)
    run_file = run_dir / "run.json"
    if run_file.exists():
        prev = json.loads(run_file.read_text(encoding="utf-8"))
        diff = {k: (prev.get(k), v) for k, v in meta.items() if prev.get(k) != v}
        if diff:
            sys.exit(f"run {args.run} was started with different settings {diff}; "
                     "use a new --run name (prompts are never edited after use)")
    else:
        write_json(run_file, {**meta, "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})

    provider = PROVIDERS[args.provider](args.model, args.effort, args.fallback_model)
    lock = threading.Lock()
    counts = {"ok": 0, "invalid": 0, "error": 0}
    tokens = {}

    def done(rec, k):
        write_json(resp_dir / f"{rec['article_number']}.json", rec)
        with lock:
            counts[rec["status"]] += 1
            for key, v in (rec.get("usage") or {}).items():
                if isinstance(v, int):
                    tokens[key] = tokens.get(key, 0) + v
            msg = rec.get("error") or "; ".join(rec.get("schema_errors", [])[:2])
            u = rec.get("usage") or {}
            print(f"[{k}/{len(todo)}] {rec['article_number']} {rec['status']} {rec['seconds']}s "
                  f"in={u.get('input_tokens', u.get('prompt_tokens', '-'))} "
                  f"cached={u.get('cache_read_input_tokens', '-')} "
                  f"out={u.get('output_tokens', u.get('completion_tokens', '-'))}"
                  + (f"  {msg}" if msg else ""), flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_one, provider, an, system, out_schema, meta) for an in todo]
        for k, fut in enumerate(as_completed(futures), 1):
            done(fut.result(), k)

    print(f"\nCalls: {counts}. Tokens: {tokens}")
    if counts["error"] or counts["invalid"]:
        print("Rerun the same command to retry the failed papers.")
    if not args.no_assemble:
        import assemble
        assemble.build(run_dir)


if __name__ == "__main__":
    main()
