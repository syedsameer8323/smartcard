"""
Deterministic intent parsing for SmartCart AI.

Everything the user types *or speaks* goes through `normalize_message` first, so
voice-to-text quirks ("my card", "five thousand rupees", "um show me…") are cleaned
up before intent detection. The parser then extracts budget, offer/campaign,
category theme, "concept" words (healthy, decorative, gift…), sorting and follow-up
actions, so product retrieval is grounded in real filters instead of guesswork.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


# --------------------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------------------

# Theme → words/phrases that signal it. Matched on WORD BOUNDARIES (so "hat" never
# fires inside "what's"). Product-type words that the catalog search can match directly
# ("watch", "headphones") are intentionally NOT listed — they work better as plain queries.
CATEGORY_THEMES: dict[str, list[str]] = {
    "fitness": [
        "fitness", "gym", "workout", "exercise", "yoga", "sport", "sports",
        "skipping", "jump rope", "dumbbell", "training", "athletic",
        "treadmill", "resistance band", "yoga mat", "gym bag",
    ],
    "beauty": [
        "beauty", "skincare", "skin care", "makeup", "make-up", "cosmetic",
        "lipstick", "serum", "face cream", "moisturizer", "perfume", "nail polish",
    ],
    "electronics": [
        "laptop", "phone", "mobile", "earphone", "headphone", "earbuds", "charger",
        "tablet", "camera", "speaker", "smartwatch", "electronics", "gadget",
        "computer", "mouse", "keyboard", "monitor",
    ],
    "fashion": [
        "shirt", "t-shirt", "tshirt", "kurta", "jeans", "trouser", "pant",
        "dress", "saree", "hoodie", "jacket", "fashion", "apparel",
        "clothing", "clothes",
    ],
    "footwear": ["shoe", "sneaker", "sandal", "slipper", "boot", "footwear"],
    "home": [
        "home", "kitchen", "mug", "coffee mug", "bottle", "water bottle", "flask",
        "decor", "decoration", "decorative", "furniture", "lamp", "cushion",
        "bedsheet", "plant", "indoor plant", "living",
    ],
    "accessories": [
        "belt", "wallet", "jewellery", "jewelry", "cap", "hat", "sunglass",
        "handbag", "accessory", "accessories",
    ],
    "grocery": [
        "grocery", "groceries", "food", "snack", "rice", "dal", "atta", "flour",
        "spice", "almond", "nuts", "dry fruit", "tea", "coffee", "beans",
        "beverage", "staples", "basmati",
    ],
    "books": [
        "book", "novel", "textbook", "magazine", "reading", "self help", "self-help",
    ],
    "toys": [
        "toy", "kids", "kid", "children", "child", "teddy", "plush", "puzzle",
        "craft kit", "racing car",
    ],
}

# Themes that must not cross-recommend into each other
DOMAIN_OF_THEME = {
    "fitness": "fitness",
    "beauty": "beauty",
    "electronics": "electronics",
    "fashion": "fashion",
    "footwear": "fashion",
    "home": "home",
    "accessories": "fashion",
    "grocery": "grocery",
    "books": "books",
    "toys": "toys",
}

# Words that describe a *category* (not a specific product). If the user's remaining
# words are all of this kind we browse the category; otherwise we search the products.
GENERIC_CATEGORY_WORDS = {
    "fitness", "gym", "workout", "exercise", "sport", "sports", "beauty", "skincare",
    "makeup", "cosmetic", "cosmetics", "electronics", "electronic", "gadget", "gadgets",
    "fashion", "apparel", "clothing", "clothes", "wear", "home", "living", "decor",
    "decoration", "decorative", "grocery", "groceries", "food", "book", "books",
    "toy", "toys", "kid", "kids", "children", "child", "accessory", "accessories",
    "footwear", "item", "items", "stuff", "healthy", "health", "gift", "gifts",
    "reading", "kitchen", "furniture",
}

# "Concept" words → themes to search. This is what makes "healthy products" or
# "decorative items" work without an LLM round-trip.
CONCEPTS: dict[str, dict[str, Any]] = {
    "healthy": {
        "words": ["healthy", "health", "nutritious", "nutrition", "organic", "diet", "wellness", "wholesome"],
        "themes": ["grocery", "fitness"],
        "label": "healthy",
    },
    "decorative": {
        "words": ["decorative", "decor", "decoration", "decorate", "interior", "interiors", "garden", "plants", "plant"],
        "themes": ["home"],
        "label": "decorative",
    },
    "gift": {
        "words": ["gift", "gifts", "present", "presents", "gifting", "birthday", "anniversary"],
        "themes": ["books", "toys", "beauty", "home"],
        "label": "gift",
    },
    "kids": {
        "words": ["kids", "kid", "children", "child", "baby", "boys", "girls"],
        "themes": ["toys", "books"],
        "label": "kids",
    },
    "reading": {
        "words": ["reading", "read", "novel", "novels", "author"],
        "themes": ["books"],
        "label": "reading",
    },
}

SORT_WORDS: list[tuple[str, list[str]]] = [
    ("discount", ["highest discount", "biggest discount", "best discount", "most discount",
                  "maximum discount", "max discount", "discounted", "discounts", "discount", "on sale"]),
    ("price_asc", ["cheapest", "lowest price", "low price", "least expensive", "cheap",
                   "affordable", "budget friendly", "budget-friendly", "inexpensive", "low cost"]),
    ("price_desc", ["most expensive", "costliest", "highest price", "premium", "luxury", "expensive"]),
    ("new", ["new arrivals", "new arrival", "latest", "newest", "recently added", "just in"]),
]

# Words that carry no product meaning. Used to isolate the actual search terms.
STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "for", "to", "with", "and", "or", "me", "my",
    "i", "we", "you", "your", "us", "it", "is", "are", "was", "be", "have", "has", "do", "does",
    "show", "shows", "showing", "find", "search", "get", "give", "list", "display", "see",
    "look", "looking", "need", "want", "wanna", "buy", "purchase", "shop", "browse", "check",
    "some", "any", "all", "few", "more", "other", "another", "something", "anything",
    "products", "product", "items", "item", "stuff", "things", "thing", "options", "option",
    "please", "kindly", "hey", "hi", "hello", "ok", "okay", "can", "could", "would", "will",
    "that", "this", "these", "those", "there", "here", "what", "whats", "which", "who",
    "under", "below", "above", "over", "less", "than", "within", "upto", "up", "around",
    "about", "between", "from", "budget", "price", "priced", "cost", "rupees", "rupee", "rs",
    "inr", "good", "best", "nice", "great", "top", "popular", "recommend", "suggest",
    "recommended", "suggestion", "suggestions", "your", "available", "right", "now", "today",
    "like", "similar", "also", "just", "only", "too", "very", "much", "many", "got", "got",
    "cheap", "cheaper", "cheapest", "affordable", "expensive", "costliest", "premium",
    "latest", "newest", "new", "arrivals", "arrival", "discount", "discounts", "discounted",
    "sale", "deal", "deals", "offer", "offers", "highest", "lowest", "biggest", "most",
    "least", "maximum", "minimum", "max", "min", "exactly", "store", "shop", "catalog",
    "if", "so", "but", "not", "no", "yes", "um", "uh", "idea", "ideas", "gear", "wear",
    "ones", "one", "kind", "type", "types", "variety", "range", "collection",
}

FAQ_WORDS = (
    "refund", "return policy", "return an", "return my", "cancel", "cancellation", "track",
    "delivery time", "shipping", "payment", "cod", "cash on delivery", "coupon code",
    "how do i", "how to", "how can i", "contact", "support", "password", "login", "log in",
    "sign in", "sign up", "otp", "invoice", "warranty", "exchange", "policy", "policies",
    "declined", "debit card", "credit card", "my card", "charged", "upi", "wallet balance",
)

GREETING_RE = re.compile(
    r"^(?:hi+|hello+|hey+|hola|namaste|good (?:morning|afternoon|evening)|yo|sup|"
    r"thanks?(?: you)?|thank you(?: so much)?|ok(?:ay)?|cool|great|nice|bye|goodbye|see you)\W*$"
)


# --------------------------------------------------------------------------------------
# Normalisation (typed + voice)
# --------------------------------------------------------------------------------------

_FILLERS_RE = re.compile(r"\b(?:u+m+|u+h+|e+r+m*|h+m+|a+h+|o+h+)\b")

# Speech engines often turn "cart" into one of these.
_CART_MISHEARD = r"(?:card|cards|cat|cats|kart|court|chart|cart's|carts|cut|curt|cost)"
_PAYMENT_WORDS = (
    "declin", "debit", "credit", "pay", "refund", "charged", "failed", "expire",
    "saved card", "add card", "new card", "atm", "gift card",
)

_PHRASE_FIXES = [
    (r"\bwish\s+list\b", "wishlist"),
    (r"\bhead\s+phones?\b", "headphones"),
    (r"\bear\s+phones?\b", "earphones"),
    (r"\bear\s+buds?\b", "earbuds"),
    (r"\bwrist\s+watch(?:es)?\b", "wristwatch"),
    (r"\blip\s+stick\b", "lipstick"),
    (r"\bmoisturi[sz]er\b", "moisturizer"),
    (r"\bt\s+shirts?\b", "tshirt"),
    (r"\btrainers\b", "sneakers"),
    (r"\bfragrance\b", "perfume"),
    (r"\bperfumes\b", "perfume"),
]

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000}
_NUM_WORD_RE = re.compile(
    r"\b(?:(?:" + "|".join(list(_UNITS) + list(_TENS) + list(_SCALES)) + r")(?:\s+and)?\s*)+\b"
)


def _words_to_int(run: str) -> int | None:
    total = current = 0
    seen_any = False
    for w in run.replace("-", " ").split():
        if w == "and":
            continue
        if w in _UNITS:
            current += _UNITS[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred":
            current = (current or 1) * 100
        elif w in _SCALES:
            total += (current or 1) * _SCALES[w]
            current = 0
        else:
            return None
        seen_any = True
    return total + current if seen_any else None


def _replace_number_words(text: str) -> str:
    def repl(m: re.Match) -> str:
        run = m.group(0).strip()
        words = run.split()
        has_scale_or_tens = any(w in _SCALES or w in _TENS for w in words)
        followed_by_currency = bool(re.match(r"\s*(?:rupees?|rs\b|inr\b|₹)", text[m.end():]))
        if not (has_scale_or_tens or followed_by_currency):
            return m.group(0)  # leave bare "one"/"two" alone ("add the second one")
        n = _words_to_int(run)
        return f" {n} " if n is not None else m.group(0)

    return _NUM_WORD_RE.sub(repl, text)


def normalize_message(raw: str) -> str:
    """Lower-case and clean typed/spoken text so intent detection is reliable."""
    t = (raw or "").strip().lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = _FILLERS_RE.sub(" ", t)

    # "what's in my card/cat/court" → cart (voice mishearing), unless it's about payments
    if not any(w in t for w in _PAYMENT_WORDS):
        t = re.sub(rf"\b(in|into|inside)\s+(?:my|the|our)\s+{_CART_MISHEARD}\b", r"\1 my cart", t)
        t = re.sub(rf"\b(my|the|view|show|check|see|open)\s+{_CART_MISHEARD}\b", r"\1 cart", t) \
            if re.search(rf"\b(?:show|view|check|see|open|what|whats|what's)\b.*\b{_CART_MISHEARD}\b", t) else t

    for pat, rep in _PHRASE_FIXES:
        t = re.sub(pat, rep, t)

    # money: 5,000 / 1,00,000 → 5000 ; 5k → 5000 ; 2 thousand → 2000 ; five thousand → 5000
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    t = re.sub(
        r"(\d+(?:\.\d+)?)\s*(?:k|thousand)\b",
        lambda m: f"{int(float(m.group(1)) * 1000)}", t,
    )
    t = re.sub(
        r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?)\b",
        lambda m: f"{int(float(m.group(1)) * 100000)}", t,
    )
    t = _replace_number_words(t)
    t = re.sub(r"₹\s*", "", t)
    t = re.sub(r"\b(?:rupees?|rs\.?|inr)\b", " ", t)

    t = re.sub(r"[^\w\s<>+\-–.&']", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


# --------------------------------------------------------------------------------------
# Data class
# --------------------------------------------------------------------------------------

@dataclass
class ParsedIntent:
    kind: str = "general"  # search | offer | cart | wishlist | orders | compare | similar | cheaper | accessories | add_to_cart | smalltalk | unclear | general
    query: str = ""
    max_price: float | None = None
    min_price: float | None = None
    theme: str | None = None
    themes: list[str] = field(default_factory=list)
    concept: str | None = None
    sort: str | None = None
    terms: list[str] = field(default_factory=list)  # specific product words (not category words)
    offer_query: str | None = None
    product_index: int | None = None  # 1-based for "add the second one"
    action: str | None = None  # add_to_cart | compare | similar | cheaper | accessories | show_more
    domain: str | None = None
    raw: str = ""
    normalized: str = ""
    chips_hint: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------------------
# Detectors
# --------------------------------------------------------------------------------------

def _has_word(text: str, word: str) -> bool:
    """Whole-word match that tolerates simple plurals ("shoe" matches "shoes")."""
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?:s|es)?(?![a-z0-9])", text) is not None


def _parse_price(text: str) -> tuple[float | None, float | None]:
    """Expects text already passed through normalize_message (digits only, no ₹ / commas)."""
    lower = text
    min_price = max_price = None

    m = re.search(r"(?:between|from)\s*(\d+(?:\.\d+)?)\s*(?:and|to|-|–)\s*(\d+(?:\.\d+)?)", lower) \
        or re.search(r"\b(\d+(?:\.\d+)?)\s*(?:to|-|–)\s*(\d+(?:\.\d+)?)\b", lower)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        return min(a, b), max(a, b)

    m = re.search(
        r"(?:under|below|less than|lesser than|upto|up to|within|maximum|max|not more than|"
        r"at most|budget of|budget|cheaper than|no more than|<)\s*(\d+(?:\.\d+)?)", lower)
    if m:
        max_price = float(m.group(1))
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:or less|and below|or below|and under|or under|max|maximum)\b", lower)
        if m:
            max_price = float(m.group(1))

    m = re.search(
        r"(?:above|over|more than|at least|minimum|min|greater than|costlier than|>)\s*(\d+(?:\.\d+)?)", lower)
    if m:
        min_price = float(m.group(1))
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:or more|and above|or above|and over|plus|\+)", lower)
        if m:
            min_price = float(m.group(1))

    m = re.search(r"(?:around|about|approximately|approx|roughly)\s*(\d+(?:\.\d+)?)", lower)
    if m and max_price is None and min_price is None:
        v = float(m.group(1))
        min_price, max_price = round(v * 0.7), round(v * 1.3)

    return min_price, max_price


def _detect_theme(text: str) -> str | None:
    scores: dict[str, int] = {}
    for theme, kws in CATEGORY_THEMES.items():
        score = 0
        for kw in kws:
            if _has_word(text, kw):
                score += 2 if " " in kw else 1
        if score:
            scores[theme] = score
    if not scores:
        return None
    return max(scores, key=scores.get)


def _detect_concept(text: str) -> str | None:
    for name, spec in CONCEPTS.items():
        if any(_has_word(text, w) for w in spec["words"]):
            return name
    return None


def _detect_sort(text: str) -> str | None:
    for sort_name, phrases in SORT_WORDS:
        if any(_has_word(text, p) or p in text for p in phrases):
            return sort_name
    return None


_GENERIC_OFFER_WORDS = {
    "show", "some", "any", "the", "me", "festival", "festive", "active", "current", "latest",
    "best", "all", "hot", "today", "todays", "today's", "big", "great", "special", "live",
    "running", "ongoing", "available", "see", "what", "whats", "what's", "are", "is", "there",
    "list", "find", "get", "give", "under", "in", "from", "of", "on", "products", "product",
    "items", "item", "with", "and", "for", "a", "an", "to", "do", "you", "have", "i", "my",
}
_NAMED_FESTIVALS = (
    "diwali", "dussehra", "navratri", "holi", "eid", "christmas", "new year",
    "republic day", "independence day", "independence", "raksha bandhan", "ganesh", "pongal", "onam",
)


def _detect_offer(text: str) -> str | None:
    for fest in _NAMED_FESTIVALS:
        if _has_word(text, fest):
            return fest
    if not re.search(r"\b(?:offers?|sales?|dhamaka|campaigns?|festival deals?|festive deals?)\b", text) \
            and "festival" not in text:
        return None
    m = re.search(r"([a-z0-9][a-z0-9\s]{1,40}?)\s+(?:sale|offer|offers|dhamaka|campaign)", text)
    if m:
        words = [w for w in m.group(1).split() if w not in _GENERIC_OFFER_WORDS]
        if words:
            return " ".join(words)
    return "__all_active__"


def _ordinal_index(text: str) -> int | None:
    mapping = {
        "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
        "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "last": -1,
    }
    for word, idx in mapping.items():
        if re.search(rf"\b{word}\b", text):
            return idx
    m = re.search(r"\b(?:number|no|#)\s*(\d+)\b", text) or re.search(r"\bnumber\s+(\w+)\b", text)
    if m and m.group(1).isdigit():
        return int(m.group(1))
    for word, idx in (("one", 1), ("two", 2), ("three", 3)):
        if re.search(rf"\b(?:number|item|product)\s+{word}\b", text):
            return idx
    return None


def _search_terms(text: str) -> list[str]:
    """Specific product words left after removing stop-words, prices and numbers."""
    text = re.sub(r"\d+(?:\.\d+)?", " ", text)
    out = []
    for tok in re.findall(r"[a-z][a-z\-']*", text):
        tok = tok.strip("-'")
        if len(tok) < 3 or tok in STOPWORDS:
            continue
        out.append(tok)
    return out


# --------------------------------------------------------------------------------------
# Main parser
# --------------------------------------------------------------------------------------

_REFINE_STARTERS = (
    "under", "below", "above", "over", "less than", "more than", "within", "upto", "up to",
    "between", "cheaper", "only", "also", "and", "what about", "how about", "with", "in ",
)
_BROWSE_WORDS = ("show", "find", "search", "looking", "list", "display", "products", "product", "items", "buy", "recommend", "suggest", "some")


def parse_intent(message: str, context: dict[str, Any] | None = None) -> ParsedIntent:
    """
    Parse a typed/spoken message into a structured intent.
    `context` may include: theme, domain, max_price, offer_query, product_ids, had_results
    """
    ctx = context or {}
    raw = (message or "").strip()
    lower = normalize_message(raw)
    intent = ParsedIntent(raw=raw, normalized=lower)

    if not lower or not re.search(r"[a-z0-9]", lower):
        intent.kind = "unclear"
        return intent
    if GREETING_RE.match(lower):
        intent.kind = "smalltalk"
        return intent

    has_add = any(w in lower for w in ("add to cart", "add it", "add this", "add that", "add the", "add number"))

    # --- Cart / account ---
    if not has_add and re.search(r"\b(?:cart|basket)\b", lower) and not re.search(r"\b(?:abandon|empty my|clear)\b", lower):
        intent.kind = "cart"
        return intent
    if "wishlist" in lower or "saved items" in lower:
        intent.kind = "wishlist"
        return intent
    if re.search(r"\b(?:my orders?|track (?:my )?order|order status|where(?:'s| is) my order|order history|recent orders?)\b", lower):
        intent.kind = "orders"
        return intent

    # --- Add to cart by position ---
    if has_add:
        intent.kind = "add_to_cart"
        intent.action = "add_to_cart"
        intent.product_index = _ordinal_index(lower)
        return intent

    def _follow(kind: str) -> ParsedIntent:
        intent.kind = kind
        intent.action = kind
        intent.theme = ctx.get("theme")
        intent.domain = ctx.get("domain")
        return intent

    # --- Follow-up recommendation actions (chips) ---
    if any(p in lower for p in ("compare these", "compare products", "compare them", "compare the")):
        return _follow("compare")
    if any(p in lower for p in ("cheaper alternative", "cheaper option", "lower price", "less expensive", "budget option", "cheaper one")) \
            or lower in ("cheaper", "show cheaper"):
        _follow("cheaper")
        intent.max_price = ctx.get("max_price")
        return intent
    if any(p in lower for p in ("matching accessor", "matching item", "complement", "you may also", "what about accessor", "recommend matching")):
        return _follow("accessories")
    if any(p in lower for p in ("similar product", "show similar", "more like these", "more like this", "similar items", "similar to")):
        return _follow("similar")
    if any(p in lower for p in ("show more", "more products", "see more", "show me more", "more options")):
        intent.kind = "search"
        intent.action = "show_more"
        intent.theme = ctx.get("theme")
        intent.domain = ctx.get("domain")
        intent.max_price = ctx.get("max_price")
        intent.min_price = ctx.get("min_price")
        intent.offer_query = ctx.get("offer_query")
        intent.query = ctx.get("query") or ""
        intent.terms = _search_terms(intent.query)
        return intent

    # --- Offer / campaign ---
    offer_q = _detect_offer(lower)
    if offer_q:
        intent.kind = "offer"
        intent.offer_query = offer_q
        intent.min_price, intent.max_price = _parse_price(lower)
        return intent

    # --- FAQ-style questions go to the general (LLM / FAQ) path ---
    theme = _detect_theme(lower)
    concept = _detect_concept(lower)
    min_p, max_p = _parse_price(lower)
    if any(w in lower for w in FAQ_WORDS) and not (theme or concept or min_p is not None or max_p is not None):
        intent.kind = "general"
        return intent

    sort = _detect_sort(lower)
    terms = _search_terms(lower)
    # Words that already express a theme / concept / sort are not "specific" product terms
    sort_phrase_words = {w for _, ps in SORT_WORDS for p in ps for w in p.replace("-", " ").split()}
    specific = [
        t for t in terms
        if t not in GENERIC_CATEGORY_WORDS and t not in sort_phrase_words
        and not any(t == w or t == w + "s" for spec in CONCEPTS.values() for w in spec["words"])
    ]

    # --- Refinement of the previous search ("under 1000", "cheaper", "only in beauty") ---
    # Context is inherited ONLY for short refinements that don't name their own subject,
    # and only when the previous turn actually returned products.
    is_browse = any(w in lower for w in _BROWSE_WORDS)
    is_refinement = (
        (min_p is not None or max_p is not None)
        and not theme and not concept and not specific and not is_browse
        and lower.startswith(_REFINE_STARTERS)
    )
    if is_refinement and ctx.get("theme") and ctx.get("had_results"):
        theme = ctx.get("theme")

    themes: list[str] = []
    if concept:
        themes = list(CONCEPTS[concept]["themes"])
        if theme and theme not in themes:
            themes.insert(0, theme)
    elif theme:
        themes = [theme]

    intent.theme = themes[0] if themes else None
    intent.themes = themes
    intent.concept = concept
    intent.min_price, intent.max_price = min_p, max_p
    intent.sort = sort
    intent.terms = specific
    intent.domain = DOMAIN_OF_THEME.get(intent.theme) if intent.theme else None

    has_signal = bool(themes or specific or concept or sort or min_p is not None or max_p is not None or is_browse)
    if has_signal:
        intent.kind = "search"
        intent.query = " ".join(specific)
        return intent

    # Nothing shopping-related recognised
    if len(terms) <= 1 and len(lower) <= 3:
        intent.kind = "unclear"
        return intent
    intent.kind = "general"
    return intent


# --------------------------------------------------------------------------------------
# Context + chips
# --------------------------------------------------------------------------------------

FOLLOW_UP_KINDS = {"similar", "cheaper", "accessories", "compare"}


def build_context_update(intent: ParsedIntent, products: list[dict]) -> dict[str, Any]:
    """
    Merge intent + results into conversation context for the next turn.
    Theme/domain are only remembered when the turn actually returned products, so an
    empty or failed search can never poison the next one.
    """
    ids = [p["id"] for p in products if p.get("id") is not None]
    had = bool(ids)
    return {
        "theme": intent.theme if had else None,
        "domain": (intent.domain or (DOMAIN_OF_THEME.get(intent.theme) if intent.theme else None)) if had else None,
        "max_price": intent.max_price if had else None,
        "min_price": intent.min_price if had else None,
        "offer_query": intent.offer_query if had else None,
        "query": intent.query if had else "",
        "product_ids": ids,
        "kind": intent.kind,
        "had_results": had,
    }


def contextual_suggestions(intent: ParsedIntent, products: list[dict], categories: list[str] | None = None) -> list[str]:
    if not products:
        if categories:
            return [f"Show {c} products" for c in categories[:3]] + ["Show festival offers"]
        return [
            "Show festival offers",
            "Show me products under ₹500",
            "Show grocery products",
            "What's in my cart?",
        ]
    chips: list[str] = []
    if len(products) >= 2:
        chips.append("Compare these products")
    chips.append("Show similar products")
    chips.append("Cheaper alternatives")
    if intent.theme or intent.domain:
        chips.append("Matching accessories")
    if intent.kind == "search" and intent.max_price:
        chips.append("Show more products")
    out, seen = [], set()
    for c in chips:
        if c not in seen:
            seen.add(c)
            out.append(c)
        if len(out) >= 4:
            break
    return out
