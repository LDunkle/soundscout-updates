#!/usr/bin/env python3
"""Gathers announced release dates from Wikipedia into one small public file, comebacks.json.

Run once a day. The file holds only: artist, Apple Music artist ID, title, date, how exact the date is,
and the Wikipedia page it came from. Nothing about any person. The app downloads the whole file and
matches the artists someone follows on their own device.

Sources (text under CC BY-SA 4.0, credited in the app): English Wikipedia's "List of <year> albums" and
"<year> in South Korean music", and, for the K-pop artists those yearly pages and Wikipedia's K-pop categories name, each artist's own
English and Korean articles and English discography article. Apple artist IDs come from Wikidata (property P2850, CC0); K-pop artists
without one are matched by exact name plus Apple's K-Pop genre, and left out when that isn't certain.
Rows that don't read cleanly are skipped. A run that fails or shrinks sharply leaves the last file alone.

Python 3 standard library only.  Usage: build.py [folder for comebacks.json and matches.json]
"""
import datetime, html, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

UA = "SoundScoutDates/1.0 (release date collector)"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
TODAY = datetime.date.today()


def get(url, tries=5):
    """One request at a time, waiting as long as the site asks when it says to slow down."""
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
                time.sleep(0.5)
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 503) and attempt + 1 < tries:
                wait = e.headers.get("Retry-After") or ""
                time.sleep((int(wait) if wait.isdigit() else 20 * (attempt + 1)) + 1)
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt + 1 == tries: raise
            time.sleep(5 * (attempt + 1))


def wiki(host, **p):
    p.update(format="json", formatversion="2", maxlag="5")
    # A busy server answers with an error in place of the page (maxlag, rate limit): wait and ask again.
    for wait in (5, 15, 30, 60, 120, None):
        d = get(f"https://{host}/w/api.php?" + urllib.parse.urlencode(p))
        if "error" not in d: return d
        print(f"{host} said {d['error'].get('code')}" + (f", waiting {wait} s" if wait else ""), file=sys.stderr)
        if wait is None: raise RuntimeError(f"{host}: {d['error'].get('code')}")
        time.sleep(wait)


def wikitext(title):
    """A page's text, or None when there is no such page (next year's K-pop page appears late)."""
    pages = wiki("en.wikipedia.org", action="query", prop="revisions", rvprop="content", rvslots="main", titles=title, redirects="1")["query"]["pages"]
    return None if pages[0].get("missing") else pages[0]["revisions"][0]["slots"]["main"]["content"]


# ---------- reading the tables

def strip_refs(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<ref[^>]*/>", "", s)
    return re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)


def plain(s):
    """A cell's words: no templates, links, quotes or tags."""
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("'''", "").replace("''", "")
    return html.unescape(re.sub(r"\s+", " ", s)).strip()


def cell_body(c):
    """Drops what comes before a cell's own text (rowspan, style)."""
    m = re.match(r"^((?:[^|\[\{]*=[^|\[\{]*))\|(?!\|)(.*)$", c, flags=re.S)
    return (m.group(1), m.group(2).strip()) if m else ("", c.strip())


def rows_of(table):
    """Each row as a list of (is a heading cell, attributes, text)."""
    out = []
    for raw in re.split(r"\n\|-[^\n]*", table):
        cells = []
        for line in raw.split("\n"):
            if line.startswith(("{|", "|}", "|+")): continue
            if line.startswith(("!", "|")):
                head = line[0] == "!"
                for part in re.split(r"\|\||!!", line[1:]):
                    attrs, body = cell_body(part)
                    cells.append([head, attrs, body])
            elif cells and line.strip():
                cells[-1][2] += "\n" + line
        if cells: out.append(cells)
    return out


def read_page(title, text, year):
    """Every row that reads cleanly: (artist, article or None, title or None, date, precision)."""
    found, skipped = [], 0
    text = strip_refs(text)
    parts = re.split(r"\n(=+)\s*(.*?)\s*=+\s*(?=\n)", "\n" + text)
    heading = ""
    chunks = [("", parts[0])] + [(parts[i + 1], parts[i + 2]) for i in range(1, len(parts) - 2, 3)]
    for heading, body in chunks:
        low = heading.lower()
        month = MONTHS.index(low) + 1 if low in MONTHS else None
        undated = "tba" in low or "unscheduled" in low
        if not month and not undated: continue
        for table in re.findall(r"\{\|.*?\n\|\}", body, flags=re.S):
            cols, day, left = None, None, 0
            for cells in rows_of(table):
                names = [plain(c[2]).lower() for c in cells]
                if all(c[0] for c in cells) and any(n.startswith("artist") for n in names):
                    cols = names
                    continue
                if not cols or any("colspan" in c[1] for c in cells): continue
                has_date = any("date" in n for n in cols)
                want = len(cols)
                if has_date and len(cells) == want:
                    span = re.search(r'rowspan="?(\d+)', cells[0][1])
                    left = int(span.group(1)) if span else 1
                    words = plain(cells[0][2])
                    num = re.search(r"\b(\d{1,2})\b", words)
                    day = int(num.group(1)) if num and 1 <= int(num.group(1)) <= 31 else None
                    named = [m for m in MONTHS if m in words.lower()]
                    if named and MONTHS.index(named[0]) + 1 != month: day, left = None, 0  # a date from another month: not clean
                    cells = cells[1:]
                elif has_date and len(cells) == want - 1 and left > 0:
                    pass
                elif not has_date and len(cells) == want:
                    pass
                else:
                    skipped += 1
                    continue
                if has_date: left -= 1
                data = [n for n in cols if "date" not in n]
                try:
                    artist_cell = cells[next(i for i, n in enumerate(data) if n.startswith("artist"))][2]
                    title_cell = cells[next(i for i, n in enumerate(data) if n.startswith("album"))][2]
                except StopIteration:
                    skipped += 1
                    continue
                links = re.findall(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]", artist_cell)
                artist = plain(artist_cell)
                # One artist, named by nothing but its own link (or plain words with no link at all).
                outside = plain(re.sub(r"\[\[.*?\]\]", "", artist_cell))
                if not artist or len(links) > 1 or (links and outside) or re.search(r"\b(and|with|featuring|feat\.|x)\b|[,&/]", artist if not links else ""):
                    skipped += 1
                    continue
                name = plain(title_cell)
                if "{{tba" in title_cell.lower() or name.lower() in ("", "tba", "tbd", "untitled"): name = None
                if undated:
                    date, precision = datetime.date(year, 12, 31), "year"
                elif day:
                    try: date, precision = datetime.date(year, month, day), "day"
                    except ValueError:
                        skipped += 1
                        continue
                else:
                    skipped += 1
                    continue
                found.append({"artist": artist, "article": links[0].strip().replace("_", " ") if links else None,
                              "title": name, "date": date, "precision": precision, "page": title,
                              "kpop": "South Korean" in title})
    return found, skipped


# ---------- K-pop artists' own pages

def texts(host, titles, extra=None):
    """Many pages' text, fifty titles a call. Returns {asked title: (final title, text)}; missing pages are left out."""
    out = {}
    for i in range(0, len(titles), 50):
        batch, more = titles[i:i + 50], {}
        while True:
            q = wiki(host, action="query", prop="revisions", rvprop="content", rvslots="main", titles="|".join(batch), redirects="1", **more)
            back = {}
            for step in q["query"].get("normalized", []) + q["query"].get("redirects", []): back[step["from"]] = step["to"]
            def final(t):
                seen = set()
                while t in back and t not in seen: seen.add(t); t = back[t]
                return t
            pages = {p["title"]: p for p in q["query"].get("pages", [])}
            for t in batch:
                p = pages.get(final(t))
                if p and not p.get("missing") and p.get("revisions"): out[t] = (p["title"], p["revisions"][0]["slots"]["main"]["content"])
            if "continue" not in q: break
            more = q["continue"]
    return out


def korean_titles(titles):
    """English article -> its Korean article's title."""
    out = {}
    for i in range(0, len(titles), 50):
        more = {}
        while True:
            q = wiki("en.wikipedia.org", action="query", prop="langlinks", lllang="ko", lllimit="max", titles="|".join(titles[i:i + 50]), redirects="1", **more)
            back = {}
            for step in q["query"].get("normalized", []) + q["query"].get("redirects", []): back.setdefault(step["to"], []).append(step["from"])
            for p in q["query"].get("pages", []):
                for l in p.get("langlinks", []):
                    names, todo = {p["title"]}, [p["title"]]
                    while todo:
                        for f in back.get(todo.pop(), []):
                            if f not in names: names.add(f); todo.append(f)
                    for n in names: out[n] = l["title"]
            if "continue" not in q: break
            more = q["continue"]
    return out


KO_DAY = re.compile(r"(20\d\d)년\]*\s*\[*(\d{1,2})월\s*(\d{1,2})일")
KO_MONTH = re.compile(r"(20\d\d)년\]*\s*\[*(\d{1,2})월(?!\s*\d{1,2}일)")
KO_YES = re.compile(r"음반|앨범|디스코그래피|싱글|미니|정규|EP|발매")
KO_NO = re.compile(r"콘서트|공연|투어|방송|출연|수상|영화|드라마|예능|광고|팬미팅|라디오|뮤직비디오|행사|일본|중국|해외")
EN_DATE = re.compile(r"\b(" + "|".join(m.capitalize() for m in MONTHS) + r")\s+(\d{1,2}),\s+(20\d\d)\b")
EN_MONTH = re.compile(r"\bin\s+(" + "|".join(m.capitalize() for m in MONTHS) + r")\s+(20\d\d)\b")
EN_KIND = re.compile(r"\b(album|EP|extended play|mini[- ]album|single album)\b", re.I)
EN_AHEAD = re.compile(r"\b(will|would|upcoming|forthcoming|set to|scheduled|slated|is to be|to be released|announced)\b", re.I)


def month_end(year, month):
    return (datetime.date(year + month // 12, month % 12 + 1, 1) - datetime.timedelta(days=1))


def ahead(d, precision="day"):
    # A month with no day counts only while the whole month is still to come: this month's may be out already.
    return d >= TODAY if precision == "day" else d.replace(day=1) > TODAY


CATEGORIES = ["K-pop music groups", "South Korean boy bands", "South Korean girl groups", "K-pop singers",
              "South Korean female idols", "South Korean male idols"]


def category_members():
    """K-pop artists' articles, from Wikipedia's own categories: {article: name}."""
    out = {}
    for c in CATEGORIES:
        more = {}
        while True:
            q = wiki("en.wikipedia.org", action="query", list="categorymembers", cmtitle="Category:" + c, cmnamespace="0", cmlimit="max", **more)
            for m in q["query"]["categorymembers"]: out[m["title"]] = re.sub(r" \(.*\)$", "", m["title"])
            if "continue" not in q: break
            more = q["continue"]
    return out


def read_korean(text):
    """Dates still to come in a Korean artist article's own list of records: (title, date, precision)."""
    out, heads = [], []
    lines = strip_refs(text).split("\n")
    for n, line in enumerate(lines):
        h = re.match(r"^(=+)\s*(.*?)\s*=+\s*$", line)
        if h:
            heads = heads[:len(h.group(1)) - 2] + [h.group(2)]
            continue
        if line.startswith(";"): heads = heads[:3] + [line]  # a list's own small heading (a country, a kind)
        where = " ".join(heads)
        if not KO_YES.search(where) or KO_NO.search(where): continue
        m, precision = KO_DAY.search(line), "day"
        if not m: m, precision = KO_MONTH.search(line), "month"
        if not m: continue
        try:
            date = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if precision == "day" else month_end(int(m.group(1)), int(m.group(2)))
        except ValueError: continue
        if not ahead(date, precision) or len(KO_DAY.findall(line)) + len(KO_MONTH.findall(line)) != 1: continue
        titles = re.findall(r"《([^》]+)》", line)
        if len(titles) != 1 and "발매일" in line:
            # A table: the record's name in bold on the lines just above its release day.
            for back in range(n - 1, max(n - 4, -1), -1):
                bold = re.findall(r"'''(.+?)'''", lines[back])
                if len(bold) == 1: titles = bold; break
                if lines[back].startswith("|-"): break
        if len(titles) != 1: continue
        name = plain(titles[0])
        if name: out.append((name, date, precision))
    return out


def read_english(text):
    """Dates still to come in an English artist or discography article: (title, date, precision)."""
    out, heads = [], []
    text = strip_refs(text)
    lines = text.split("\n")
    for n, line in enumerate(lines):
        h = re.match(r"^(=+)\s*(.*?)\s*=+\s*$", line)
        if h:
            heads = heads[:len(h.group(1)) - 2] + [h.group(2)]
            continue
        where = " ".join(heads).lower()
        # A discography table: "* Released: January 27, 2027" under the row that names the record.
        m = re.search(r"Release[sd]?:\s*", line)
        d = EN_DATE.search(line[m.end():m.end() + 40]) if m else None
        if d and not re.search(r"tour|concert|film|television|award|video", where):
            try: date = datetime.date(int(d.group(3)), MONTHS.index(d.group(1).lower()) + 1, int(d.group(2)))
            except ValueError: continue
            if not ahead(date): continue
            for back in range(n - 1, max(n - 7, -1), -1):
                named = re.findall(r"''(?!')(.+?)''", lines[back])
                if lines[back].startswith(("!", "|")) and len(named) == 1:
                    if plain(named[0]): out.append((plain(named[0]), date, "day"))
                    break
                if lines[back].startswith("|-"): break
            continue
        if line.startswith(("|", "!", "*", "{", "=", "[[File", "[[Category")): continue
        # Prose: one sentence that names exactly one record in italics, says what it is and that it's still to come.
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", line):
            if not EN_KIND.search(sentence) or not EN_AHEAD.search(sentence): continue
            named = [t for t in re.findall(r"''(?!')(.+?)''", re.sub(r"'''", "", sentence)) if plain(t)]
            days, months = EN_DATE.findall(sentence), EN_MONTH.findall(sentence)
            if len(named) != 1 or len(days) + len(months) != 1: continue
            try:
                if days: date, precision = datetime.date(int(days[0][2]), MONTHS.index(days[0][0].lower()) + 1, int(days[0][1])), "day"
                else: date, precision = month_end(int(months[0][1]), MONTHS.index(months[0][0].lower()) + 1), "month"
            except ValueError: continue
            if ahead(date, precision): out.append((plain(named[0]), date, precision))
    return out


def kpop_pages(artists):
    """Reads each K-pop artist's own articles. artists: {English article: shown name}."""
    rows, names = [], sorted(artists)
    en = texts("en.wikipedia.org", names)
    disco = texts("en.wikipedia.org", [n + " discography" for n in names] + [re.sub(r" \(.*\)$", "", n) + " discography" for n in names if " (" in n])
    ko_of = korean_titles(names)
    ko = texts("ko.wikipedia.org", sorted(set(ko_of.values())))
    for a in names:
        found = []
        if a in en: found += [(t, d, p, en[a][0]) for t, d, p in read_english(en[a][1])]
        for key in (a + " discography", re.sub(r" \(.*\)$", "", a) + " discography"):
            # A discography title that only leads back to the artist's own article was read already.
            if key in disco and disco[key][0] != en.get(a, ("",))[0]:
                found += [(t, d, p, disco[key][0]) for t, d, p in read_english(disco[key][1])]
        k = ko_of.get(a)
        if k in ko: found += [(t, d, p, "ko:" + ko[k][0]) for t, d, p in read_korean(ko[k][1])]
        for t, d, p, page in found:
            rows.append({"artist": artists[a], "article": a, "title": t, "date": d, "precision": p, "page": page, "kpop": True})
    print(f"K-pop artists' own pages: {len(names)} artists, {len(rows)} dates still to come", file=sys.stderr)
    return rows


# ---------- who they are on Apple Music

def apple_ids_from_wikidata(articles):
    """Wikipedia article -> Apple Music artist ID, where Wikidata has exactly one (P2850)."""
    item = {}
    for i in range(0, len(articles), 50):
        batch = articles[i:i + 50]
        q = wiki("en.wikipedia.org", action="query", prop="pageprops", ppprop="wikibase_item|disambiguation", titles="|".join(batch), redirects="1")["query"]
        back = {}
        for step in q.get("normalized", []) + q.get("redirects", []): back.setdefault(step["to"], []).append(step["from"])
        def origins(t):
            out, todo = {t}, [t]
            while todo:
                for f in back.get(todo.pop(), []):
                    if f not in out: out.add(f); todo.append(f)
            return out
        for p in q.get("pages", []):
            props = p.get("pageprops") or {}
            if "disambiguation" in props or "wikibase_item" not in props: continue
            for t in origins(p["title"]): item[t] = props["wikibase_item"]
    ids, qids = {}, sorted(set(item.values()))
    for i in range(0, len(qids), 50):
        ents = wiki("www.wikidata.org", action="wbgetentities", ids="|".join(qids[i:i + 50]), props="claims")["entities"]
        for q, e in ents.items():
            vals = {c["mainsnak"]["datavalue"]["value"] for c in e.get("claims", {}).get("P2850", [])
                    if c.get("rank") != "deprecated" and c["mainsnak"].get("datavalue")}
            if len(vals) == 1 and next(iter(vals)).isdigit(): ids[q] = int(next(iter(vals)))
    return {a: ids.get(item.get(a)) for a in articles}


def apple_id_by_name(name):
    """A K-pop artist with no ID in Wikidata: exactly one artist of that exact name on Apple, filed under K-Pop."""
    d = get("https://itunes.apple.com/search?" + urllib.parse.urlencode({"term": name, "entity": "musicArtist", "limit": 25, "country": "us"}))
    time.sleep(3)  # Apple's search allows about twenty a minute
    same = [r for r in d.get("results", []) if r.get("artistName", "").casefold() == name.casefold()]
    return same[0]["artistId"] if len(same) == 1 and same[0].get("primaryGenreName") == "K-Pop" else None


# ---------- the run

def main(folder):
    out_path, cache_path = os.path.join(folder, "comebacks.json"), os.path.join(folder, "matches.json")
    cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    rows, kpop = [], {}
    for year in (TODAY.year - 1, TODAY.year, TODAY.year + 1):
        titles = [f"List of {year} albums", f"List of {year} albums (January–June)", f"List of {year} albums (July–December)", f"{year} in South Korean music"]
        for title in titles:
            text = wikitext(title)
            if text is None: continue
            if year < TODAY.year and "South Korean" not in title: continue
            found, skipped = read_page(title, text, year)
            print(f"{title}: {len(found)} rows read, {skipped} skipped", file=sys.stderr)
            # Everyone the yearly K-pop pages name gets their own pages read too.
            for r in found:
                if r["kpop"] and r["article"]: kpop.setdefault(r["article"], r["artist"])
            rows += found
    for article, name in category_members().items(): kpop.setdefault(article, name)
    rows += kpop_pages(kpop)
    # Still to come, or a day that passed within the last week.
    rows = [r for r in rows if r["date"] >= TODAY - datetime.timedelta(days=7)]

    def stale(key):
        hit = cache.get(key)
        return hit is None or (hit["id"] is None and (TODAY - datetime.date.fromisoformat(hit["checked"])).days >= 14)

    need = sorted({r["article"] for r in rows if r["article"] and stale("wiki:" + r["article"])})
    for article, found in apple_ids_from_wikidata(need).items():
        cache["wiki:" + article] = {"id": found, "checked": TODAY.isoformat()}
    for r in rows:
        r["id"] = cache.get("wiki:" + r["article"], {}).get("id") if r["article"] else None
    for name in sorted({r["artist"] for r in rows if r["id"] is None and r["kpop"]}):
        if stale("name:" + name):
            try: cache["name:" + name] = {"id": apple_id_by_name(name), "checked": TODAY.isoformat()}
            except Exception as e: print(f"name search failed for {name}: {e}", file=sys.stderr); break
    for r in rows:
        if r["id"] is None and r["kpop"]: r["id"] = cache.get("name:" + r["artist"], {}).get("id")

    items, seen = [], set()
    def squash(t): return re.sub(r"\W+", "", (t or "").casefold())
    exact = {(r["id"], r["date"].year, r["date"].month) for r in rows if r["precision"] == "day"}
    # Exact days first, so a looser date for the same record never stands beside one.
    for r in sorted(rows, key=lambda r: (r["precision"] != "day", r["date"], r["artist"].casefold(), r["title"] or "")):
        if r["id"] is None: continue
        if r["precision"] == "month" and (r["id"], r["date"].year, r["date"].month) in exact: continue
        key = (r["id"], r["date"]) if r["precision"] == "day" else (r["id"], squash(r["title"]), r["date"])
        if key in seen or (r["id"], squash(r["title"])) in seen: continue
        seen.add(key)
        if r["title"]: seen.add((r["id"], squash(r["title"])))
        items.append({"artist": r["artist"], "artistID": r["id"], "title": r["title"], "date": r["date"].isoformat(),
                      "precision": r["precision"], "page": r["page"]})
    items.sort(key=lambda i: (i["date"], i["artist"].casefold(), i["title"] or ""))
    print(f"{len(rows)} current rows, {len(items)} matched to an Apple artist", file=sys.stderr)

    old = json.load(open(out_path)) if os.path.exists(out_path) else None
    if old and len(old.get("items", [])) >= 20 and len(items) < len(old["items"]) / 2:
        sys.exit(f"Only {len(items)} dates where there were {len(old['items'])}: keeping the last file.")
    json.dump(cache, open(cache_path, "w"), ensure_ascii=False, indent=0, sort_keys=True)
    week_old = old is None or (TODAY - datetime.date.fromisoformat(old.get("updated", "2000-01-01"))).days >= 7
    if old is None or old.get("items") != items or week_old:
        doc = {"updated": TODAY.isoformat(), "source": "English Wikipedia (text under CC BY-SA 4.0) and Wikidata (CC0)", "items": items}
        json.dump(doc, open(out_path, "w"), ensure_ascii=False, indent=0)
        print("comebacks.json written", file=sys.stderr)
    else:
        print("no change", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
