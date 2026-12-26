"""Reproducible, scope-labelled ECM tables from exported deals and seats."""
import csv
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction

SCHEMAS = {
    "sponsor_rank_core_ipo": ["period","scope","rank","sponsor","mandates","covered_deals","core_deals"],
    "sponsor_rank_allocated_proceeds": ["period","scope","rank","sponsor","allocated_hkd",
                                        "verified_share","market_share","covered_deals","core_deals"],
    "sponsor_deal_allocation": ["date","code","sponsor","sponsor_count","gross_hkd","allocated_hkd"],
}


def read(folder, name):
    with (folder/(name+".csv")).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def ranks(values):
    result = {}
    for position, value in enumerate(sorted(values.values(), reverse=True), 1):
        result.setdefault(value, position)
    return sorted(((result[value], key) for key, value in values.items()))


def money(micros):
    return format(Decimal(micros).scaleb(-6), "f")


def calculate(folder, end, blocked):
    by_deal = defaultdict(set)
    for row in read(folder, "sponsors"):
        by_deal[row["date"],row["code"]].add(row["sponsor"])
    rows = {name: [] for name in SCHEMAS}
    counts_tab, amount_tab, detail = rows.values()
    stats = {}
    deals = [d for d in read(folder, "listings") if d["type"] == "ipo" and d["date"][:4] == end[:4]]
    for period, length in (("ytd",4), ("month",7)):
        scope = [d for d in deals if d["date"][:length] == end[:length]]
        counts, totals, exact = Counter(), Counter(), Counter()
        covered = gross = 0
        for deal in scope:
            names = sorted(by_deal[deal["date"],deal["code"]])
            if not names:
                raise ValueError("no sponsor for core deal")
            counts.update(names)
            value = deal["hkd"]
            if value:
                amount = Decimal(value)*10**6
                if amount <= 0 or amount != int(amount):
                    raise ValueError("invalid HKD precision")
                quotient, remainder = divmod(int(amount), len(names))
                covered += 1
                gross += int(amount)
            for index, name in enumerate(names):
                allocation = ""
                if value:
                    # Resolve indivisible micro-HKD deterministically. Rank using unrounded values.
                    part = quotient + (index < remainder)
                    totals[name] += part
                    exact[name] += Fraction(int(amount), len(names))
                    allocation = money(part)
                if period == "ytd":
                    detail.append([deal["date"],deal["code"],name,len(names),value,allocation])
        if sum(totals.values()) != gross or sum(exact.values()) != gross:
            raise ValueError("sponsor allocation does not reconcile")
        complete = bool(scope) and covered == len(scope) and not blocked
        label = "core_ipo" if complete else "observed_core_ipo"
        for rank, name in ranks(counts):
            counts_tab.append([period,label,rank,name,counts[name],covered,len(scope)])
        # Largest remainder preserves a sum of one at the exported precision.
        scaled = {name: amount * 10**12 / gross for name, amount in exact.items()}
        parts = {name: int(amount) for name, amount in scaled.items()}
        order = sorted(parts, key=lambda name: (parts[name] - scaled[name], name))
        for name in order[:10**12 - sum(parts.values())]:
            parts[name] += 1
        if parts and sum(parts.values()) != 10**12:
            raise ValueError("sponsor shares do not sum to one")
        for rank, name in ranks(exact):
            share = format(Decimal(parts[name]).scaleb(-12), ".12f")
            amount_tab.append([period,label,rank,name,money(totals[name]),share,
                               share if complete else "",covered,len(scope)])
        stats[period] = dict(covered_deals=covered, core_deals=len(scope), complete=complete,
                             allocated_hkd=money(gross) if covered else None)
    return rows, stats


def validate(folder, meta):
    rows, stats = calculate(folder, meta["as_of"], meta["sponsor_blocked"])
    if stats != meta["league"]:
        raise ValueError("coverage or allocated totals changed")
    for name, expected in rows.items():
        with (folder/(name+".csv")).open(encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file)
            if next(reader, []) != SCHEMAS[name] or list(reader) != [list(map(str,row)) for row in expected]:
                raise ValueError(f"invalid {name}")
    for period, values in stats.items():
        subtotal = meta["stats"][period]["verified_subtotal_hkd"]
        if values["allocated_hkd"] != subtotal:
            raise ValueError("issuer and sponsor totals differ")
