"""GitHub App access confined to one repository and issue-only mutations."""
import base64
import http.client
import json
from pathlib import Path
import re
import time
from urllib.parse import quote, urlencode

REPO = "vash909/gin"
REPO_ID = 1450684186
ROOT = "/repos/" + REPO
WEB = "https://github.com/" + REPO
PERMISSIONS = {"issues": "write", "contents": "read", "pull_requests": "read"}


class GinError(Exception):
    """Fixed diagnostic safe for IRC."""


def jwt(app):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    def enc(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")
    now = int(time.time())
    header = enc(b'{"alg":"RS256","typ":"JWT"}')
    payload = enc(json.dumps(dict(iat=now-60, exp=now+480, iss=str(app["id"]))).encode())
    data = header + b"." + payload
    key = serialization.load_pem_private_key(app["pem"].encode(), password=None)
    return (data + b"." + enc(key.sign(data, padding.PKCS1v15(), hashes.SHA256()))).decode()


def request(method, path, token, body=None):
    conn = http.client.HTTPSConnection("api.github.com", timeout=8)
    try:
        headers = {"User-Agent": "Saltmanbot-Gin", "Accept": "application/vnd.github+json",
                   "Content-Type": "application/json", "Authorization": "Bearer " + token}
        conn.request(method, path, None if body is None else json.dumps(body), headers)
        res = conn.getresponse()
        if not 200 <= res.status < 300:
            raise GinError(f"GitHub HTTP {res.status}. Verifica lo stato su Gin.")
        raw = res.read(4_000_001)
        if len(raw) > 4_000_000:
            raise GinError("Risposta GitHub troppo grande.")
        return json.loads(raw) if raw else None
    finally:
        conn.close()


def headline(title, limit):
    title = " ".join(title.split())
    if len(title.encode()) <= limit:
        return title
    prefix = title.encode()[:limit-3].decode(errors="ignore")
    return (prefix.rpartition(" ")[0] or prefix) + "..."


def issue_summary(item):
    state = {"open": "aperta", "closed": "chiusa"}[item["state"]]
    return f"#{item['number']} [{state}] {headline(item['title'], 140)} {WEB}/issues/{item['number']}"


class GitHub:
    def __init__(self, credential):
        self.credential = Path(credential)
        self.token = None
        self.until = 0

    def authenticate(self):
        app = json.loads(self.credential.read_text())
        bearer = jwt(app)
        installation = request("GET", ROOT + "/installation", bearer)
        if (installation["account"]["login"] != "vash909" or
                installation["repository_selection"] != "selected" or
                installation["app_id"] != app["id"]):
            raise GinError("Controlla l’installazione dell’App su Gin.")
        result = request("POST", f"/app/installations/{installation['id']}/access_tokens",
                         bearer, {"repository_ids": [REPO_ID], "permissions": PERMISSIONS})
        token = result["token"]
        info = request("GET", ROOT, token)
        if info["id"] != REPO_ID or info["full_name"] != REPO or not info["has_issues"]:
            raise GinError("Repository o issue non disponibili.")
        self.token, self.until = token, time.monotonic() + 3000

    def api(self, method, suffix, body=None):
        if time.monotonic() >= self.until:
            self.authenticate()
        return request(method, ROOT + suffix, self.token, body)

    def is_public(self):
        info = self.api("GET", "")
        return info["id"] == REPO_ID and info["full_name"] == REPO and info["visibility"] == "public"

    def issue(self, number):
        if type(number) is not int or not 1 <= number <= 999999999:
            raise GinError("Numero issue non valido.")
        data = self.api("GET", f"/issues/{number}")
        if "pull_request" in data or data["number"] != number:
            raise GinError("Operazione riservata alle issue di Gin.")
        return data

    def read(self, action, arg):
        if action == "issue":
            item = self.issue(int(arg.lstrip("#")) if arg.lstrip("#").isdigit() else 0)
            return issue_summary(item)
        if action == "commits":
            data = self.api("GET", "/commits?per_page=3")
            return " | ".join(x["sha"][:7] + " " + x["commit"]["message"].splitlines()[0][:45] for x in data)
        if action == "file":
            if not re.fullmatch(r"[a-zA-Z0-9_./-]{1,140}", arg) or ".." in arg or arg.startswith("/"):
                raise GinError("Specifica un singolo file di Gin.")
            data = self.api("GET", "/contents/" + quote(arg))
            if not isinstance(data, dict) or data.get("encoding") != "base64" or data.get("type") != "file":
                raise GinError("File non disponibile.")
            return base64.b64decode(data["content"]).decode(errors="replace")[:12000]
        if action == "find":
            if not arg:
                raise GinError("Specifica il testo da cercare.")
            if time.monotonic() >= self.until:
                self.authenticate()
            terms = " ".join(re.findall(r"\w+", arg)[:10])
            if not terms:
                raise GinError("Specifica parole da cercare.")
            query = urlencode({"q": "repo:" + REPO + " is:issue " + terms, "per_page": 5})
            data = request("GET", "/search/issues?" + query, self.token)["items"]
        elif action == "list":
            data = self.api("GET", "/issues?state=open&per_page=30")
        elif action == "labels":
            return ", ".join(x["name"] for x in self.api("GET", "/labels?per_page=100"))
        else:
            raise GinError("Operazione sconosciuta.")
        issues = [i for i in data if "pull_request" not in i]
        if len(issues) == 1:
            return issue_summary(issues[0])
        return " | ".join(f"#{i['number']} {headline(i['title'], 45)}" for i in issues[:4]) or "Nessuna issue trovata."

    def write(self, action, number, payload, version):
        # Called only by the one-shot private confirmation path. Never retry writes.
        if action == "create":
            result = self.api("POST", "/issues", payload)
            number = result["number"]
        else:
            current = self.issue(number)
            if current["updated_at"] != version:
                raise GinError("Issue cambiata. Prepara una nuova proposta.")
            if action == "comment":
                result = self.api("POST", f"/issues/{number}/comments", payload)
                return f"Commento aggiunto · {WEB}/issues/{number}#issuecomment-{result['id']}"
            if action not in ("close", "reopen", "edit", "label", "unlabel", "assign", "unassign"):
                raise GinError("Modifica non ammessa.")
            result = self.api("PATCH", f"/issues/{number}", payload)
            for field in ("labels", "assignees"):
                if field in payload:
                    key = "name" if field == "labels" else "login"
                    if set(payload[field]) != {v[key] for v in result[field]}:
                        raise GinError("Modifica non applicata integralmente. Verifica su Gin.")
        return f"OK #{number} · {WEB}/issues/{number}"
