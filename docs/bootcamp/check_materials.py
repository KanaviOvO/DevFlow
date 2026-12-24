"""Dependency-free editorial verification; does not call an API or rewrite source."""
from pathlib import Path
import json
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def main():
    fails = []
    links = 0
    lessons = sorted(HERE.glob("[0-9][0-9]-*.md"))
    if len(lessons) != 6:
        fails.append("expected six lessons")
    texts = {p: p.read_text(encoding="utf-8") for p in HERE.glob("*.md")}
    # Verify all emitted local relative links point to an actual file or directory.
    for doc, text in texts.items():
        for href in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", text):
            if href.startswith(("http://", "https://", "#")):
                continue
            links += 1
            ref = doc.parent / href.split("#")[0]
            if not ref.exists():
                fails.append(f"{doc.name}: missing {href}")
    qids = re.findall(r"^\- \*\*(Q\d{2})\*\*", texts[HERE / "questions.md"], re.M)
    target = [f"Q{i:02}" for i in range(1, 65)]
    if qids != target:
        fails.append("question IDs are not ordered Q01-Q64")
    ansids = []
    for file in sorted(HERE.glob("answers-*.md")):
        chunks = re.split(r"^### (Q\d{2})　", texts[file], flags=re.M)
        for id_, answer in zip(chunks[1::2], chunks[2::2]):
            ansids.append(id_)
            for tag in ("目的", "合格回答", "核查证据", "答对后深挖", "答偏时追问"):
                if answer.count(f"**{tag}：**") != 1:
                    fails.append(f"{id_}: missing/duplicate {tag}")
    if ansids != target:
        fails.append("answer IDs do not correspond 1:1")
    if texts[HERE / "mock-interviews.md"].count("## A.") != 1 or texts[HERE / "mock-interviews.md"].count("## B.") != 1:
        fails.append("two different mock tracks required")
    # Python examples are stated as source excerpts, not unverified pseudo-code.
    strip = lambda s: "\n".join(x.strip() for x in s.splitlines()).strip()
    pool = [strip(p.read_text(encoding="utf-8-sig")) for before in ("backend/app", "scripts")
            for p in (ROOT / before).rglob("*.py")]
    n = 0
    for lesson in lessons:
        for block in re.findall(r"```python\n(.*?)\n```", texts[lesson], re.S):
            n += 1
            if not any(strip(block) in s for s in pool):
                fails.append(f"{lesson.name}: source excerpt no longer matches checked-in code: {block[:60]}")
    o = json.loads((ROOT / "docs/evidence/offline_results.json").read_text(encoding="utf-8-sig"))
    if o["summary"]["patched"]["rag/false_allow"] != "0/6" or o["summary"]["upstream"]["rag/false_allow"] != "6/6":
        fails.append("refresh narrative against measured false-allow totals")
    for group, baseline in (("target", 3), ("rag", 3), ("review", 4)):
        for arm, expected in (("upstream", baseline), ("patched", 10)):
            nums = [o["summary"][arm][f"{group}/{part}"].split("/") for part in ("dev", "holdout")]
            if sum(int(x[0]) for x in nums) != expected or [int(x[1]) for x in nums] != [6, 4]:
                fails.append(f"{group}/{arm}: refresh measured numerator/denominator")
    receipt = json.loads((ROOT / "docs/evidence/offline-chain.json").read_text(encoding="utf-8-sig"))
    expected = {"result": "PASS", "target_pr": 42, "external_posts": 0,
                "mock_post_calls": 1, "second_confirmation_http": 400, "state": "executed"}
    if any(receipt.get(k) != v for k, v in expected.items()):
        fails.append("refresh HTTP chain exercise against observed result")
    if not (receipt["metrics"]["execution_rounds"] == 2 and receipt["metrics"]["replan_count"] == 1
            and receipt["metrics"]["success_count"] == 5):
        fails.append("refresh workflow rounds and completed-node counts")
    print(f"lessons={len(lessons)} questions={len(qids)} complete_answer_ids={len(ansids)} mock_tracks=2 checked_local_links={links} source_excerpts={n}")
    if fails:
        print("\n".join(fails))
        return 1
    print("PASS: links, lesson excerpts, question/answer structure, report consistency")
    return 0


if __name__ == "__main__":
    sys.exit(main())
