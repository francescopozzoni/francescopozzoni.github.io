#!/usr/bin/env python3
"""Compila il sito: note da SilverBullet, pagine e aspetto dal repository.

Regole:
  - site/pages contiene Home (index.md), 404 e indici; una pagina con
    `collection: <tag>` e' l'indice di un raccoglitore: blog.md -> /blog/
  - una nota va nel raccoglitore se ha quel tag e `status: published`
  - lo slug nasce dal nome della nota: /blog/<slug>
"""
import datetime
import html
import json
import os
import posixpath
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote

import yaml
from PIL import Image, ImageOps

SPACE = Path(os.environ.get("SPACE", "/space")).resolve()
SITE = Path(os.environ.get("SITE", "/site")).resolve()
OUT = Path(os.environ.get("OUT", "/docs")).resolve()
LANG = os.environ.get("SITE_LANG", "en")
MAX_SIZE = int(os.environ.get("IMAGE_MAX_SIZE", "1600"))
QUALITY = int(os.environ.get("IMAGE_QUALITY", "80"))
MARKER = ".nojekyll"                                    # dice anche a GitHub di non usare Jekyll

errors, warnings = [], []


# --- Pagine -----------------------------------------------------------------

class Page:
    def __init__(self, name, meta, tags, text, is_site):
        self.name = name                                # es. Notes/About this site
        self.dir = posixpath.dirname(name)
        self.base = posixpath.basename(name)
        self.text = text
        self.tags = tags
        self.is_site = is_site
        self.root = SITE / "pages" if is_site else SPACE
        self.label = f"site/pages/{name}.md" if is_site else name
        self.title = str(meta.get("title") or self.base)
        self.date = parse_date(self.label, "date", meta.get("date"))
        self.updated = parse_date(self.label, "updated", meta.get("updated"))
        self.collection = str(meta.get("collection") or "") if is_site else ""
        self.slug = slugify(self.base)
        self.file = self.url = ""

    def place(self, collections):
        """Decide file e indirizzo. Restituisce False se la pagina non va sul sito."""
        if self.is_site:
            if self.base == "index":
                self.file, self.url = "index.html", "/"
            elif self.collection:
                self.file, self.url = f"{self.slug}/index.html", f"/{self.slug}/"
            else:
                self.file, self.url = f"{self.slug}.html", f"/{self.slug}"
            return True
        found = [collections[tag] for tag in self.tags if tag in collections]
        if not found:
            return False
        if not self.slug:
            errors.append(f"{self.label}: impossibile ricavare uno slug dal nome")
        if len(found) > 1:
            warnings.append(f"{self.label}: ha piu' raccoglitori, l'indirizzo usa {found[0].slug}")
        base = f"{found[0].slug}/{self.slug}"
        self.file, self.url = f"{base}.html", f"/{base}"
        return True

    @property
    def folder(self):
        """Cartella di output degli allegati, con la stessa regola delle note."""
        return self.file.removesuffix(".html") + "_data/"


def slugify(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse_date(name, key, value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        errors.append(f"{name}: `{key}` non valida: {value}")
        return None


def split_frontmatter(name, text):
    match = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not match:
        return {}, text
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as err:
        # Fatale solo se la pagina sembra destinata al sito
        target = errors if re.search(r"status:\s*published", match.group(1)) else warnings
        target.append(f"{name}: frontmatter non valido: {str(err).splitlines()[0]}")
        return {}, text
    return (meta if isinstance(meta, dict) else {}), text[match.end():]


def read_page(path, name, is_site):
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    meta, body = split_frontmatter(name, text)
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+", tags)
    return meta, Page(name, meta, [str(tag).lstrip("#") for tag in tags], body, is_site)


def load_site():
    """Pagine del repository e raccoglitori che dichiarano."""
    site, collections = {}, {}
    for path in sorted((SITE / "pages").glob("*.md")):
        page = read_page(path, path.stem, True)[1]
        page.place({})
        site[page.name] = page
        if page.collection in collections:
            errors.append(f"raccoglitore `{page.collection}` definito due volte: "
                          f"{collections[page.collection].label} e {page.label}")
        elif page.collection:
            collections[page.collection] = page
    if "index" not in site:
        errors.append("site/pages/index.md non trovata")
    return site, collections


def load_notes(collections):
    """Note pubblicate, piu' i nomi di tutte le altre per riconoscere i link."""
    notes, all_names = {}, set()
    for root, dirs, files in os.walk(SPACE):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for file in sorted(files):
            if not file.endswith(".md"):
                continue
            path = Path(root, file)
            name = path.relative_to(SPACE).as_posix()[:-3]
            all_names.add(name)
            if name.startswith("Library/"):
                continue
            meta, page = read_page(path, name, False)
            if meta.get("status") == "published" and page.place(collections):
                notes[name] = page
    if not all_names:
        errors.append(f"nessuna nota trovata in {SPACE}: controlla SPACE_DIR")
    return notes, all_names


# --- Sintassi SilverBullet --------------------------------------------------

def outside_code(text, transform):
    """Applica transform al testo che non sta in blocchi o frammenti di codice."""
    out, buffer, fence = [], [], None

    def flush():
        parts = re.split(r"((?<!`)(`+)(?!`).+?(?<!`)\2(?!`))", "".join(buffer), flags=re.S)
        # split restituisce testo, codice, delimitatore, testo, ...
        for i in range(0, len(parts), 3):
            out.append(transform(parts[i]))
            if i + 1 < len(parts):
                out.append(parts[i + 1])
        buffer.clear()

    for line in text.splitlines(keepends=True):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if fence:
            out.append(line)
            if mark and mark.group(1).startswith(fence) and not line.strip(" \t\n" + fence[0]):
                fence = None
        elif mark:
            flush()
            fence = mark.group(1)
            out.append(line)
        else:
            buffer.append(line)
    flush()
    return "".join(out)


def replace_expressions(text, handler):
    """Sostituisce ${...}, tenendo conto di graffe annidate e di [[...]]."""
    out, pos = [], 0
    while (start := text.find("${", pos)) >= 0:
        i, depth = start + 2, 1
        while i < len(text) and depth:
            if text.startswith("[[", i):
                end = text.find("]]", i)
                i = len(text) if end < 0 else end + 2
                continue
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        if depth:
            break
        out += [text[pos:start], handler(text[start + 2:i - 1])]
        pos = i
    return "".join(out) + text[pos:]


def page_list(pages):
    items = "".join(
        f'<li><a href="{html.escape(p.url)}">{html.escape(p.title)}</a>'
        + (f' <div class="timestamp">{p.date.isoformat()}</div>' if p.date else "") + "</li>\n"
        for p in pages)
    return f'\n\n<div class="latest-posts">\n<ul>\n{items}</ul>\n</div>\n\n'


def prepare(page, notes, collections):
    def listing(match):
        tag, limit = match.group(1), match.group(2)
        if tag not in collections:
            errors.append(f"{page.label}: raccoglitore inesistente: {tag}")
            return ""
        chosen = sorted((p for p in notes.values() if tag in p.tags), key=lambda p: p.title.casefold())
        # Prima le note con data, dalla piu' recente; poi le altre in ordine alfabetico
        chosen.sort(key=lambda p: p.date or datetime.date.min, reverse=True)
        return page_list(chosen[:int(limit)] if limit else chosen)

    def expression(code):
        warnings.append(f"{page.label}: espressione ignorata: ${{{' '.join(code.split())[:60]}}}")
        return ""

    def wikilink(match):
        bang, target, alias = match.group(1), match.group(2).strip().lstrip("^"), match.group(3)
        label = (alias or "").strip()
        if not label and not bang:
            label = posixpath.basename(re.split(r"[#@]", target)[0])
        label = re.sub(r"([\\\[\]*_`<])", r"\\\1", label)
        return f"{bang}[{label}](sb:{quote(target, safe='/#')})"

    if page.is_site:
        pattern = r"\{\{\s*list:\s*([\w/-]+)\s*(?:,\s*limit:\s*(\d+)\s*)?\}\}"
        text = outside_code(page.text, lambda t: re.sub(pattern, listing, t))
    else:
        # Prima dei link, perche' le espressioni contengono anch'esse [[ ]]
        text = outside_code(page.text, lambda t: replace_expressions(t, expression))
    return outside_code(text, lambda t: re.sub(r"(!?)\[\[([^\]|\\]+)(?:\\?\|([^\]]*))?\]\]", wikilink, t))


# --- Allegati ---------------------------------------------------------------

class Assets:
    def __init__(self, stage):
        self.stage = stage
        self.done = {}
        self.used = set()
        self.before = self.after = self.images = 0

    def add(self, page, source):
        """Copia o comprime un allegato accanto alla pagina. Restituisce (url, dimensioni)."""
        key = (page.file, source)
        if key not in self.done:
            suffix = source.suffix.lower()
            compress = suffix in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
            if compress:
                with Image.open(source) as probe:
                    compress = not getattr(probe, "is_animated", False)
            target = self.unique(page, source.stem, ".webp" if compress else suffix)
            output = self.stage / target
            output.parent.mkdir(parents=True, exist_ok=True)
            size = None
            if compress:
                size = self.compress(source, output, lossless=suffix in (".png", ".bmp"))
            else:
                shutil.copyfile(source, output)
            self.done[key] = ("/" + quote(target), size)
        return self.done[key]

    def unique(self, page, stem, suffix):
        stem, n = slugify(stem) or "file", 1
        while True:
            target = f"{page.folder}{stem}{'' if n == 1 else f'-{n}'}{suffix}"
            if target not in self.used:
                self.used.add(target)
                return target
            n += 1

    def compress(self, source, output, lossless):
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "RGBA"):
                alpha = "transparency" in image.info or image.mode in ("LA", "PA")
                image = image.convert("RGBA" if alpha else "RGB")
            image.thumbnail((MAX_SIZE, MAX_SIZE), Image.Resampling.LANCZOS)
            # exif e xmp vuoti: niente posizione GPS o dati del telefono sul sito
            options = {"method": 6, "exif": b"", "xmp": b""}
            image.save(output, "WEBP", quality=QUALITY, **options)
            if lossless:
                # Per gli screenshot il formato senza perdita spesso pesa meno
                other = output.with_name(output.name + ".tmp")
                image.save(other, "WEBP", lossless=True, **options)
                if other.stat().st_size <= output.stat().st_size:
                    other.replace(output)
                else:
                    other.unlink()
            self.images += 1
            self.before += source.stat().st_size
            self.after += output.stat().st_size
            return image.size


# --- Link -------------------------------------------------------------------

class Linker:
    def __init__(self, page, site, notes, all_names, assets):
        self.page, self.site, self.notes = page, site, notes
        self.all_names, self.assets = all_names, assets

    def walk(self, node):
        if isinstance(node, list):
            out = []
            for item in node:
                result = self.walk(item)
                if isinstance(item, dict) and isinstance(result, list):
                    out.extend(result)
                else:
                    out.append(result)
            return out
        if isinstance(node, dict):
            node = {key: self.walk(value) for key, value in node.items()}
            if node.get("t") in ("Link", "Image"):
                return self.link(node)
        return node

    def link(self, node):
        attr, content, (url, title) = node["c"]
        is_image = node["t"] == "Image"
        root, base, in_site = self.page.root, self.page.dir, self.page.is_site
        if url.startswith("sb:"):                       # [[link]]: sempre verso una nota
            root, base, in_site, url = SPACE, "", False, url[3:]
        elif not url or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:|//|#", url):
            return node
        elif url.startswith("/"):
            if in_site:                                 # nel repository e' gia' un indirizzo del sito
                return node
            base = ""
        target, _, fragment = url.partition("#")
        target = posixpath.normpath(posixpath.join(base, unquote(target).lstrip("/")))
        where = f"{self.page.label}: "

        source = (root / target).resolve()
        if not source.is_relative_to(root):
            errors.append(where + f"link fuori dalla cartella: {url}")
            return content
        name = target.removesuffix(".md")
        linked = self.site.get(name) if in_site else self.notes.get(self.find_note(name))
        if linked or (not in_site and self.find_note(name)):
            if is_image:
                warnings.append(where + f"pagina incorporata ignorata: {name}")
                return []
            if not linked:
                warnings.append(where + f"link rimosso, nota non pubblicata: {name}")
                return content
            anchor = "#" + quote(slugify(unquote(fragment))) if fragment else ""
            return {"t": "Link", "c": [attr, content, [linked.url + anchor, title]]}

        if source.is_file() and source.suffix != ".md":
            asset_url, size = self.assets.add(self.page, source)
            if is_image and size:
                attr = [attr[0], attr[1], attr[2] + [["width", str(size[0])], ["height", str(size[1])], ["loading", "lazy"]]]
            return {"t": node["t"], "c": [attr, content, [asset_url, title]]}
        (errors if is_image else warnings).append(where + f"destinazione inesistente: {target}")
        return content

    def find_note(self, name):
        if name in self.all_names:
            return name
        # Link brevi: basta il nome, se non e' ambiguo
        found = [n for n in self.all_names if n.endswith("/" + name)]
        return found[0] if len(found) == 1 else None


def is_para_image(block):
    return block["t"] == "Para" and len(block["c"]) == 1 and block["c"][0]["t"] == "Image"


def add_figures(blocks):
    """Un'immagine da sola in un paragrafo diventa una figura con didascalia."""
    out = []
    for block in blocks:
        if is_para_image(block):
            alt = block["c"][0]["c"][1]
            caption = [{"t": "Plain", "c": alt}] if alt else []
            block = {"t": "Figure", "c": [["", [], []], [None, caption], [{"t": "Plain", "c": block["c"]}]]}
        out.append(block)
    return out


def add_boxes(blocks):
    """Una sezione per riquadro, come nel sito originale."""
    levels = [b["c"][0] for b in blocks if b["t"] == "Header"]
    boxes = [[]]
    for block in blocks:
        if block["t"] == "Header" and block["c"][0] == min(levels) and boxes[-1]:
            boxes.append([])
        boxes[-1].append(block)
    return [{"t": "Div", "c": [["", ["outline-2"], []], box]} for box in boxes if box]


# --- Compilazione -----------------------------------------------------------

def pandoc(source, *args):
    return subprocess.run(["pandoc", *args], input=source, text=True, encoding="utf-8",
                          capture_output=True, check=True).stdout


def render(page, site, notes, collections, all_names, assets, template):
    ast = json.loads(pandoc(prepare(page, notes, collections), "-f", "gfm", "-t", "json"))
    blocks = Linker(page, site, notes, all_names, assets).walk(ast["blocks"])
    ast["blocks"] = add_boxes(add_figures(blocks))
    body = pandoc(json.dumps(ast), "-f", "json", "-t", "html5", "--shift-heading-level-by=1",
                  "--no-highlight", "--wrap=none")
    menu = [("/", "HOME")] + [(c.url, c.title.upper()) for c in
                              sorted(collections.values(), key=lambda c: c.title.casefold())]
    nav = " &nbsp; ".join(f'<a href="{html.escape(u)}">{html.escape(t)}</a>' for u, t in menu)
    dates = ""
    if page.date:
        dates = f'<div class="created-on">Created on: <span class="created-date">{page.date}</span></div>'
    if page.updated:
        dates += f'<div class="modified-on">Last updated on: <span class="updated-date">{page.updated}</span></div>'
    return template.substitute(
        lang=html.escape(LANG), title=html.escape(page.title), nav=nav, dates=dates,
        year=datetime.date.today().year, body=body)


def redirect(url):
    url = html.escape(url)
    return (f'<!DOCTYPE html>\n<html lang="{html.escape(LANG)}">\n<head>\n<meta charset="utf-8">\n<title>Redirect</title>\n'
            f'<link rel="canonical" href="{url}">\n<meta http-equiv="refresh" content="0; url={url}">\n</head>\n'
            f'<body><a href="{url}">{url}</a></body>\n</html>\n')


def publish(stage):
    """Sostituisce tutto il contenuto di OUT, che e' interamente generato."""
    for item in OUT.iterdir():
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    shutil.copytree(stage, OUT, dirs_exist_ok=True, copy_function=shutil.copyfile)


def main():
    if any(OUT.iterdir()) and not (OUT / MARKER).exists():
        errors.append("docs/ contiene file non generati da questo script: svuotala prima della prima build")
    site, collections = load_site()
    notes, all_names = load_notes(collections)
    pages = [*site.values(), *notes.values()]
    # /blog.html era l'indirizzo dell'indice nel vecchio sito
    redirects = {f"{c.slug}.html": c.url for c in collections.values()}
    seen = {file: "reindirizzamento" for file in redirects}
    for page in pages:
        if page.file in seen:
            errors.append(f"stesso indirizzo {page.url}: {seen[page.file]} e {page.label}")
        seen[page.file] = page.label

    if not errors:
        template = string.Template((SITE / "template.html").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copytree(SITE / "static", stage, dirs_exist_ok=True)
            (stage / MARKER).touch()
            assets = Assets(stage)
            contents = {p.file: render(p, site, notes, collections, all_names, assets, template) for p in pages}
            contents.update({file: redirect(url) for file, url in redirects.items()})
            for file, content in contents.items():
                target = stage / file
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            if not errors:
                publish(stage)

    for page in sorted(pages, key=lambda p: p.url):
        print(f"  {page.url:45} {page.label}")
    for message in warnings:
        print("ATTENZIONE", message)
    if errors:
        for message in errors:
            print("ERRORE", message, file=sys.stderr)
        print("Build interrotta: docs/ non e' stata modificata.", file=sys.stderr)
        return 1
    print(f"Fatto: {len(pages)} pagine, {assets.images} immagini "
          f"({assets.before / 1e6:.1f} MB -> {assets.after / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
