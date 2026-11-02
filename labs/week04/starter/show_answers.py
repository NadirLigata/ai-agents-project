import json

rows = [json.loads(l) for l in open("artifacts/traces.jsonl", encoding="utf-8")]
rows = [r for r in rows if r["week"] == 4][-10:]
for r in rows:
    print(r["case_id"], "|", r["outcome"], "|", (r["output"] or "")[:350].replace("\n", " "))
    print()