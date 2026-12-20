"""Explicit operator commands over the worker's existing per-conversation Markdown."""
from collections import Counter
import hashlib
import re

ACTIONS = {"remember", "forget", "memory", "recall"}
OPERATOR_ACTIONS = ACTIONS | {"search"}
CATEGORIES = {"diary", "person", "feedback", "project", "reference"}


def help_text(prefix):
    return (f"{prefix}remember [categoria:] testo · {prefix}memory [pagina] · "
            f"{prefix}recall parola o ID · {prefix}forget ID · "
            "Categorie: person, feedback, project, reference (default), diary. "
            f"{prefix}search domanda · Per la guida: {prefix}memory help")


def entries(root):
    paths = sorted(root.glob("memory-*.md"))
    paths += sorted(root.glob("????-??-??.md"))
    paths += sorted((root / "archive").glob("????-??-??.md"))
    counts = Counter()
    for path in paths:
        for i, line in enumerate(path.read_text().splitlines()):
            if not line.strip():
                continue
            # Preserve IDs across edits to other lines and diary archival.
            key = path.name + "\0" + line
            counts[key] += 1
            ident = hashlib.sha256(f"{key}\0{counts[key]}".encode()).hexdigest()[:10]
            yield ident, path, i, line


def chunks(text):
    while text:
        part = text.encode()[:245].decode(errors="ignore")
        yield part
        text = text[len(part):]


def execute(memory, event, prefix, save):
    action = event["kind"]
    args = " ".join(event["args"].split())
    if action == "remember":
        label, sep, body = args.partition(":")
        if not sep or label.lower() not in CATEGORIES:
            label, body = "reference", args
        body = body.strip()
        if not body or len(body) > 500:
            return f"Usa {prefix}remember [categoria:] testo (1–500 caratteri)."
        path = memory.record(dict(category=label.lower(), note=body), event["sender"])
        ident = [k for k, p, _, _ in entries(memory.root) if p == path][-1]
        save(memory.file, dict(memory.data, refresh_memory=True))
        return f"Nota salvata · {ident} · {label.lower()}"
    if action == "forget":
        if not re.fullmatch("[0-9a-fA-F]{10}", args):
            return f"Usa {prefix}forget ID con un ID di {prefix}memory."
        matches = [row for row in entries(memory.root) if row[0] == args.lower()]
        if len(matches) != 1:
            return "ID inesistente o ambiguo. Nessuna modifica."
        ident, path, i, _ = matches[0]
        lines = path.read_text().splitlines(keepends=True)
        del lines[i]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(lines))
        tmp.replace(path)
        # Do not resume a thread which may still contain the deleted note.
        save(memory.file, {})
        return f"Nota {ident} eliminata. Al prossimo messaggio inizierà una nuova sessione."
    if action == "memory" and args.lower() in ("help", "aiuto"):
        return help_text(prefix)
    query = ""
    if action == "recall":
        query, _, page = args.rpartition(" --page ")
        if not query:
            query, page = args, ""
        if not query:
            return f"Usa {prefix}recall parola o ID [--page N]."
    else:
        page = args
    if page and not re.fullmatch(r"[1-9][0-9]{0,5}", page):
        return help_text(prefix)
    n = int(page or "1")
    rows = list(entries(memory.root))
    if query:
        rows = [r for r in rows if query.lower() == r[0] or query.casefold() in r[3].casefold()]
        pages = [f"{k} {part}" for k, _, _, line in rows for part in chunks(line)]
    else:
        previews = [f"{k} {p.stem.removeprefix('memory-')} {line.encode()[:62].decode(errors='ignore')}"
                    for k, p, _, line in rows]
        pages = [" | ".join(previews[i:i+3]) for i in range(0, len(previews), 3)]
    if not pages:
        return "Nessuna nota trovata."
    if n > len(pages):
        return f"Pagina inesistente. Pagine disponibili: {len(pages)}."
    more = f" · --page {n+1}" if query and n < len(pages) else ""
    return f"[{n}/{len(pages)}] {pages[n-1]}{more}"
