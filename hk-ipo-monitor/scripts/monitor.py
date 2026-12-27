"""Prepare public-source evidence for an HK IPO Monitor issue. Python 3.10+."""
import argparse
import csv
import json
import re
import subprocess
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException
from pathlib import Path
from xml.etree import ElementTree as ET

from contextlib import closing
from uuid import uuid4

from check import check
from sources import Collector, LIMIT
from status import CODES, outcome
from workbooks import SchemaError, carry, clean, read_board, table
import storage
import allotments
import league
import gem_archive
import history
import research
import aftermarket
import pipeline
import profiles

HSI = ("https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
       "product-data/pub/indexes/metadata/v2?data=valueHistoryPub&language=zh-cn&indexCodes=01044.00")
TZ = timezone(timedelta(hours=8))
ALIASES = json.loads((Path(__file__).resolve().parents[1]/"references/aliases.json").read_text(encoding="utf-8"))


def month(d, shift=0):
    y, m = divmod(d.year * 12 + d.month - 1 + shift, 12)
    return date(y, m + 1, 1)


def last(d):
    return month(d, 1) - timedelta(days=1)


def classify(name, issue, s, gem=False):
    if "轉往主板" in issue or "轉板" in issue:
        return "transfer"
    if "介紹" in issue:
        return "introduction"
    if "併購" in issue or "SPAC" in issue.upper():
        return "de-spac"
    if re.search(r"\bDRS?\b|預托證券|第二上市|-\s*S(?:W|B)?\s*$", name, re.I):
        return "secondary/dr"
    if (gem and any(x in issue for x in ("發售", "配售", "認購"))) or (not gem and re.match(r"^\d", issue)):
        return "ipo"
    return "review"


def prices(payload, end):
    block = payload["data"][0]
    if block["indexCode"] != "01044.00":
        raise ValueError("Unexpected HSI series")
    pts = {}
    for x in block["valueHistory"]:
        d = date.fromisoformat(x["date"])
        if month(end, -12) <= d <= end:
            v = float(x["close"])
            if not 0 < v < 10000 or d in pts:
                raise ValueError(f"Bad HSAHP point {d}")
            pts[d] = v
    def closing(offset):
        subset = [d for d in pts if month(d) == month(end, offset)]
        if not subset:
            raise ValueError(f"No HSAHP close for {month(end, offset)}")
        return max(subset)
    now, prev, year = [closing(i) for i in (0, -1, -12)]
    ytd = [d for d in pts if d.year == end.year]
    hi, lo = max(ytd, key=pts.get), min(ytd, key=pts.get)
    v = pts[now]
    out = {"as_of": str(now), "close": v, "a_premium": v/100-1, "h_discount": 1-100/v}
    for label, d in (("mom", prev), ("yoy", year), ("high", hi), ("low", lo)):
        out[label] = {"date": str(d), "close": pts[d], "points": v-pts[d],
                      "change": v/pts[d]-1, "discount_pp": (100/pts[d]-100/v)*100}
    return out, [[str(d), pts[d]] for d in sorted(pts) if d >= year]


def dump(path, header, rows):
    def safe(x):
        return "'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows([safe(x) for x in row] for row in rows)


CORRECTIONS = json.loads((Path(__file__).resolve().parents[1]/"references/corrections.json").read_text())
PARSE_ERRORS = (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError,
                DecimalException, zipfile.BadZipFile, ET.ParseError)


def sponsor_names(raw, english, day, code):
    names = [s.strip() for s in raw.replace("有限公司 海通", "有限公司/海通").split("/") if s.strip()]
    evidence = ""
    for rule in CORRECTIONS:
        if (str(day), code) != (rule["date"], rule["code"]):
            continue
        marker = rule["requires_english"]
        if marker in english and marker not in raw and ALIASES.get(rule["add"]) not in {ALIASES.get(n, n) for n in names}:
            names.append(rule["add"])
            evidence = rule["source"]
    return names, evidence


def run(end, cache, out, offline=False, prior=None, db_path=None, limit=LIMIT, batch=None, offers=None, market=None, track=None, profile=None):
    out.mkdir(parents=True, exist_ok=True)
    if (out/"manifest.json").exists() or (out/"raw").exists():
        raise ValueError("choose a new output directory")
    with closing(storage.connect(db_path or out/".hkipo"/"monitor.sqlite3")) as db:
        return collect(end, cache, out, offline, prior, db, limit, batch, offers, market, track, profile)


def collect(end, cache, out, offline, prior, db, limit, batch, offers, market, track, profile):
    start, ytd = month(end, -23), date(end.year, 1, 1)
    problems, seats, deals, excluded = [], [], [], []
    blocked, failed_years = set(), set()

    def problem(status, source, message, year=None):
        problems.append(dict(status=status, source=source, message=str(message)))
        if year is not None:
            blocked.add(year)
            if CODES[status] >= 3:
                failed_years.add(year)

    if end != last(end) or end > datetime.now(TZ).date():
        problem("PARTIAL", "calendar", "Month still open")
    if prior:
        try:
            storage.import_terms(db, prior)
        except PARSE_ERRORS + (OSError,) as e:
            problem("VALIDATION_FAILED", "prior", e, end.year)
    units = storage.terms(db)
    fetch = Collector(out, cache, offline, limit, batch)
    sources = fetch.sources
    for y in range(start.year, end.year + 1):
        boards = {}
        for lang in ("Chi", "Eng", "tc"):
            key = str(y) + lang
            try:
                path = fetch.board(y, lang)
                info = sources[key]
                archive = gem_archive.ARCHIVES.get(str(y), {})
                if lang == "tc" and info["url"] == archive.get("url"):
                    boards[lang] = gem_archive.read_empty_year(path, y, info)
                else:
                    boards[lang] = read_board(path, lang == "tc", start, end, y, info)
                through = info.get("data_through")
                if not through or (y == end.year and through < str(end) and info.get("kind") != "hkex_year_end_zero"):
                    problem("PARTIAL", key, f"confirm coverage through {end}, header as of {through}", y)
                if not boards[lang] and lang == "Chi":
                    problem("PARTIAL", key, "confirm empty main board window", y)
            except (OSError, subprocess.SubprocessError) as e:
                problem("SOURCE_FAILED", key, e, y)
            except SchemaError as e:
                problem("SCHEMA_CHANGED", key, e, y)
            except PARSE_ERRORS as e:
                problem("VALIDATION_FAILED", key, e, y)
        if "Chi" in boards and "Eng" in boards and boards["Chi"].keys() != boards["Eng"].keys():
            problem("VALIDATION_FAILED", str(y), "main board language keys differ", y)
        for lang in ("Chi", "tc"):
            gem = lang == "tc"
            key = str(y) + lang
            for (day, code), (i, row) in boards.get(lang, {}).items():
                ref = f"{day} {code}"
                raw, name = row["sponsor"], row["name"]
                typ = classify(name, row["method" if gem else "amount"], raw, gem)
                if typ == "transfer" and raw == "不適用":
                    excluded.append([str(day), code, "transfer without sponsor"])
                    continue
                if typ in ("review", "transfer") or raw in ("", "不適用"):
                    problem("PARTIAL", ref, "confirm listing method or sponsor", y)
                    excluded.append([str(day), code, "review required"])
                    continue
                en_i, en = (None, {}) if gem else boards.get("Eng", {}).get((day, code), (None, {}))
                english = en.get("sponsor", "")
                names, extra = sponsor_names(raw, english, day, code)
                if en and len(names) != len(english.split("/")):
                    problem("PARTIAL", ref, "sponsor count disagreement")
                if not names:
                    problem("VALIDATION_FAILED", ref, "no sponsor", y)
                    continue
                px, n, url = None, None, ""
                if typ == "ipo":
                    try:
                        px = Decimal(row["price"]).quantize(Decimal("0.000001"))
                        if not px.is_finite() or px <= 0 or (en and px != Decimal(en["price"]).quantize(Decimal("0.000001"))):
                            raise ValueError("invalid or inconsistent price")
                    except (DecimalException, ValueError) as e:
                        problem("VALIDATION_FAILED", ref, f"price: {e}", y)
                        px = None
                    n, url = units.get((day, code, px), (None, ""))
                loc = sources[key]["url"]
                labels = set()
                for filed in names:
                    label = ALIASES.get(filed, filed)
                    if filed not in ALIASES:
                        problem("PARTIAL", ref, f"check new sponsor {filed}")
                    if label in labels:
                        problem("PARTIAL", ref, f"duplicate sponsor {label}")
                        continue
                    labels.add(label)
                    seats.append([str(day), code, label, filed, typ, loc, sources[key]["columns"]["sponsor"]+str(i),
                                  sources[str(y)+"Eng"]["url"] if en else "",
                                  sources[str(y)+"Eng"]["columns"]["sponsor"]+str(en_i) if en else "", english, extra])
                deals.append([str(day), code, name, "GEM" if gem else "Main", typ, px, n,
                              px*n if n else None, url, loc, i, row.get("accountant", "")])
    duplicates = {k for k, count in Counter(tuple(r[:2]) for r in deals).items() if count > 1}
    if duplicates:
        problem("VALIDATION_FAILED", "boards", f"duplicate listings: {sorted(duplicates)}", end.year)
        deals = [r for r in deals if tuple(r[:2]) not in duplicates]
        seats = [r for r in seats if tuple(r[:2]) not in duplicates]
    reused = storage.provenance(db, deals)
    evidence = []
    metrics = offers.get("metrics") if offers else None
    # Older-year gaps invalidate rolling ranks but do not prevent current-year
    # PDF diagnostics. A failed run never promotes evidence to reusable facts.
    if offers and end.year not in failed_years:
        evidence = allotments.extract(deals, end, fetch, **offers)
        for entry in evidence:
            if entry["status"] == "FAILED":
                problem("PARTIAL", entry["code"], entry["reason"])
    allotments.write_review(out, evidence)
    if metrics is not None:
        research.write(out,metrics,dump)
        for r in metrics:
            if r["status"]!="RECONCILED" or r.get("name_status"):
                problem("PARTIAL",r["code"],r["reason"] or "verify cornerstone investor names")
    for day, code, _, _, typ, _, n, *_ in deals:
        if typ == "ipo" and not n and day >= str(ytd):
            problem("PARTIAL", f"{day} {code}", "verify offer units before greenshoe")
    ah, series = None, []
    try:
        ah, series = prices(json.loads(fetch.get("hsahp", HSI).read_bytes()), end)
        if (end-date.fromisoformat(ah["as_of"])).days > 4:
            problem("PARTIAL", "hsahp", "confirm last session")
    except (OSError, subprocess.SubprocessError) + PARSE_ERRORS as e:
        problem("PARTIAL", "hsahp", e)
    spans = [str(start), str(month(end, -11)), str(ytd)]
    counts = [Counter(s[2] for s in seats if s[0] >= d) for d in spans]
    ranked = sorted(counts[0], key=lambda k: (-counts[0][k], -counts[1][k], -counts[2][k], k))
    if not any(r[0] >= str(month(end)) for r in deals):
        problem("PARTIAL", "listings", "confirm no new listings this month")
    ranking = [[1+sum(n > counts[0][k] for n in counts[0].values()), k, *[c[k] for c in counts]] for k in ranked]
    dump(out/"sponsor_rank_all_mandates.csv", ["rank","sponsor","m24","m12","ytd"], ranking)
    dump(out/"sponsors.csv", ["date","code","sponsor","filed_name","type","cn_url","cn_cell","en_url","en_cell","english_list","extra"], sorted(seats))
    dump(out/"listings.csv", ["date","code","issuer","board","type","price","units","hkd","allotment_url","source","row","accountant"], sorted(deals))
    dump(out/"excluded.csv", ["date","code","reason"], excluded)
    dump(out/"hsahp.csv", ["date","close"], series)
    dump(out/"review.csv", ["date","code","price","units","allotment_url","status"],
         [[r[0],r[1],r[5],None,None,"REVIEW_REQUIRED"] for r in sorted(deals) if r[4]=="ipo" and not r[6]])
    stats = {}
    for label, begin in (("month", month(end)), ("ytd", ytd)):
        v = [r for r in deals if r[0] >= str(begin) and r[4] == "ipo"]
        complete = end.year not in blocked and bool(v) and all(r[6] for r in v)
        stats[label] = dict(core=len(v), missing=sum(not r[6] for r in v),
                            verified_subtotal_hkd=str(sum(r[7] for r in v if r[6])) if any(r[6] for r in v) else None,
                            hkd=str(sum(r[7] for r in v)) if complete else None)
    sponsor_blocked = end.year in blocked or bool(failed_years) or any(
        "sponsor" in p["message"] and p["source"].startswith(str(end.year)) for p in problems)
    tables, coverage = league.calculate(out, str(end), sponsor_blocked)
    for name, rows in tables.items():
        dump(out/(name+".csv"), league.SCHEMAS[name], rows)
    if market:
        performance = aftermarket.collect(out,fetch,end,metrics,**market)
        flag = aftermarket.severity(performance)
        if flag:
            problem(flag,"aftermarket",f"see market_issues.csv and coverage: {performance}")
    if track:
        tracker = pipeline.collect(out,fetch,end=end,**track)
        flag = pipeline.severity(tracker)
        if flag:
            problem(flag,"pipeline",f"see pipeline_issues.csv: {tracker['issues']}")
    if profile:
        breakdown = profiles.collect(out,fetch,end,metrics,end.year in blocked,**profile)
        flag = profiles.severity(breakdown)
        if flag:
            problem(flag,"profiles",f"see profile_issues.csv and sector_status: {breakdown['issues']}")
    state = outcome(problems)
    meta = dict(version="2.7", reused_terms=reused, league=coverage, sponsor_blocked=sponsor_blocked,
                extraction=dict(Counter(r["status"] for r in evidence)), run_id=uuid4().hex, as_of=str(end), run_at=datetime.now(TZ).isoformat(),
                status=state, exit_code=CODES[state], periods=spans, stats=stats, hsahp=ah,
                companies=[sum(r[0]>=d for r in deals) for d in spans], seats=[sum(c.values()) for c in counts],
                issues=[p["source"]+": "+p["message"] for p in problems], problems=problems,
                sources=sources, notes=fetch.notes, unconfirmed_years=sorted(blocked))
    if profile:
        meta["profiles"] = breakdown
    if track:
        meta["pipeline"] = tracker
    if market:
        meta["aftermarket"] = performance
    if metrics is not None:
        meta.update(research_scope=offers["scope"],research=research.coverage(metrics))
    if meta["exit_code"] < 3 or evidence:
        try:
            check(out, meta, quiet=True)
        except PARSE_ERRORS + (OSError, csv.Error) as e:
            problem("VALIDATION_FAILED", "outputs", e)
            meta.update(status="VALIDATION_FAILED", exit_code=4)
            meta["issues"].append(f"outputs: {e}")
    storage.save(db, meta, fetch.raw, deals, seats, series, evidence)
    for path, data in [(fetch.raw/"index.json", sources), (out/"manifest.json", meta)]:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(end, meta["status"], "run", meta["run_id"], "items to check:", len(problems))
    return meta


def parse_month(text):
    return datetime.strptime(text, "%Y-%m").date()


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.exit(1, f"Invalid arguments: {message}\n")

    parser = Parser(description=__doc__)
    parser.add_argument("action", nargs="?", default="update",
                        choices=["init","update","backfill","import-excel","import-csv","amend-csv","restore","pit","diff","snapshots","workbook"])
    parser.add_argument("--month", type=parse_month)
    parser.add_argument("--from", dest="begin", type=parse_month)
    parser.add_argument("--to", type=parse_month)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cache", type=Path, help="Input snapshot for --offline")
    parser.add_argument("--db", type=Path, default=Path(".hkipo/monitor.sqlite3"))
    parser.add_argument("--prior", type=Path, help="Optional reviewed XLSX or CSV")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--base-run")
    parser.add_argument("--known-at", help="Observation cutoff with explicit time zone (pit only)")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--month-end-only", action="store_true")
    parser.add_argument("--max-bytes", type=int, default=LIMIT)
    parser.add_argument("--research", choices=["month","ytd"],help="Extract demand, valuation and cornerstone terms")
    parser.add_argument("--prospectuses", type=Path,help="Optional folder with index.csv and CODE.pdf")
    parser.add_argument("--allotments", choices=["month","ytd"], help="Resolve missing offer sizes")
    parser.add_argument("--documents", type=Path, help="Directory of CODE-HKEXID_c.pdf files")
    parser.add_argument("--fetch-pdfs", action="store_true", help="Allow live PDF lookup with cached board reports")
    parser.add_argument("--ocr", default="auto", help="auto, off or Tesseract language codes")
    parser.add_argument("--aftermarket",metavar="month|recent|ytd|YYYY-MM-DD",
                        help="Track the first 20 traded sessions of core IPOs since the selected start")
    parser.add_argument("--fetch-quotes",action="store_true",help="Allow live prices with offline board reports")
    parser.add_argument("--pipeline",metavar="month|recent|ytd|YYYY-MM",
                        help="Collect application documents, monthly queue and CSRC notices")
    parser.add_argument("--fetch-pipeline",action="store_true",help="Fetch pipeline inputs with offline board reports")
    parser.add_argument("--profiles",choices=["month","ytd"],help="Classify core IPOs and rank issuer advisers")
    parser.add_argument("--sector-review",type=Path,help="Reviewed sector CSV for a single update")
    parser.add_argument("--fetch-profiles",action="store_true",help="Allow live prospectus search with cached boards")
    parser.add_argument("--history",action="append",type=Path,help="Earlier sealed evidence folder for workbook trends")
    args = parser.parse_args(argv)
    if args.action=="workbook":
        if not args.file or not args.file.is_dir() or not args.out:
            parser.error("workbook needs --file RUN_FOLDER --out NEW.xlsx")
        if any(getattr(args,k)!=parser.get_default(k) for k in vars(args)
               if k not in ("action","file","out","history")):
            parser.error("workbook only accepts --file, --history and --out")
        import report_book
        return report_book.export(args.file,args.out,args.history or [])
    if args.history:
        parser.error("--history requires workbook")
    if args.profiles and args.action not in ("update","backfill"):
        parser.error("--profiles requires update or backfill")
    if args.fetch_profiles and not (args.profiles and args.offline and not args.prospectuses):
        parser.error("--fetch-profiles requires --offline --profiles without --prospectuses")
    if args.sector_review and not (args.profiles and args.action=="update" and args.sector_review.is_file()):
        parser.error("--sector-review requires update --profiles and a reviewed file")
    if args.pipeline is not None and (not args.pipeline or args.action not in ("update","backfill")):
        parser.error("--pipeline requires update or backfill and a scope")
    if args.fetch_pipeline and not (args.pipeline and args.offline):
        parser.error("--fetch-pipeline requires --pipeline and --offline")
    if args.aftermarket is not None and (not args.aftermarket or args.action not in ("update","backfill")):
        parser.error("--aftermarket requires update or backfill and a scope")
    if args.fetch_quotes and not (args.aftermarket and args.offline):
        parser.error("--fetch-quotes requires --offline and --aftermarket")
    if args.research:
        if args.action not in ("update","backfill") or (args.allotments and args.allotments!=args.research):
            parser.error("research requires update/backfill and a single scope")
        args.allotments=args.research
    if args.prospectuses and (not (args.research or args.profiles) or not (args.prospectuses/"index.csv").is_file()):
        parser.error("--prospectuses requires --research or --profiles and index.csv")
    if args.known_at and args.action != "pit":
        parser.error("use pit for a knowledge cutoff")
    if args.action in ("pit","diff","snapshots"):
        if any((args.prior,args.cache,args.offline,args.month,args.month_end_only,args.allotments,
                args.begin,args.to,args.file,args.fetch_pdfs,args.documents)):
            parser.error("historical queries cannot collect or import inputs")
        if not args.db.is_file():
            parser.error("history database does not exist")
        if args.action != "pit" and args.as_of:
            parser.error("--as-of requires pit or update")
        if args.action != "diff" and args.base_run:
            parser.error("--base-run requires diff")
        with closing(storage.readonly(args.db)) as db:
            if args.action == "snapshots":
                for row in db.execute("""SELECT s.as_of,revision,available_at,status,run_id
                                     FROM snapshots s JOIN runs r ON r.id=s.run_id
                                     ORDER BY s.as_of,revision"""):
                    print(*row)
                return 0
            if not args.out:
                parser.error("choose --out for a historical query")
            if args.action == "pit":
                if not args.as_of or not args.known_at:
                    parser.error("pit requires --as-of and --known-at")
                return history.export(db,args.as_of,args.known_at,args.out,args.run_id)
            if not args.base_run or not args.run_id:
                parser.error("diff requires --base-run and --run-id")
            return history.diff(db,args.base_run,args.run_id,args.out)
    offers = None
    if args.allotments:
        docs = args.documents or (args.cache if args.offline and not args.fetch_pdfs else None)
        if docs is not None and not docs.is_dir():
            parser.error("missing document folder")
        offers = dict(scope=args.allotments, documents=docs, ocr=args.ocr)
    elif args.documents or args.fetch_pdfs:
        parser.error("--documents and --fetch-pdfs require --allotments")
    today = datetime.now(TZ).date()
    if args.month_end_only and today != last(today):
        return 0
    if args.action not in ("update", "backfill"):
        with closing(storage.connect(args.db)) as db:
            if args.action == "amend-csv":
                if not args.file or args.file.suffix.lower() != ".csv":
                    parser.error("amend-csv requires --file with a reviewed CSV")
                print(storage.amend(db, args.file), "corrections appended")
            elif args.action.startswith("import-"):
                expected = ".xlsx" if args.action=="import-excel" else ".csv"
                if not args.file or args.file.suffix.lower() != expected:
                    parser.error(f"--file must be {expected}")
                print(storage.import_terms(db, args.file), "reviewed records processed")
            elif args.action == "restore":
                if not args.run_id or not args.out:
                    parser.error("restore requires --run-id and --out")
                storage.restore(db, args.run_id, args.out)
            else:
                print("Initialized", args.db)
        return 0
    if args.max_bytes <= 0 or args.offline != bool(args.cache):
        parser.error("use a positive size limit and pair --offline with --cache")
    if args.action == "backfill":
        if not args.begin or not args.to or args.begin > args.to or args.month or args.as_of:
            parser.error("backfill needs --from YYYY-MM --to YYYY-MM")
        begin, finish = args.begin, args.to
    else:
        begin = finish = month(args.month or args.as_of or today, 0)
        if args.as_of and (args.as_of > today or month(args.as_of, 0) != begin):
            parser.error("invalid as-of date for month")
    if finish > month(today, 0):
        parser.error("future month")
    root = args.out or Path("runs") / datetime.now(TZ).strftime("%Y%m%d-%H%M%S-%f")
    if root.exists() and any(root.iterdir()):
        parser.error("choose an empty output directory")
    current, code, batch = begin, 0, {}
    while current <= finish:
        dest = root if args.action == "update" else root / current.strftime("%Y-%m")
        end = args.as_of or min(last(current), today)
        if args.research:
            offers.update(metrics=[],prospectuses=args.prospectuses)
        market = None
        if args.aftermarket:
            scopes = {"month":current, "recent":month(current,-1), "ytd":date(end.year,1,1)}
            try:
                start = scopes.get(args.aftermarket) or date.fromisoformat(args.aftermarket)
            except ValueError:
                parser.error("invalid --aftermarket scope")
            if not month(current,-23)<=start<=end:
                parser.error("aftermarket start outside the 24-month listing window")
            market = dict(start=str(start),live=args.fetch_quotes)
        track = None
        if args.pipeline:
            periods = {"month":current,"recent":month(current,-2),"ytd":date(end.year,1,1)}
            try:
                first = periods.get(args.pipeline) or parse_month(args.pipeline)
            except ValueError:
                parser.error("invalid --pipeline scope")
            if not month(current,-23)<=first<=current:
                parser.error("pipeline start outside the 24-month window")
            track = dict(start=first,live=args.fetch_pipeline)
        profile = None
        if args.profiles:
            profile = dict(scope=args.profiles,books=args.prospectuses,live=args.fetch_profiles,review=args.sector_review)
        print("Output", dest)
        meta = run(end, args.cache or dest/"raw", dest, args.offline,
                   args.prior if current == begin else None, args.db, args.max_bytes, batch, offers, market, track, profile)
        code = max(code, meta["exit_code"])
        if code >= 3:
            break
        current = month(current, 1)
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, storage.sqlite3.Error) + PARSE_ERRORS as exc:
        print("Cannot complete run:", exc)
        raise SystemExit(4)
