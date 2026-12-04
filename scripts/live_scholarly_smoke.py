"""Manual live smoke test (Day 12 acceptance): public, free, key-less OpenAlex and arXiv.

NOT part of the automated tests (they stay offline). Run by hand:
    cd backend && uv run python ../scripts/live_scholarly_smoke.py result.json

The V.E.C.T.O.R. scholarly adapters and document extractor run unchanged; only the transport
is a urllib client that honours HTTPS_PROXY, because V.E.C.T.O.R.'s WebClient connects
directly and has no proxy support. Set SMOKE_CA_FILE to a CA bundle if the proxy needs one.
The query is a fixed public topic; no user or project data is sent.
"""
import hashlib, json, os, ssl, sys, time, urllib.request, urllib.error
from datetime import UTC, datetime
from urllib.parse import urlsplit
from vector.tools.net import Fetched
from vector.tools.scholarly import ScholarlyBackend, PROVIDERS
from vector.tools.documents import extract_bytes
from vector.tools import ToolError

ALLOWED = {"api.openalex.org", "export.arxiv.org", "arxiv.org"}
CTX = ssl.create_default_context(cafile=os.environ.get("SMOKE_CA_FILE") or None)
UA = "vector-smoke-test/0.1"

class ProxyClient:
    def fetch(self, url, accept=frozenset(), max_bytes=10_000_000, **_):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": ", ".join(accept) or "*/*"})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
                body = r.read(max_bytes + 1)
                ctype = r.headers.get_content_type()
                charset = r.headers.get_content_charset()
                status, final = r.status, r.geturl()
        except urllib.error.HTTPError as e:
            raise ToolError("http_error", f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ToolError("network_error", str(e)[:200]) from e
        return Fetched(url=url, final_url=final, status=status, content_type=ctype, charset=charset,
                       body=body[:max_bytes], truncated=len(body) > max_bytes,
                       retrieved_at=datetime.now(UTC), elapsed_ms=int((time.monotonic()-t0)*1000))

out = {"note": "LIVE public data; transport = sandbox proxy; parsing/extraction = V.E.C.T.O.R. code", "tests": []}
client = ProxyClient()
Q = "graphene anode lithium-ion battery capacity"

def retrieve(url):
    f = client.fetch(url, max_bytes=10_000_000)
    doc = extract_bytes("pdf", f.body) if "pdf" in f.content_type else None
    return f, doc

for prov in ("openalex", "arxiv"):
    rec = {"provider": prov, "base_url": PROVIDERS[prov], "query": Q}
    try:
        rows = ScholarlyBackend(prov, PROVIDERS[prov], client).search(Q, 5)
        rec["searched_at"] = datetime.now(UTC).isoformat()
        rec["results"] = [{k: r[k] for k in ("url","title","authors","published","doi","venue","work_type","provider_id")} for r in rows]
        pick = next((r for r in rows if urlsplit(r["url"]).hostname in ALLOWED), None)
        rec["skipped_hosts_not_allowlisted"] = sorted({urlsplit(r["url"]).hostname for r in rows} - ALLOWED)
        if pick is None and prov == "openalex":
            # the OpenAlex work record itself is a publicly accessible result
            wid = rows[0]["provider_id"].rsplit("/",1)[-1]
            f = client.fetch(f"https://api.openalex.org/works/{wid}", accept=frozenset({"application/json"}))
            rec["retrieved"] = {"kind": "openalex work record (JSON)", "url": f.final_url, "status": f.status,
                                "retrieved_at": f.retrieved_at.isoformat(), "sha256": hashlib.sha256(f.body).hexdigest(),
                                "bytes": len(f.body), "title_matches_search": json.loads(f.body).get("display_name","")[:300] == rows[0]["title"]}
        elif pick:
            url = pick["url"].replace("http://arxiv.org", "https://arxiv.org")
            f, doc = retrieve(url)
            rec["retrieved"] = {"url": url, "final_url": f.final_url, "status": f.status, "content_type": f.content_type,
                                "retrieved_at": f.retrieved_at.isoformat(), "sha256": hashlib.sha256(f.body).hexdigest(),
                                "bytes": len(f.body), "truncated": f.truncated}
            if doc:
                rec["retrieved"]["extraction"] = {"status": doc["status"], "pages": doc["metadata"].get("pages"),
                    "chars": len(doc["text"]), "warnings": doc["warnings"], "first_200": doc["text"][:200],
                    "page_sections": [s.get("page") for s in doc["sections"]][:5]}
    except ToolError as e:
        rec["error"] = {"code": e.code, "message": str(e)}
    out["tests"].append(rec)

# honest errors for unavailable services
for name, url in [("blocked host", "https://api.semanticscholar.org/graph/v1/paper/search?query=x"),
                  ("missing arXiv record", "https://export.arxiv.org/api/query?id_list=0000.00000"),
                  ("404 on openalex", "https://api.openalex.org/works/W0")]:
    try:
        f = client.fetch(url); out["tests"].append({"error_case": name, "status": f.status, "bytes": len(f.body)})
    except ToolError as e:
        out["tests"].append({"error_case": name, "error": {"code": e.code, "message": str(e)[:200]}})
# arXiv answers an invalid query with HTTP 200 and an error entry: the adapter must raise
try:
    rows = ScholarlyBackend("arxiv", PROVIDERS["arxiv"], client).search("(", 1)
    out["tests"].append({"error_case": "arXiv invalid query via adapter", "results": rows})
except ToolError as e:
    out["tests"].append({"error_case": "arXiv invalid query via adapter",
                         "error": {"code": e.code, "message": str(e)[:200]}})
json.dump(out, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
print(json.dumps(out, indent=1, ensure_ascii=False)[:6000])
