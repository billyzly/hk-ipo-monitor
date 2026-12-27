"""Locate HKEX reports, bound transfers and freeze each input before parsing."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from gem_archive import ARCHIVES
from pathlib import Path
from urllib.parse import urljoin, urlsplit

BASE = "https://www2.hkexnews.hk/-/media/HKEXnews/Homepage/New-Listings/New-Listing-Information/New-Listing-Report/"
INDEX = "https://www2.hkexnews.hk/New-Listings/New-Listing-Information/"
LIMIT = 64 * 1024 * 1024


def digest(path):
    with path.open("rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Reports(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.page, self.year, self.urls = page, None, {}

    def handle_data(self, text):
        m = re.search(r"(?:新上市報告|new listing report).*?(20\d\d)", text, re.I)
        if m:
            self.year = m[1]

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        url = urljoin(self.page, dict(attrs).get("href") or "")
        p = urlsplit(url)
        if p.scheme != "https" or p.hostname not in {"www2.hkexnews.hk", "www.hkexnews.hk"}:
            return
        path = p.path.lower()
        if not path.endswith(".xlsx"):
            return
        year = re.search(r"20\d\d", path.rsplit("/", 1)[-1])
        y = year[0] if year else self.year
        self.year = None
        if not y:
            return
        if "/gem/" in path:
            lang = "tc"
        elif "/main/" in path:
            lang = "Eng" if self.page.endswith("=en") else "Chi"
        else:
            return
        self.urls.setdefault(y + lang, url)


def download(url, target, limit=LIMIT, prefix=None):
    """Never replace a target with partial bytes or a failed response."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        tmp = Path(work) / "body"
        cmd = ["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
               "--connect-timeout", "10", "--max-time", "55", "--retry", "2",
               "--retry-max-time", "75", "--max-filesize", str(limit), "-o", str(tmp), url]
        if prefix:
            cmd[1:1] = ['--range', f'0-{prefix-1}']
        result = subprocess.run(cmd, capture_output=True, timeout=140)
        if result.returncode:
            msg = result.stderr.decode(errors="replace")[-300:].strip()
            raise OSError(f"curl {result.returncode} (limit {limit} bytes): {msg}")
        if not tmp.exists() or not 0 < tmp.stat().st_size <= limit:
            raise OSError(f"empty response or size exceeds {limit} bytes")
        tmp.replace(target)


class Collector:
    def __init__(self, out, cache, offline, limit=LIMIT, batch=None):
        self.raw = out / "raw"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.cache, self.offline, self.limit = cache, offline, limit
        self.sources, self.notes, self.links = {}, [], {}
        self.batch = batch if batch is not None else {}
        self.previous = {}
        if offline and (cache / "index.json").is_file():
            try:
                self.previous = json.loads((cache / "index.json").read_text(encoding="utf-8"))
                if not isinstance(self.previous, dict) or not all(isinstance(v, dict) for v in self.previous.values()):
                    raise ValueError("invalid snapshot index")
            except (OSError, ValueError) as e:
                self.previous = None
                self.notes.append(str(e))
        if not offline:
            for key, page in [("index-zh", "Main-Board?sc_lang=zh-hk"),
                              ("index-en", "Main-Board?sc_lang=en")]:
                try:
                    doc = self.get(key, INDEX + page)
                    parser = Reports(INDEX + page)
                    parser.feed(doc.read_text(encoding="utf-8", errors="replace"))
                    for ident, link in parser.urls.items():
                        if (key == "index-en") == ident.endswith("Eng"):
                            self.links[ident] = link
                except (OSError, subprocess.SubprocessError, ValueError) as e:
                    self.notes.append(f"{key}: {e}")

    def board(self, year, lang):
        key = str(year) + lang
        fallback = BASE + (f"GEM/tc_newlistings{year}.xlsx" if lang == "tc"
                           else f"Main/NLR{year}_{lang}.xlsx")
        url = self.links.get(key)
        archive = ARCHIVES.get(str(year)) if lang == "tc" else None
        if archive and not url:
            # Keep working XLSX feeds when the discovery page itself is missing.
            archived = str(year)+"Chi" in self.links
            if self.offline and (self.cache/key).is_file():
                with (self.cache/key).open("rb") as file:
                    archived = file.read(2) != b"PK"
            if archived:
                self.notes.append(f"{key}: check annual statistics for a zero count")
                return self.get(key, archive["url"])
        if not self.offline and not url:
            self.notes.append(f"{key}: using fallback URL")
        try:
            return self.get(key, url or fallback)
        except (OSError, subprocess.SubprocessError) as e:
            if archive and not self.offline and "404" in str(e):
                self.notes.append(f"{key}: workbook unavailable, check annual statistics")
                return self.get(key, archive["url"])
            if self.offline or not url or url == fallback:
                raise
            self.notes.append(f"{key} {url}: {e}, retrying fallback")
            return self.get(key, fallback)

    def get(self, key, url, live=False):
        offline = self.offline and not live
        previous = {} if live else self.previous
        reusable = offline or not key.startswith(("tencent-", "east-"))
        path = self.raw / key
        if previous is None:
            raise ValueError("unreadable snapshot index")
        if reusable and key in self.batch:
            original, item = self.batch[key]
            shutil.copyfile(original, path)
            if digest(path) != item["sha256"]:
                raise ValueError(f"{key}: changed during backfill")
            self.sources[key] = dict(item)
            return path
        prev = previous.get(key, {})
        if previous and not prev:
            raise ValueError(f"{key} missing from snapshot index")
        if offline:
            src = self.cache / key
            if src.stat().st_size > self.limit:
                raise OSError(f"{key} exceeds {self.limit} bytes")
            shutil.copyfile(src, path)
            url = prev.get("url", url)
        else:
            if key.startswith("hkex-main-"):
                download(url, path, self.limit, prefix=4*1024**2)
            else:
                download(url, path, self.limit)
        sha = digest(path)
        item = dict(url=url, sha256=sha, size=path.stat().st_size,
                    retrieved_at=prev.get("retrieved_at") if offline
                    else datetime.now(timezone.utc).isoformat(),
                    published_at=prev.get("published_at"), version=sha,
                    origin="offline" if offline else "live")
        if prev and sha != prev.get("sha256"):
            raise ValueError(f"{key} snapshot checksum mismatch")
        self.sources[key] = item
        if key.startswith("hkex-main-"):
            self.sources[key]["capture"] = "quotation_section"
        if reusable:
            self.batch[key] = path, dict(self.sources[key])
        return path
