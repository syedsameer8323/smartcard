"""
LLM orchestration with tool-calling against live SmartCart data.
Uses the OpenAI-compatible API so you can point at OpenAI, Groq, OpenRouter, etc.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from django.conf import settings

from .tools import TOOL_SCHEMAS, run_tool, smart_search, available_categories
from .intent import parse_intent, build_context_update, contextual_suggestions, FOLLOW_UP_KINDS

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are SmartCart AI, the intelligent shopping assistant for the SmartCart e-commerce platform (India, prices in ₹ INR).

Your capabilities:
- Search and recommend real products from the live catalog (never invent products, prices, or stock).
- For ANY product request (e.g. healthy food, gifts, fitness, beauty, budget finds) you MUST call search_products or search_by_offer — do not answer from memory.
- Map natural language to tools: "healthy" → search query keywords like rice, oats, protein, organic; "gift" → search popular items; always pass useful query strings.
- Help with cart, wishlist, and order status for logged-in customers.
- Suggest complementary items, cheaper alternatives, and similar products using recommend_related with product_ids from this chat.
- Compare products the customer has already seen using compare_products with their numeric ids.
- Explain offers, shipping, payments, refunds, and cancellation policies.

Hard rules:
1. ALWAYS call tools for any product, cart, wishlist, order, offer, or category data. Never fabricate.
2. When tools return products, write ONE short intro sentence only (e.g. 'Here are fitness products under ₹5,000.'). Do NOT list product names, prices, tables, markdown, or URLs — the UI shows product cards.
3. Never use markdown tables. Prefer short paragraphs or simple bullet lines starting with "• ".
4. Currency is Indian Rupees (₹). Format prices like ₹59,999.
5. Read the AUTH STATUS line carefully. If the user IS authenticated, call get_cart / get_wishlist / get_orders immediately when asked — do NOT ask them to sign in. If they are a guest, then ask them to sign in for cart/orders/wishlist.
6. For follow-ups like "Compare these options", "Cheaper alternatives", "Matching accessories", "Show similar products", you MUST call recommend_related or compare_products with the product ids listed in RECENT PRODUCT IDS (or from earlier tool results). Never ignore these intents.
7. After showing products, suggest 2–4 short follow-up chips.
8. You may answer general FAQ topics (tracking, refunds, COD, coupons) without tools.
9. Do not greet the user again mid-conversation. Do not repeat the welcome message.
"""

FAQ_FALLBACK = (
    "I can help you find products, compare options, check your cart, or answer questions about "
    "orders, payments, and offers. Try asking something like “Find a programming laptop under ₹60,000”."
)

# Map chip labels → explicit tool intents (expanded before the LLM runs)
_CHIP_INTENTS = {
    "compare these options": "compare",
    "compare products": "compare",
    "cheaper alternatives": "cheaper",
    "show cheaper options": "cheaper",
    "matching accessories": "accessories",
    "recommend matching items": "accessories",
    "show similar products": "similar",
    "similar products": "similar",
}


def expand_suggestion_intent(message: str, product_ids: list[int] | None) -> str | None:
    """
    If the user clicked a suggestion chip, rewrite it into an explicit instruction
    that forces the correct tool call with product ids.
    """
    lower = (message or "").strip().lower()
    intent = _CHIP_INTENTS.get(lower)
    if not intent:
        # partial match
        for key, val in _CHIP_INTENTS.items():
            if key in lower:
                intent = val
                break
    if not intent:
        return None

    ids = [int(x) for x in (product_ids or []) if x]
    id_str = ", ".join(str(i) for i in ids) if ids else "the product ids from the previous assistant message"

    if intent == "compare":
        return (
            f"Compare these products side by side using the compare_products tool with product_ids=[{id_str}]. "
            "Summarize differences briefly; do not invent products."
        )
    if intent == "cheaper":
        return (
            f"Find cheaper alternatives using recommend_related with mode='cheaper' and product_ids=[{id_str}]. "
            "Exclude the original products. Use live catalog prices only."
        )
    if intent == "accessories":
        return (
            f"Find matching accessories / complementary products using recommend_related with mode='accessories' "
            f"and product_ids=[{id_str}]. Do not repeat the same products."
        )
    if intent == "similar":
        return (
            f"Show similar products using recommend_related with mode='similar' and product_ids=[{id_str}]. "
            "Exclude the original products."
        )
    return None


def _auth_status_line(user) -> str:
    if user is not None and getattr(user, "is_authenticated", False):
        name = getattr(user, "name", "") or ""
        email = getattr(user, "email", "") or ""
        return (
            f"AUTH STATUS: The customer is LOGGED IN as {name} ({email}). "
            "You MUST call get_cart / get_wishlist / get_orders when they ask — "
            "do NOT tell them to sign in."
        )
    return (
        "AUTH STATUS: Guest (not logged in). "
        "For cart, wishlist, or orders, politely ask them to sign in."
    )


def _product_ids_line(product_ids: list[int] | None) -> str:
    ids = [int(x) for x in (product_ids or []) if x]
    if not ids:
        return "RECENT PRODUCT IDS: (none yet in this turn)"
    return f"RECENT PRODUCT IDS: {ids} — use these ids for compare / similar / cheaper / accessories tools."


def _client():
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("Install the openai package: pip install openai") from exc

    api_key = getattr(settings, "LLM_API_KEY", "") or ""
    base_url = getattr(settings, "LLM_BASE_URL", "") or None
    if not api_key:
        raise RuntimeError(
            "LLM_API_KEY is not configured. Set it in backend/.env (e.g. a Groq or OpenAI key)."
        )
    kwargs = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)


def _model_name() -> str:
    return getattr(settings, "LLM_MODEL", "llama-3.3-70b-versatile") or "llama-3.3-70b-versatile"


def _extract_products_from_tool_results(tool_results: list[dict]) -> list[dict]:
    seen = set()
    products = []
    for tr in tool_results:
        payload = tr.get("result") or {}
        for key in ("products", "items"):
            for p in payload.get(key) or []:
                if not isinstance(p, dict) or "id" not in p:
                    continue
                pid = p["id"]
                if pid in seen:
                    continue
                seen.add(pid)
                products.append(p)
        if "product" in payload and isinstance(payload["product"], dict):
            p = payload["product"]
            if p.get("id") not in seen:
                seen.add(p["id"])
                products.append(p)
    return products[:12]


def _suggest_chips(user_text: str, products: list[dict]) -> list[str]:
    chips = []
    lower = (user_text or "").lower()
    if products:
        if len(products) >= 2:
            chips.append("Compare these options")
        chips.append("Show similar products")
        chips.append("Cheaper alternatives")
        chips.append("Matching accessories")
    else:
        chips.extend(
            [
                "Find laptops under ₹60,000",
                "Show festival offers",
                "What's in my cart?",
                "Recommend something for me",
            ]
        )
    if "cart" in lower:
        chips = ["Matching accessories", "Show festival offers"] + chips
    out, seen = [], set()
    for c in chips:
        if c not in seen:
            seen.add(c)
            out.append(c)
        if len(out) >= 4:
            break
    return out


def _strip_noisy_markdown(text: str) -> str:
    """Remove markdown tables and raw image/link dumps that break the chat UI."""
    if not text:
        return text
    # Drop markdown table lines
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            continue
        if re.match(r"^\|?[\s:-]+\|", stripped):
            continue
        lines.append(line)
    text = "\n".join(lines)
    # Soften raw markdown images/links into plain text
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text)
    # Collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()





def _money(n) -> str:
    return f"₹{float(n):,.0f}"


def _price_phrase(intent) -> str:
    lo, hi = intent.min_price, intent.max_price
    if lo is not None and hi is not None:
        return f" between {_money(lo)} and {_money(hi)}"
    if hi is not None:
        return f" under {_money(hi)}"
    if lo is not None:
        return f" above {_money(lo)}"
    return ""


def _subject(intent) -> str:
    from .intent import CONCEPTS
    if intent.concept:
        return CONCEPTS[intent.concept]["label"]
    if intent.terms:
        return " ".join(intent.terms)
    themes = intent.themes or ([intent.theme] if intent.theme else [])
    return " & ".join(themes)


def _label(intent, n: int, with_price: bool = True) -> str:
    prefix = {"price_asc": "lowest-priced ", "price_desc": "premium ", "discount": "discounted ", "new": "latest "}.get(intent.sort or "", "")
    subj = _subject(intent)
    noun = "product" if n == 1 else "products"
    return f"{prefix}{subj + ' ' if subj else ''}{noun}" + (_price_phrase(intent) if with_price else "")


def _not_found(intent, categories: list[str]) -> str:
    subj = _subject(intent)
    what = f"“{subj}”" if intent.terms and not intent.concept else (f"{subj} " if subj else "")
    msg = f"I couldn't find any {what}products{_price_phrase(intent)} in our catalog right now."
    if categories:
        msg += f" Here's what we currently have: {', '.join(categories)}."
    return msg


def resolve_intent_with_tools(intent, user=None, product_ids=None, domain=None):
    """
    Deterministic, grounded answers for everything we can understand without an LLM:
    account data, offers, follow-ups, and searches by product word / category / concept /
    budget. Open-ended or policy questions return handled=False for the LLM.

    Results are always honest: no match → a clear message listing real categories,
    never a made-up or off-topic product.
    """
    products, related, reply = [], [], None
    pids = list(product_ids or [])
    kind = intent.kind

    def out(reply, products=None, related=None, **extra):
        return {"reply": reply, "products": products or [], "related": related or [], "handled": True, **extra}

    if kind == "unclear":
        return out(
            "Sorry, I didn't catch that. Try something like “show fitness products under ₹1,000” "
            "or “what's in my cart?”.",
            chips=["Show me products under ₹500", "Show grocery products", "Show festival offers", "What's in my cart?"],
        )
    if kind == "smalltalk":
        return out(
            "Happy to help! Tell me what you're looking for — a category, a product, or a budget.",
            chips=["Show me products under ₹500", "Show festival offers", "Show healthy products", "What's in my cart?"],
        )

    # --- Account data ---
    if kind == "cart":
        result = run_tool("get_cart", {}, user=user)
        if result.get("error"):
            return out("Please sign in to view your cart.")
        products = result.get("items") or []
        total = result.get("cart_total", 0)
        return out(
            f"You have {len(products)} item{'s' if len(products) != 1 else ''} in your cart (total {_money(total)})."
            if products else "Your cart is empty. Looking for recommendations?",
            products,
        )

    if kind == "wishlist":
        result = run_tool("get_wishlist", {}, user=user)
        if result.get("error"):
            return out("Please sign in to view your wishlist.")
        products = result.get("items") or []
        return out(
            f"You have {len(products)} item{'s' if len(products) != 1 else ''} in your wishlist." if products else "Your wishlist is empty.",
            products,
        )

    if kind == "orders":
        result = run_tool("get_orders", {}, user=user)
        if result.get("error"):
            return out("Please sign in to view your orders.")
        orders = result.get("orders") or []
        if not orders:
            return out("You have no orders yet.")
        lines = [f"• {o['code']} — {_money(o['total'])} ({o['payment_status']})" for o in orders[:5]]
        return out("Here are your recent orders:\n" + "\n".join(lines))

    # --- Named campaign/offer ---
    if kind == "offer":
        result = run_tool("search_by_offer", {
            "offer_query": intent.offer_query or "",
            "max_price": intent.max_price,
            "min_price": intent.min_price,
            "limit": 12,
        }, user=user)
        products = result.get("products") or []
        offers = result.get("offers_matched") or []
        if products:
            names = ", ".join(o["name"] for o in offers[:2]) or "the active sale"
            return out(f"Here {'is' if len(products) == 1 else 'are'} {len(products)} product{'s' if len(products) != 1 else ''} in {names}.", products)
        active = run_tool("get_active_offers", {}, user=user).get("offers") or []
        if not active:
            return out("There are no active festival offers right now. Check back soon!")
        names = ", ".join(o["name"] for o in active[:4])
        if intent.offer_query and intent.offer_query != "__all_active__":
            return out(f"I couldn't find an active offer called “{intent.offer_query}”. Active offers right now: {names}.")
        return out(f"Active offers are running ({names}), but none have in-stock products matching that budget.")

    # --- Chip follow-ups that need product_ids ---
    if kind in FOLLOW_UP_KINDS:
        if not pids:
            return out(
                "Show me some products first, then I can compare them or find similar and cheaper ones.",
                chips=["Show me products under ₹500", "Show healthy products", "Show beauty products"],
            )
        if kind == "compare":
            products = run_tool("compare_products", {"product_ids": pids}, user=user).get("products") or []
            return out("Here's a quick comparison of those products." if products else "I couldn't compare those products.", products)
        result = run_tool("recommend_related", {
            "product_ids": pids, "mode": kind,
            "domain": domain or intent.domain or intent.theme,
            "theme": intent.theme, "limit": 6,
        }, user=user)
        products = result.get("products") or []
        labels = {"similar": "similar products", "cheaper": "cheaper alternatives", "accessories": "matching items"}
        if products:
            return out(f"Here are {labels.get(kind, 'recommendations')}.", products)
        empty = {
            "cheaper": "Good news — what you're looking at is already among the lowest-priced options in its category.",
            "similar": "I couldn't find other similar products in stock right now.",
            "accessories": "I couldn't find matching items for those products right now.",
        }
        return out(empty.get(kind, "No matching recommendations right now."))

    if kind == "add_to_cart":
        idx = intent.product_index
        if idx and pids:
            try:
                pid = pids[-1] if idx == -1 else pids[idx - 1]
                p = run_tool("get_product_details", {"product_id": pid}, user=user).get("product")
                if p:
                    return out(f'Use the + button on "{p["name"]}" to add it to your cart.', [p], add_product_id=pid)
            except (IndexError, TypeError, KeyError):
                pass
        return out("Tap the + on a product card to add it, or tell me which one (e.g. “add the second one”).")

    # --- Search: product words, categories, concepts, budgets, sorting ---
    if kind == "search":
        themes = list(intent.themes or ([intent.theme] if intent.theme else []))
        exclude = pids if intent.action == "show_more" else None
        res = smart_search(
            terms=intent.terms, themes=themes,
            min_price=intent.min_price, max_price=intent.max_price,
            sort=intent.sort, limit=8, exclude_ids=exclude,
        )
        products = res["products"]
        if res.get("terms"):
            intent.terms = res["terms"]  # typo-corrected words, used in wording + context

        if products:
            reply = f"Here {'is' if len(products) == 1 else 'are'} {len(products)} {_label(intent, len(products))}."
            if res["strategy"] != "browse" and not intent.concept and len(themes) <= 1:
                rel = run_tool("recommend_related", {
                    "product_ids": [p["id"] for p in products[:4]],
                    "mode": "similar", "domain": intent.domain or intent.theme,
                    "theme": intent.theme, "limit": 4,
                }, user=user)
                shown = {p["id"] for p in products}
                related = [r for r in (rel.get("products") or []) if r.get("id") not in shown][:4]
            return out(reply, products, related)

        # Nothing matched. If the budget is the blocker, show the closest options above it.
        if intent.max_price is not None:
            near = smart_search(terms=intent.terms, themes=themes, min_price=intent.max_price, sort="price_asc", limit=4)["products"]
            if near:
                return out(
                    f"I couldn't find any {_label(intent, 2, with_price=False)}{_price_phrase(intent)}. "
                    f"The closest options start at {_money(near[0]['sale_price'])}:",
                    near,
                )
        cats = available_categories()
        return out(
            _not_found(intent, cats),
            categories=cats,
            needs_llm=bool(intent.terms and not intent.concept),
        )

    # Everything else (policies, how-to, open-ended chat) → LLM
    return {"handled": False, "products": [], "related": [], "reply": None}


def _pack(intent, resolved, ctx) -> dict[str, Any]:
    """Turn a deterministic resolution into the API result shape."""
    products = resolved.get("products") or []
    new_ctx = build_context_update(intent, products)
    if products and intent.kind in FOLLOW_UP_KINDS:
        # follow-ups keep the subject of the products being refined
        new_ctx["theme"] = new_ctx["theme"] or ctx.get("theme")
        new_ctx["domain"] = new_ctx["domain"] or ctx.get("domain")
    suggestions = resolved.get("chips") or contextual_suggestions(intent, products, resolved.get("categories"))
    return {
        "reply": resolved.get("reply") or "",
        "products": products[:8],
        "related": (resolved.get("related") or [])[:4],
        "suggestions": suggestions,
        "context": new_ctx,
        "tool_trace": [],
    }


def run_assistant(
    messages: list[dict[str, Any]],
    user=None,
    product_ids: list[int] | None = None,
    conversation_context: dict | None = None,
    max_tool_rounds: int = 4,
) -> dict[str, Any]:
    """Deterministic intent resolution first; LLM tool-calling only when it adds value."""
    ctx = dict(conversation_context or {})
    last_user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    intent = parse_intent(last_user, context=ctx)
    pids = list(product_ids or ctx.get("product_ids") or [])

    resolved = resolve_intent_with_tools(intent, user=user, product_ids=pids, domain=ctx.get("domain"))
    deterministic = _pack(intent, resolved, ctx) if resolved.get("handled") else None
    if deterministic and not resolved.get("needs_llm"):
        return deterministic

    # From here: either an open-ended message, or a search with no catalog match where the
    # LLM may understand the intent better ("something for a wedding"). Failures never
    # surface as raw errors — we fall back to the deterministic answer.
    def fallback_reply():
        if deterministic:
            return deterministic
        cats = available_categories()
        return {
            "reply": (
                "I couldn't process that right now. You can ask me about products, offers, "
                "your cart or orders — for example “show fitness products under ₹1,000”."
            ),
            "products": [],
            "related": [],
            "suggestions": contextual_suggestions(intent, [], cats),
            "context": build_context_update(intent, []),
            "tool_trace": [],
        }

    try:
        client = _client()
    except Exception:  # noqa: BLE001 — no key / package missing
        return fallback_reply()
    model = _model_name()

    if messages and messages[-1].get("role") == "user":
        expanded = expand_suggestion_intent(messages[-1].get("content") or "", pids)
        if expanded:
            messages = list(messages)
            messages[-1] = {**messages[-1], "content": expanded}

    ctx_line = ""
    if ctx.get("had_results"):
        ctx_line = (
            f"\nACTIVE CONTEXT: theme={ctx.get('theme')}, domain={ctx.get('domain')}, "
            f"max_price={ctx.get('max_price')}, offer={ctx.get('offer_query')}."
        )
    system = SYSTEM_PROMPT + "\n\n" + _auth_status_line(user) + "\n" + _product_ids_line(pids) + ctx_line

    api_messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        role, content = m.get("role"), m.get("content") or ""
        if role in ("user", "assistant") and content:
            api_messages.append({"role": role, "content": content})

    tool_trace: list[dict] = []
    collected_products: list[dict] = []

    for _round in range(max_tool_rounds):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=api_messages,
                tools=TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=0.3,
                max_tokens=1200,
            )
        except Exception:  # noqa: BLE001
            logger.exception("LLM request failed")
            return fallback_reply()

        msg = response.choices[0].message
        if msg.tool_calls:
            api_messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                    for tc in msg.tool_calls
                ],
            })
            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name in ("recommend_related", "compare_products") and not args.get("product_ids") and pids:
                    args["product_ids"] = list(pids)
                result = run_tool(name, args, user=user)
                tool_trace.append({"tool": name, "args": args, "result": result})
                collected_products.extend(_extract_products_from_tool_results([{"result": result}]))
                api_messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "content": json.dumps(result, default=str)[:12000],
                })
            continue

        seen, products = set(), []
        for p in collected_products:
            pid = p.get("id")
            if pid is None or pid in seen:
                continue
            seen.add(pid)
            products.append(p)

        # The LLM was only consulted to rescue an empty search: accept it only if it found real
        # products; otherwise keep the honest deterministic "not found" answer.
        if deterministic and not products:
            return deterministic

        reply = _strip_noisy_markdown((msg.content or "").strip()) or FAQ_FALLBACK
        new_ctx = build_context_update(intent, products)
        return {
            "reply": reply,
            "products": products[:8],
            "related": [],
            "suggestions": contextual_suggestions(intent, products),
            "context": new_ctx,
            "tool_trace": tool_trace if settings.DEBUG else [],
        }

    return fallback_reply()


def simple_keyword_fallback(
    text: str,
    user=None,
    product_ids: list[int] | None = None,
    conversation_context: dict | None = None,
) -> dict[str, Any]:
    """No LLM configured: use the same deterministic engine, so behaviour is identical."""
    ctx = dict(conversation_context or {})
    intent = parse_intent(text, context=ctx)
    pids = list(product_ids or ctx.get("product_ids") or [])
    resolved = resolve_intent_with_tools(intent, user=user, product_ids=pids, domain=ctx.get("domain"))
    if resolved.get("handled"):
        return _pack(intent, resolved, ctx)
    return {
        "reply": FAQ_FALLBACK,
        "products": [],
        "related": [],
        "suggestions": contextual_suggestions(intent, [], available_categories()),
        "context": build_context_update(intent, []),
    }
