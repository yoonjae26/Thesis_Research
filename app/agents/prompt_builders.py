"""User-message builders shared by the agents and the fine-tuning pipeline, so training data has exactly
the production format. Pure functions: no database or network access."""
from app.agents import prompts
from app.agents.prompts import REPORT_SECTIONS


def plan(title: str, question: str, scope: str) -> str:
    return (f"<request>\nTitle: {title}\nResearch question: {question}\n"
            f"Scope: {scope or '(not specified)'}\n</request>\n"
            f"The outline must cover these report sections: {', '.join(REPORT_SECTIONS)}.")


def screen(question: str, scope: str, inclusion: list[str], exclusion: list[str],
           cands: list[tuple[str, str, int | None, str | None]]) -> str:
    """cands: [(key, title, year, abstract)]"""
    crit = (f"Research question: {question}\nScope: {scope or '-'}\n"
            f"Inclusion: {'; '.join(inclusion)}\nExclusion: {'; '.join(exclusion)}")
    blocks = "\n".join(f'<source key="{k}">\nTitle: {t}\nYear: {y or "?"}\n'
                       f'Abstract: {(a or "(no abstract)")[:1500]}\n</source>' for k, t, y, a in cands)
    return f"{crit}\n{blocks}"


def source_header(key: str, title: str, authors: list[str], year: int | None, venue: str | None) -> str:
    a = ", ".join(authors[:4]) + (" et al." if len(authors) > 4 else "")
    return (f'<source key="{key}">\nTitle: {title}\nAuthors: {a or "unknown"}\n'
            f'Year: {year or "unknown"}\nVenue: {venue or "unknown"}\n</source>')


def summary(header: str, context: str, question: str) -> str:
    return f"{header}\n{context}\nResearch question of the user: {question}"


def compare(question: str, summaries: list[dict]) -> str:
    notes = "\n".join(
        f'<source key="{x["cite_key"]}">\nSummary: {x["summary"]}\nObjective: {x["objective"]}\nMethod: {x["method"]}\n'
        f'Data: {x["data"]}\nResults: {x["results"]}\nLimitations: {x["limitations"]}\n</source>' for x in summaries)
    return f"Research question: {question}\n{notes}"


def synthesis(sub_question: str, context: str) -> str:
    return f"Sub-question: {sub_question}\n{context}"


def check(claim: str, context: str) -> str:
    return f"<claim>{claim}</claim>\n{context}"


def report(question: str, scope: str, summaries: list[dict], comparison: dict | None, synthesis: list[dict]) -> str:
    def cite(keys):
        return f" [{', '.join(keys)}]" if keys else ""
    notes = ["<analysis_notes>"]
    for x in summaries:
        notes.append(f'<source key="{x["cite_key"]}">Summary: {x["summary"]}\nResults: {x["results"]}\n'
                     f'Limitations: {x["limitations"]}</source>')
    if comparison:
        for k in ("similarities", "differences", "research_gaps"):
            for pt in comparison.get(k) or []:
                notes.append(f"{k}: {pt['text']}{cite(pt['citations'])}")
    for s in synthesis:
        body = "\n\n".join(f"{pt['text']}{cite(pt['citations'])}" for pt in s["paragraphs"])
        notes.append(f"Sub-question: {s['question']} (status: {s['status']})\n{body}")
    notes.append("</analysis_notes>")
    return (f"Research question: {question}\nScope: {scope or '-'}\n" + "\n".join(notes) +
            "\nWrite: executive_summary (1-2 paragraphs), background (1-2), discussion (2-4), limitations (1-2), "
            "conclusion (1), future_directions (1-3 items).")


def revise(paragraph: str, reason: str, context: str) -> str:
    return f"<paragraph>{paragraph}</paragraph>\nChecker's reason: {reason}\n{context}"


SYSTEMS = {
    "plan": lambda lang, max_queries=4: prompts.PLANNER.format(lang=prompts.LANG[lang], max_queries=max_queries),
    "screen": lambda lang: prompts.SCREEN.format(lang=prompts.LANG[lang]),
    "summary": lambda lang, key: prompts.SUMMARIZE.format(key=key, lang=prompts.LANG[lang]),
    "compare": lambda lang: prompts.COMPARE.format(lang=prompts.LANG[lang]),
    "synthesis": lambda lang: prompts.SYNTHESIZE.format(lang=prompts.LANG[lang]),
    "check": lambda lang: prompts.CITATION_CHECK.format(lang=prompts.LANG[lang]),
    "report": lambda lang: prompts.REPORT.format(lang=prompts.LANG[lang]),
    "revise": lambda lang: prompts.REVISE.format(lang=prompts.LANG[lang]),
}
