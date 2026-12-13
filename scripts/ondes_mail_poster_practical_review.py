"""Conservative comparison of explicit poster facts with an existing edition.

Current public catalogue uses a free-text price field. Only a fully
recognized single-day tariff expression is comparable. No extraction
from general notes, no postal-code inference, no conversion of PAF to
on-site price. Optional explicit structured fields are recognized only
when present. The report never returns source values or writes anything.
"""
import datetime as dt
import re

from scripts import ondes_mail_festival_confirmation as confirmation
from scripts import ondes_mail_event_blocks as blocks

PRICE_LABELS={"prevente":"advance","en prevente":"advance","sur place":"onsite",
              "paf":"admission"}
AMOUNT=r"[0-9]{1,4}(?:[,.][0-9]{2})? *€"
LABEL=r"(?:en prevente|prevente|sur place|paf)"
PREFIX=re.compile(r"("+LABEL+r") *:? *("+AMOUNT+r")")
SUFFIX=re.compile(r"("+AMOUNT+r") +("+LABEL+r")")
FREE_CHILD=re.compile(r"(?:gratuit(?: pour)? (?:les )?moins de [0-9]{1,2} ans|(?:les )?moins de [0-9]{1,2} ans gratuit)")
HOUR=re.compile(r"(?:[01]?[0-9]|2[0-3])(?:h(?:[0-5][0-9])?|:[0-5][0-9])")


def single_day(entry):
    try:
        start=dt.date.fromisoformat(entry["startDate"])
        end=dt.date.fromisoformat(entry["endDate"])
        if start!=end or entry.get("days","1") not in ("1",1):
            return False
        return ("sessionDates" not in entry or
                entry["sessionDates"]==[start.isoformat()])
    except (ValueError,TypeError,KeyError):
        return False


def price_reference(entry):
    value=entry.get("price")
    if type(value) is not str or not 0<len(value)<=500 or not single_day(entry):
        return {}
    text=confirmation.normalized(value)
    # Entire price field must be understood. A day, pass, range, historic
    # year, fee, concession or qualifier anywhere else prevents comparison.
    clauses=re.split(r" *[/;] *",text)
    if not 1<=len(clauses)<=4:
        return {}
    prices={}
    child_seen=False
    for clause in clauses:
        if FREE_CHILD.fullmatch(clause):
            if child_seen:
                return {}
            child_seen=True
            continue
        match=PREFIX.fullmatch(clause)
        if match:
            label,amount=match.groups()
        else:
            match=SUFFIX.fullmatch(clause)
            if not match:
                return {}
            amount,label=match.groups()
        key=PRICE_LABELS[label]
        if key in prices:
            return {}
        prices[key]=blocks.cents(amount)
    return prices


def time_reference(entry,field):
    value=entry.get(field)
    if type(value) is str and single_day(entry) and HOUR.fullmatch(value):
        return blocks.hour(value)
    return None


def compare(values,reference):
    if not values:
        return "unread"
    if len(values)!=1:
        return "ambiguous"
    if reference is None:
        return "reference_unavailable"
    return "matching" if next(iter(values))==reference else "conflict"


def review(entry,cities,prices,hours):
    refs=price_reference(entry)
    postal=entry.get("postalCode")
    if type(postal) is not str or not re.fullmatch(r"[0-9]{5}",postal):
        postal=None
    fields={"postalCode":compare({code for _,code in cities},postal)}
    for label in ("advance","onsite","admission"):
        fields[label]=compare(prices.get(label,set()),refs.get(label))
    for label,field in (("live","liveTime"),("doors","doorsTime")):
        fields[label]=compare(hours.get(label,set()),time_reference(entry,field))
    return {"fields":fields,"matchingCount":sum(v=="matching" for v in fields.values()),
            "conflictCount":sum(v in {"conflict","ambiguous"} for v in fields.values()),
            "unavailableCount":sum(v=="reference_unavailable" for v in fields.values()),
            "unreadCount":sum(v=="unread" for v in fields.values()),
            "notesInterpreted":False,"catalogueWrites":0,
            "publicationAllowed":False,"mutationAllowed":False}
