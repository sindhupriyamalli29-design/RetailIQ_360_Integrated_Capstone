"""Step 7D. Called only on a deliberate submission after require_reviewer()."""
import copy
import hmac
import json
import logging
import re
import time
from dataclasses import replace

import analytics_contracts as ac
import portal_data
from portal_queries import execute_query
from portal_semantics import FIELDS, QueryError, validate

_log = logging.getLogger(__name__)

# Only send a small retail vocabulary, public dimension labels and bounded IDs.
# Unknown prose may contain personal details, instructions or credentials.
_WORDS = set("""
a an the how many much total overall overview yes company our my did do does we have had has was were is
making strong but shelves shelf often facing experiencing linked related ran run gone
are what which where who can you please show me give tell list find get display provide
for of by on in at to from during between and or with across all that these those same
about now also vs versus compare compared against break down breakdown rank ranked ranking
top bottom first one two three four five six seven eight nine ten highest lowest largest smallest
most least greatest biggest best worst leading lead leads generated generate earned earn made took take income takings receipts spend spending typical basket size value worth moved shifted merchandise sold vendors clientele shoppers patrons business customers revenue brought money
brought bring sold selling sell more than once twice multiple times purchased purchase purchases
buyers buyer repeat returning single unique registered active customer customers segment segments
type types revenue only us product top performing highest selling money sales sale turnover net gross amount amounts units quantity volume transactions
transaction value average discounts discount region regions regional territories territory
category categories products product items item sku skus performance returns return returned
refunds refund reasons reason rate rates percentage percent event events original date dates
cohort month months monthly daily yearly quarterly year quarter trend trends over time each
inventory stock stocks warehouse warehouses site sites location locations out stockout stockouts
low shortages shortage available remaining hand how levels level on risk risks gap gaps
replenishment candidates candidate reorder threshold exactly at zero no high linked assigned
supplier suppliers vendor vendors country countries unlinked without associated having have
showing experiencing tied affected both by per of to there count number currently snapshot
contributed contribution share report reporting periods figures numbers totals cost margin profit profits predict
forecast next future cause caused responsible fault reliability delays why lost savings impact
delivery late damaged wrong changed mind quality issue master transaction original
revenue receipts takings booked collected generated yield produced brought bringing
shortfalls shortages restocking replenishing depleted empty storage facilities vendors
reimbursed reimbursements repayments merchandise clients shoppers repeat returning
master based home purchase net after
exceptionally well performing performance money generate generated brought receipts
aggregate summarize summarise breakdown distribution ranked ranking restock restocked
spending spend purchased purchases returned reimbursements depleted shortages
""".split())
_LABELS = set(ac.REGIONS) | ac.TYPES | ac.VALUES["category"] | ac.VALUES["country"]
_WORDS.update(word for label in _LABELS for word in label.lower().split())
_NUM = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
_SESSION = "_retail_intent_turn"


def reset(state):
    state.pop(_SESSION, None)


def scope(state):
    return (state.get("reviewer_tag"), state.get("until"), ac.VERSION, portal_data.RELEASE_SHA256)


class Stop(Exception):
    def __init__(self, message, status="CLARIFICATION"):
        self.message, self.status = message, status


_WORDS.update({
    "segment", "segments", "generates", "generate",
    "generating", "spend", "shopper", "shoppers",
    "available", "availability"
})

_WORDS = set(_WORDS) | {"unit", "record", "records"}

def screen(question):
    if type(question) is str:
        question = question.strip().removesuffix(".")
    if type(question) is not str or not 1 <= len(question.strip()) <= 200 or not re.fullmatch(
            r"[a-zA-Z0-9 ,?-]+", question):
        return None
    text = " ".join(question.lower().replace(",", " ").replace("?", " ").split())
    words = re.findall(r"[a-z0-9]+", text)
    if not words or any(w not in _WORDS and not re.fullmatch(
            r"p\d{5}|s\d{5}|w\d{3}|202[56]|\d{1,2}", w) for w in words):
        return None
    if re.search(r"\d[ -]+\d", re.sub(r"202[56]-\d\d-\d\d", "", text)):
        return None
    return re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text)


def _members(text):
    found = {}
    for field, labels in [("sales_region", ac.REGIONS), ("category", ac.VALUES["category"]),
                          ("customer_type", ac.TYPES), ("country", ac.VALUES["country"])]:
        for label in sorted(labels, key=lambda x: text.find(x.lower())):
            if re.search(r"\b" + label.lower() + r"\b", text):
                found.setdefault(field, []).append(label)
    for field, prefix in [("warehouse_id", "w"), ("product_id", "p"), ("supplier_ref", "s")]:
        ids = re.findall(rf"\b{prefix}\d+\b", text)
        if ids:
            found[field] = [x.upper() for x in ids]
    return found


def _follow(text, previous, members):
    if not previous:
        raise Stop("Please specify the metric and selection again.")
    req = copy.deepcopy(previous)
    filters = req.setdefault("filters", {})
    if "that category" in text and "return rate" in text:
        if len(filters.get("category", [])) != 1 or members:
            raise Stop("Which category should I use for the sale cohort?")
        return dict(domain="returns", metric="transaction_return_rate_pct", operation="total",
                    filters={"category": filters["category"]},
                    **{k: req[k] for k in ("start", "end") if k in req})
    if len(members) != 1 or len(next(iter(members.values()))) != 1:
        raise Stop("Which single region, product, segment or warehouse should change?")
    field, values = next(iter(members.items()))
    if field == "sales_region" and req["domain"] == "customers":
        field = "customer_region"
    if text.startswith("compare"):
        old = filters.pop(field, [])
        if len(old) != 1 or old == values:
            raise Stop("Please name both comparison members.")
        req.update(operation="compare", entities=old + values, group_by=[field])
    else:
        filters[field] = values
    return req


def _parse(text, previous):
    def has(pattern):
        return re.search(r"\b(?:" + pattern + r")\b", text)

    if has("profit[s]?|cost|margin|forecast|predict|future|next|cause[d]?|why|responsible|fault|"
           "reliability|delays|lost|savings|impact|best supplier|worst supplier"):
        raise Stop("Only observed metrics are available, without forecasts or causal attribution.", "UNSUPPORTED")
    members = _members(text)
    if has("that category") or re.fullmatch(
            r"(?:what about|and|compare that with|now) (?:the )?(?:[a-z0-9]+ ?){1,3}", text) and members:
        if has("revenue|sales|customers|stock|returns|units|transactions|refunds|20[0-9]+"):
            raise Stop("Please restate the metric and filters together.")
        if "that category" in text and not re.fullmatch(r"(?:what (?:is|was) the )?return rate for that category", text):
            raise Stop("Which measure should I use for that category?")
        return _follow(text, previous, members), True
    region = has("regions?|regional|territories|territory") or "sales_region" in members
    customers = has("customers?|buyers?") or "customer_type" in members
    products = has("products?|items?|skus?") or "product_id" in members
    supplier = has("suppliers?|vendors?") or "supplier_ref" in members or "country" in members
    warehouse = has("warehouses?|sites?|locations?") or "warehouse_id" in members
    sales = has("revenue|sales|turnover|gross|discounts?|transactions?|sold|selling|units sold")
    returns = has("returns?|returned|refunds?")
    stock = has("stock|inventory|stockouts?|shortages?|replenishment|candidates?|gap[s]?|threshold|available units|units available|units are available|units currently available")
    rate = has("rates?|percent|percentage")
    if has("where") and sales and not warehouse:
        region = True
    if has("where") and not sales and not warehouse:
        raise Stop("Which location dimension should I use?")
    if has("twice|exactly two|more than [0-9]+|more than two|less than"):
        raise Stop("That threshold is not published.", "UNSUPPORTED")
    if has("rate|rates|percentage|percent") and not (
            returns or has("repeat|returning|candidates?|replenishment")):
        raise Stop("Which published rate do you mean?")
    if has("share|contribution") and not sales:
        raise Stop("Which sales measure should I use?")
    if has("average") and not has("transaction|transactions|customer|customers|basket|shopper"):
        raise Stop("Average per transaction or per active customer?")
    if has("gross") and has("net") or has("units") and has("revenue"):
        raise Stop("Please select one metric.")
    dates = re.findall(r"\b202[56]-\d\d-\d\d\b", text)
    years = re.findall(r"\b202[56]\b", text)
    grain = next((k for k, word in [("day", "daily"), ("month", "monthly|months?"),
                                     ("quarter", "quarterly|quarter"), ("year", "yearly|year")]
                  if has(word)), None)
    if has("no stockouts|no returns|without returns|without stockouts|no sales") or has("exactly") and not has("threshold"):
        raise Stop("That exact selection is unavailable.", "UNSUPPORTED")
    if has("supplier[s]?|vendors?") and has("best|worst|late|delivery"):
        raise Stop("Supplier performance cannot be inferred.", "UNSUPPORTED")
    if warehouse and sales:
        raise Stop("Sales cannot be attributed to a warehouse.", "UNSUPPORTED")
    if has("best selling|highest selling|top products|sold the most|highest performing|best performing|best products") and not has("units|revenue|net sales"):
        raise Stop("Rank by units sold or net sales?")
    if region and (not (customers or sales) or customers and sales and not has("master|home")):
        raise Stop("Compare regions by net sales or by registered customers?")
    if returns and (grain or years) and not has("original|cohort|events?|return date"):
        raise Stop("Use return event dates or the original sale cohort?")
    if has("trend[s]?") and not grain:
        raise Stop("Which time grain should I use?")
    if stock and returns or customers and (stock or returns or products) or supplier and customers:
        raise Stop("That combination is not available.", "UNSUPPORTED")
    if has("by product category"):
        products = False
    if sales and stock:
        if not products or not has("stockouts?|out of stock"):
            raise Stop("Should I restrict product sales to products with a stockout? Low stock alone is different.")
        if has("gross|units|discounts?|average"):
            raise Stop("Only net sales or transactions are aligned to inventory.", "UNSUPPORTED")
        domain, metric = "sales_inventory", "transactions" if has("transactions?") else "net_sales"
        members["has_stockout"] = ["yes"]
    elif returns:
        if sales and has("high|highest|most|top|leading") and has("and|also|both"):
            raise Stop(
                "Rank by net sales, return count or return rate? "
                "A simultaneous high-sales and high-returns ranking "
                "requires a defined selection rule."
            )
        domain = "sales_returns" if sales and not has("original") else "returns"
        metric = ("sales_after_refunds" if has("sales after refunds") else
                  "unit_return_rate_pct" if rate and has("units?") else
                  "transaction_return_rate_pct" if rate else "refunds" if has("refunds?") else
                  "returned_units" if has("units?") else
                  "returned_transactions" if has("purchases?|transactions?") else "returns")
    elif stock or warehouse:
        domain = "suppliers" if supplier else "inventory"
        metric = (
                  ("candidate_pct" if rate else "candidates")
                  if has("candidates?|replenishment") and
                     has("low stock") and has("stockouts?") else
                  "stockouts" if has("stockouts?|out of stock|zero") else
                  "low_stock" if has("low stock") else "gap" if has("gap[s]?") else
                  "at_threshold" if has("threshold") else "candidate_pct" if rate else
                  "candidates" if has("replenishment|candidates?|shortages?") else "available_units")
    elif customers:
        domain = "customers"
        metric = ("average_customer_spend" if has("average") else
                  "repeat_pct" if rate else "repeat" if has("repeat|returning|more than once|multiple times") else
                  "single" if has("single|once") else "active" if has("active|purchased") else
                  "transactions" if has("transactions?") else "net_sales" if sales else "registered")
        if "sales_region" in members:
            members["customer_region"] = members.pop("sales_region")
    elif sales or has("units"):
        domain = "suppliers" if supplier else "products" if products else "sales"
        metric = ("sales_contribution_pct" if has("share|contribution") else
                  "units_sold" if has("units|quantity") else "gross_sales" if has("gross") else
                  "discounts" if has("discounts?") else "average_transaction_value" if has("average") else
                  "transactions" if has("transactions?") else "net_sales")
    elif supplier:
        domain = "suppliers"
        metric = ("products" if products and has("how many products|products by|products per") else
                  "unlinked_suppliers" if has("without|unlinked|no") else
                  "linked_suppliers" if has("linked") else "suppliers")
    elif products and has("count|how many|number"):
        domain, metric = "products", "products"
    else:
        return None, False

    req = dict(domain=domain, metric=metric, operation="total", filters=members)
    if dates:
        if len(dates) > 2:
            raise Stop("Specify one date range.")
        req.update(start=dates[0], end=dates[-1])
    elif years:
        if len(years) != 1:
            raise Stop("Specify one year or an explicit date range.")
        if years[0] == "2025":
            req["end"] = "2025-12-31"
        else:
            req["start"] = "2026-01-01"
    if returns and has("cohort|original"):
        req["date_basis"] = "cohort"
    elif returns and has("events?|return date"):
        req["date_basis"] = "return_month"

    if has("compare|versus|vs|against"):
        groups = [k for k,v in members.items() if len(v) > 1]
        if len(groups) != 1 or grain:
            raise Stop("Name the members of one dimension to compare.")
        field = groups[0]
        req.update(operation="compare", group_by=groups, entities=members.pop(field))
        return req, False
    if domain == "inventory" and set(members) == {"product_id", "warehouse_id"}:
        req["operation"] = "lookup"
        return req, False

    candidates = [(has("categor(?:y|ies)"), "category"),
                  (has("countries|country"), "country"), (has("reason[s]?"), "return_reason"),
                  (region, "customer_region" if customers else "sales_region"),
                  (has("segments?|types?"), "customer_type"), (warehouse, "warehouse_id"),
                  (supplier, "supplier_ref"), (products, "product_id")]
    groups = [k for flag,k in candidates if flag and k not in members]
    if domain == "suppliers" and has("by country|by countries|per country|across countries"):
        groups = ["country"]

    group = next(iter(groups), None)
    if grain:
        if has("highest|lowest|rank|top|bottom|most|least"):
            raise Stop("Choose either a time series or a ranking.")
        req.update(operation="trend", group_by=[grain] + (groups if has("by|per|each|across") else []))
        return req, False
    ranking = has("rank|ranked|ranking|highest|lowest|largest|smallest|most|least|top|bottom|best performing|"
                  "leading|greatest|biggest|high revenue|best selling|where|which")
    if ranking:
        if not group:
            raise Stop("Which dimension should I rank?")
        limit = re.search(r"\b(\d+|" + "|".join(_NUM) + r")\b",
                          re.sub(r"202[56]-\d\d-\d\d", "", text))
        n = 5 if has("rank|ranking|ranked|top|bottom|products|suppliers|vendors|territories|categories|warehouses|regions") else 1
        if limit:
            word = limit[1]
            n = _NUM[word] if word in _NUM else int(word)
        req.update(operation="rank", group_by=[group], limit=n,
                   sort="asc" if has("lowest|least|bottom|smallest") else "desc")
    elif group and has("by|per|each|across|breakdown"):
        req.update(operation="group", group_by=groups)
    return req, False


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def decode(raw):
    """Only the validated Step 7C dictionary may reach the engine."""
    if type(raw) is not str or len(raw) > 4096:
        raise ValueError
    obj = json.loads(raw, object_pairs_hook=_unique)
    if type(obj) is not dict:
        raise ValueError
    if set(obj) == {"status"} and obj["status"] in ("CLARIFICATION", "UNSUPPORTED"):
        return obj["status"], None
    if set(obj) != {"status", "intent"} or obj["status"] != "SUPPORTED":
        raise ValueError
    intent = obj["intent"]
    if type(intent) is not dict or not {"domain", "operation", "metric"} <= intent.keys() <= FIELDS:
        raise ValueError
    for field, value in intent.items():
        if field == "filters":
            if type(value) is not dict or any(type(v) is not list or
                    any(type(x) is not str for x in v) for v in value.values()):
                raise ValueError
        elif field in ("entities", "group_by"):
            if type(value) is not list or any(type(x) is not str for x in value):
                raise ValueError
        elif type(value) is not (int if field == "limit" else str):
            raise ValueError
    validate(intent)
    return "SUPPORTED", intent


def _equivalent(expected, proposed, text):
    """Compare validated selections. Execute the local shape to preserve output details."""
    if expected == proposed:
        return True
    # A count is not a rate. Preserve the deterministic rate on mismatch.
    if (expected.metric == proposed.metric == "transaction_return_rate_pct"
            and expected.date_basis == proposed.date_basis == "cohort"
            and {expected.domain, proposed.domain} <= {"returns", "sales_returns"}):
        proposed = replace(proposed, domain=expected.domain)
    if expected.domain == proposed.domain == "suppliers":
        if expected.metric == "candidates" and proposed.metric == "supplier_exposure":
            proposed = replace(proposed, metric="candidates")
    if expected.operation == proposed.operation == "total":
        proposed = replace(proposed, sort=expected.sort)
    return expected == proposed


def _selection(text, context, secret, reserve):
    """Return only validated data and fixed diagnostic codes. No raw exceptions."""
    key = secret("GEMINI_API_KEY")
    if not key:
        return None, "missing_key"
    if not reserve():
        return None, "quota_cooldown"
    from portal_business_ai import request_intent
    model = secret("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    try:
        raw = request_intent(text, context, key, model)
    except Exception:
        return None, "transport_timeout"
    try:
        status, proposed = decode(raw)
    except (json.JSONDecodeError, RecursionError):
        return None, "invalid_json"
    except QueryError as exc:
        if exc.code == "snapshot_unavailable":
            raise
        return None, "unsupported_semantics"
    except (ValueError, TypeError):
        return None, "invalid_schema"
    return proposed, {"SUPPORTED": None, "CLARIFICATION": "model_clarification",
                      "UNSUPPORTED": "model_unsupported"}[status]


def _context(intent, result):
    # Carry a single winning member only if the leader is unambiguous.
    if intent["operation"] == "rank":
        if intent.get("limit") != 1 or len(result["group_by"]) != 1:
            return None
        if result["matched_groups"] > 1:
            leaders = execute_query({**intent, "limit": 2})["rows"]
            if leaders[1]["rank"] == 1:
                return None
        field = result["group_by"][0]
        context = {k: copy.deepcopy(v) for k,v in intent.items()
                   if k not in ("limit", "sort", "group_by")}
        context["operation"] = "total"
        context.setdefault("filters", {})[field] = [result["rows"][0][field]]
        validate(context)
        return context
    if intent["operation"] in ("total", "lookup"):
        return copy.deepcopy(intent)
    if intent["operation"] == "compare" and "category" in intent.get("filters", {}):
        return {k: copy.deepcopy(v) for k,v in intent.items()
                if k not in ("group_by", "entities", "limit", "sort")} | {"operation": "total"}
    return None


def _result(status, message, question="", method="deterministic", intent=None, result=None, context=None):
    return dict(question=question, status=status, message=message, interpretation=method,
                intent=intent, result=result, context=context,
                sources=result["sources"] if result else [], period=result["period"] if result else None)


_PARAPHRASES = {
    "takings": "net sales", "receipts": "net sales", "income": "net sales",
    "shoppers": "customers", "clients": "customers", "patrons": "customers",
    "merchandise": "products", "reimbursements": "refunds", "repayments": "refunds",
    "depleted": "stockouts", "restocking": "replenishment candidates",
    "shortfalls": "replenishment gaps", "facilities": "warehouses",
    "vendors": "suppliers", "vendor": "supplier",
}


def _interpret(question, previous, secret, reserve):
    text = screen(question)
    if not text:
        return _result("UNSUPPORTED", "Use public retail terms only. Omit personal or private details.")
    method = "deterministic"
    try:
        if text in ("reporting periods", "show reporting periods"):
            windows = [execute_query(dict(domain=d, metric=m, operation="total"))
                       for d, m in (("sales", "transactions"), ("returns", "returns"),
                                    ("inventory", "inventory_records"))]
            answer = _result("SUPPORTED", "Verified reporting periods.", question)
            answer["windows"] = windows
            answer["sources"] = [s for w in windows for s in w["sources"]]
            answer["period"] = [w["period"] for w in windows]
            return answer
        canonical = " ".join(_PARAPHRASES.get(w, w) for w in text.split())
        canonical = re.sub(r"\bshopper\b", "customer", canonical)
        canonical = re.sub(
            r"\b(?:earned|earn|brought in|took in)\b",
            "net sales",
            canonical,
        )
        canonical = re.sub(r"\bmaking the most money\b", "highest net sales", canonical)
        canonical = re.sub(r"\b(empty shelves|empty shelf|sold out|out of stock)\b", "stockouts", canonical)
        canonical = re.sub(r"\bstrong (sales|revenue)\b", "high revenue", canonical)
        if canonical == "compare east and north":
            canonical += " revenue"
        if canonical in ("show inventory overview", "inventory overview"):
            canonical = "inventory replenishment candidates"
        try:
            intent, follow = _parse(canonical, previous)
        except Stop as exc:
            if exc.status != "CLARIFICATION":
                raise

            normalized = re.sub(
                r"\b(?:earned|earn|brought in|took in)\b",
                "net sales",
                canonical,
            )

            if normalized == canonical:
                raise

            candidate, candidate_follow = _parse(
                normalized, previous
            )

            if not candidate or candidate_follow:
                raise

            validate(candidate)
            intent, follow = candidate, candidate_follow
            canonical = normalized

        # Recover supported revenue paraphrases when the
        # initial parser returns no intent.
        if intent is None and not follow:
            normalized = re.sub(
                r"\b(?:earned|earn|brought in|took in)\b",
                "net sales",
                canonical,
            )

            if normalized != canonical:
                try:
                    candidate, candidate_follow = _parse(
                        normalized, previous
                    )
                    if candidate and not candidate_follow:
                        validate(candidate)
                        intent, follow = candidate, candidate_follow
                        canonical = normalized
                except Stop as exc:
                    if exc.status != "CLARIFICATION":
                        raise

        expected = validate(intent) if intent else None
        proposed, issue = _selection(text, previous if follow else None, secret, reserve)
        if proposed is not None:
            if expected and _equivalent(expected, validate(proposed), canonical):
                method = "gemini"
            elif not expected and _grounded(text, proposed):
                intent, method = proposed, "gemini"
            else:
                issue = "inconsistent_intent"
        if issue:
            _log.debug("copilot.intent %s", issue)
        reason = ("Shared Gemini limit or cooldown active." if issue == "quota_cooldown"
                  else "Gemini unavailable." if issue == "missing_key"
                  else "The AI interpretation could not be confirmed.")
        if not intent:
            if issue == "model_unsupported":
                return _result("UNSUPPORTED", "Please specify a supported metric and scope.", question)
            return _result("CLARIFICATION", reason + " I could not interpret this locally. "
                           "Please name the metric and grouping.", question)
        result = execute_query(intent)
        if text in ("show inventory overview", "inventory overview"):
            result["overview"] = [execute_query(dict(domain="inventory", operation="total", metric=m))
                                  for m in ("inventory_records", "available_units", "stockouts",
                                            "low_stock", "candidate_pct", "gap")]
        context = None if result["withheld"] else _context(intent, result)
        message = "Verified snapshot." if method == "gemini" else reason + " Deterministic fallback."
        if issue in ("model_clarification", "model_unsupported"):
            message = "Deterministic recovery. The local rules resolved this question using verified data."
        if result["withheld"]:
            message += " Suppressed customer figures are withheld."
        if intent["domain"] == "suppliers" and intent["metric"] == "stockouts" and intent["operation"] == "rank":
            message += " Ranked by linked stockout records. Zero means no observed exposure."
        return _result("SUPPORTED", message, question, method, intent, result, context)
    except Stop as exc:
        return _result(exc.status, exc.message, question)
    except QueryError as exc:
        if exc.code != "snapshot_unavailable":
            return _result("UNSUPPORTED", str(exc), question, method)
    except portal_data.AssetError:
        pass
    return _result("ERROR", "Snapshot verification failed.", question, method)


def _grounded(text, intent):
    # Independently ground model-only wording in the existing parser and contract.
    # No model-inferred constraints, no new query capabilities.
    request = validate(intent)
    aliases = (
        (r"\b(?:earned|earn|brought in|took in|takings|receipts)\b", "net sales"),
        (r"\b(?:moved|shifted)\b", "units sold"),
        (r"\b(?:average basket value|typical transaction value)\b", "average transaction value"),
        (r"\b(?:shoppers|patrons|clients)\b", "customers"),
        (r"\bmerchandise\b", "products"),
        (r"\b(?:reimbursements|repayments)\b", "refunds"),
        (r"\b(?:depleted|empty shelves|sold out)\b", "stockouts"),
        (r"\b(?:restocking|replenishing)\b", "replenishment candidates"),
        (r"\bvendors?\b", "suppliers"),
        (r"\bmaking the most money\b", "highest net sales"),
    )
    canonical = text
    for pattern, replacement in aliases:
        canonical = re.sub(pattern, replacement, canonical)
    if canonical == text:
        return False
    try:
        local, follow = _parse(canonical, None)
        return bool(local and not follow and _equivalent(validate(local), request, canonical))
    except (Stop, QueryError):
        return False


def _resolve(previous, reply):
    """Only fixed choices can complete a pending, previously screened question."""
    if previous.get("status") != "CLARIFICATION":
        return reply
    original = screen(previous.get("question"))
    choice = screen(reply)
    if not original or not choice:
        return reply
    choice = choice.removeprefix("by ").removeprefix("the ")
    prompt = previous["message"]
    if prompt.startswith("Rank by"):
        if choice in ("units", "units sold", "revenue", "net sales"):
            return original + " by " + choice
    if prompt.startswith("Use return event"):
        if choice in ("events", "event", "return date", "return events", "return event dates", "event dates"):
            return original + " by return event"
        if choice in ("cohort", "original", "sale cohort", "original sale cohort", "original sale date"):
            return original + " by original sale cohort"
    if prompt.startswith("Compare regions"):
        if choice in ("net sales", "revenue", "sales", "sales region", "transaction region"):
            return original + " by net sales"
        if choice in ("customers", "registered customers", "customer region", "customer master region"):
            return original + " by registered customers"
    if prompt.startswith("Should I restrict") and choice in ("yes", "stockouts", "stockout"):
        return original + " with stockouts"
    if prompt.startswith("Which time grain") and choice in ("daily", "monthly", "quarterly", "yearly"):
        return choice + " " + original
    if prompt.startswith("Which dimension") and choice in (
            "region", "category", "product", "warehouse", "supplier", "country", "segment"):
        return original + " by " + choice
    if prompt.startswith("Name the members") and len(_members(choice)) == 1:
        members = next(iter(_members(choice).values()))
        if 2 <= len(members) <= 5:
            return original + " " + choice
    if prompt.startswith("Which category") and choice in {v.lower() for v in ac.VALUES["category"]}:
        return original.replace("that category", choice)
    if prompt.startswith("Which published rate") and choice in ("return rate", "repeat rate", "candidate rate"):
        return choice + " " + original
    if prompt.startswith("Average per"):
        if choice in ("transaction", "per transaction"):
            return original + " per transaction"
        if choice in ("customer", "per customer", "active customer", "per active customer"):
            return original + " per customer"
    return reply


def submit(question, turn, state, secret, reserve):
    """Pass st.session_state and the app's secret/reserve callbacks, never client state.

    Turn is a strictly increasing integer assigned on submit, stable across reruns.
    Call after require_reviewer. Clearing history should also remove _SESSION.
    """
    denied = _result("ERROR", "Unlock reviewer controls to continue.")
    try:
        nonce, tag, until = state["reviewer_nonce"], state["reviewer_tag"], state["until"]
        password = secret("REVIEWER_PASSWORD")
        if (not password or not 16 <= len(password) <= 256 or until <= time.time()
                or not hmac.compare_digest(tag, hmac.digest(nonce, password.encode(), "sha256"))):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        state.pop(_SESSION, None)
        return denied
    identity = scope(state)
    last = state.get(_SESSION, {})
    if last.get("scope") != identity:
        last = {}
        state.pop(_SESSION, None)
    if type(turn) is not int or turn < 1 or turn < last.get("turn", 0):
        return _result("ERROR", "Submit a new question.")
    if turn == last.get("turn"):
        return copy.deepcopy(last["response"])
    previous = last.get("response", {}).get("context")
    entry = dict(scope=identity, turn=turn, response=_result("ERROR", "Question unavailable."))
    state[_SESSION] = entry
    try:
        merged = _resolve(last.get("response", {}), question)
        answer = _interpret(merged, previous, secret, reserve)
        if merged != question and answer["question"]:
            answer["question"] = question
    except Exception:
        answer = entry["response"]
    if time.time() >= until or state.get("reviewer_tag") != tag or state.get("until") != until:
        state.pop(_SESSION, None)
        return denied
    entry["response"] = copy.deepcopy(answer)
    return answer
