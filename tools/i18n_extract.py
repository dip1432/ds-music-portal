#!/usr/bin/env python3
"""Collect every piece of English UI text into static/locales/en.json.

Sources: src/app.src.js (string and template literals, split at HTML tags) and the user-facing messages in
app/*.py (error messages, notifications). Values that change at run time become {0}, {1}, ...

    python tools/i18n_extract.py          # rewrite static/locales/en.json
    python tools/i18n_extract.py --check  # list keys missing from each translation file

Translations live next to it as static/locales/<code>.json: {"English text": "translation"}.
Missing keys simply show in English.
"""
import ast
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "locales" / "en.json"
TAG = re.compile(r"<[^<>]*>")
CSS_WORDS = {"okbox", "warnbox", "kv", "chip", "mt", "center", "small", "muted", "on", "off", "sm"}
MARK = re.compile(r"\x00(\d+)\x00")
CODEY = re.compile(r"(=>|===|!==|&&|\|\||;\s*$|^\s*[#.\[]?[a-z-]+\s*[{:]|px\b|rgba?\(|var\(--|^[a-z_]+$|^[a-z]+[A-Z]\w*$|"
                   r"^/|https?://|\\[nt]|^\w+\.\w+\(|\bSELECT\b|\bINSERT\b|\bUPDATE\b.*\bSET\b|\bWHERE\b|^[A-Z_]{3,}$)")


def scan_js(src):
    """Yield (kind, value) for JS string literals ('s') and template literals ('t' -> list of parts / expr markers)."""
    i, n = 0, len(src)
    out = []
    prev_sig = ""

    def read_template(i):
        parts, buf, exprs = [], [], 0
        i += 1
        while i < n:
            ch = src[i]
            if ch == "\\":
                buf.append(src[i:i + 2]); i += 2; continue
            if ch == "`":
                parts.append("".join(buf)); return i + 1, parts
            if ch == "$" and i + 1 < n and src[i + 1] == "{":
                parts.append("".join(buf)); buf = []
                j, depth = i + 2, 1
                start = j
                while j < n and depth:
                    c = src[j]
                    if c in "'\"":
                        j = skip_str(j)
                        continue
                    if c == "`":
                        j2, sub = read_template(j)
                        out.append(("t", sub))
                        j = j2
                        continue
                    if c == "{":
                        depth += 1
                    elif c == "}":
                        depth -= 1
                    j += 1
                expr = src[start:j - 1]
                # a short literal choice inside ${} (e.g. ${x ? 'a' : 'b'}) is collected separately as a string
                for m in re.finditer(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"", expr):
                    out.append(("s", m.group(1) if m.group(1) is not None else m.group(2)))
                parts.append(None)  # expression marker
                exprs += 1
                i = j
                continue
            buf.append(ch); i += 1
        return i, parts

    def skip_str(i):
        q = src[i]; i += 1
        while i < n and src[i] != q:
            if src[i] == "\\":
                i += 1
            if src[i] == "\n":
                break
            i += 1
        return i + 1

    while i < n:
        ch = src[i]
        if src.startswith("//", i):
            i = src.find("\n", i); i = n if i < 0 else i; continue
        if src.startswith("/*", i):
            i = src.find("*/", i + 2); i = n if i < 0 else i + 2; continue
        if ch in "'\"":
            j = skip_str(i)
            out.append(("s", src[i + 1:j - 1])); i = j; prev_sig = "x"; continue
        if ch == "`":
            i, parts = read_template(i)
            out.append(("t", parts)); prev_sig = "x"; continue
        if ch == "/" and (prev_sig == "" or prev_sig in "(,=:[!&|?{};+-*%<>~^"):
            j, cls = i + 1, False                 # regex literal
            while j < n and src[j] != "\n":
                c = src[j]
                if c == "\\":
                    j += 2; continue
                if c == "[":
                    cls = True
                elif c == "]":
                    cls = False
                elif c == "/" and not cls:
                    break
                j += 1
            i = j + 1; prev_sig = "x"; continue
        if not ch.isspace():
            prev_sig = ch if not (ch.isalnum() or ch in "_$)]") else "x"
            if ch.isalpha():   # keywords after which a / starts a regex
                m = re.match(r"[A-Za-z_$][\w$]*", src[i:])
                w = m.group(0)
                prev_sig = "(" if w in ("return", "typeof", "case", "in", "of") else "x"
                i += len(w); continue
        i += 1
    return out


def unescape_js(s):
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s).replace("\\'", "'").replace('\\"', '"').replace("\\`", "`")


def chunks_from_text(text):
    """Split a string (with \x00N\x00 markers for run-time values) at HTML tags into UI text chunks."""
    for piece in TAG.split(text):
        piece = html.unescape(unescape_js(piece))
        # a lone placeholder at either end is usually a neighbouring element; keep it only inside text
        piece = re.sub(r"\s+", " ", piece).strip()
        if not piece:
            continue
        idx = {}
        key = MARK.sub(lambda m: "{%d}" % idx.setdefault(m.group(1), len(idx)), piece)
        yield key


def good(k):
    lit = re.sub(r"\{\d\}", "", k)
    if len(re.findall(r"[A-Za-z]", lit)) < 2 or len(k) > 500:
        return False
    if CODEY.search(lit) or "{" in lit or "}" in lit or "${" in k:
        return False
    if re.fullmatch(r"[a-z0-9_\-]+", lit.strip()):   # ids, keys, css classes
        return False
    if re.fullmatch(r"[\w-]+( [\w-]+)*", lit.strip()) and lit.strip().islower() and " " not in lit.strip() and len(lit) < 25:
        return False
    if k.count("{") > 4:
        return False
    st = lit.strip()
    if st[:1] in "#.[" or '="' in k or "='" in k or re.search(r"\w,\w", st) and " " not in st:
        return False
    if re.fullmatch(r"[a-z0-9 _-]+", st) and "-" in st:          # css class lists
        return False
    if re.fullmatch(r"(\S+ )*(okbox|warnbox|kv|chip|mt|center)( \S+)*", st) and all(w in CSS_WORDS for w in st.split()):
        return False
    if re.fullmatch(r"(ok|sm|btn|pri|ghost|on|off|tbl|card|row|f|muted|small|split|grid|g\d)( \S+)*", st):
        return False
    return True


def from_js(path):
    keys = set()
    for kind, v in scan_js(path.read_text(encoding="utf-8")):
        if kind == "s":
            text = v
        else:
            text, m = "", 0
            for p in v:
                if p is None:
                    text += f"\x00{m}\x00"; m += 1
                else:
                    text += p
        for k in chunks_from_text(text):
            if good(k):
                keys.add(k)
    return keys


def from_py(path):
    keys = set()
    tree = ast.parse(path.read_text(encoding="utf-8"))
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)) and node.body and \
                isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
            doc_nodes.add(id(node.body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text, m = "", 0
            for v in node.values:
                if isinstance(v, ast.Constant):
                    text += str(v.value)
                else:
                    text += f"\x00{m}\x00"; m += 1
                for vv in ast.walk(v):
                    if isinstance(vv, ast.Constant):
                        doc_nodes.add(id(vv))
            cands = [text]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
            cands = [node.value]
        else:
            continue
        for text in cands:
            if "\n" in text.strip() or not re.match(r"^\s*[\x00A-Z]", text):
                continue
            for k in chunks_from_text(text):
                if good(k) and " " in k:
                    keys.add(k)
    return keys


def main():
    keys = from_js(ROOT / "src" / "app.src.js")
    for p in ("main.py", "validation.py", "matcher.py", "emails.py"):
        keys |= from_py(ROOT / "app" / p)
    data = {"@note": "English source text. Add a language by copying this file to <code>.json and translating the values."}
    data.update({k: k for k in sorted(keys, key=str.lower)})
    if "--check" in sys.argv:
        for f in sorted(OUT.parent.glob("*.json")):
            if f.name == "en.json":
                continue
            have = json.loads(f.read_text(encoding="utf-8"))
            miss = [k for k in keys if k not in have]
            print(f"{f.name}: {len(have) - 1} translated, {len(miss)} missing")
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(keys)} strings")


if __name__ == "__main__":
    main()
