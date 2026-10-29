from openai import OpenAI

from project.models import BASE_URL, API_KEY
from queries import QUERIES
from router import classify

client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
for q in QUERIES:
    d, meta = classify(client, q.text)
    if d is None:
        print(f"{q.id}  gold={q.route:<9} INVALID  {meta['error']}")
        continue
    ev = "ok" if d.evidence in q.text else "NOT IN TEXT"
    mark = "" if d.route == q.route else "  <-- wrong"
    print(f"{q.id}  gold={q.route:<9} got={d.route:<9} "
          f"conf={d.confidence:.2f}  evidence={ev}{mark}")