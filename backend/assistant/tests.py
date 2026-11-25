"""Regression tests built from real garbage replies seen in the chat (typed + voice)."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from catalog.models import Category, Product
from shop.models import CartItem

from .intent import normalize_message, parse_intent
from .llm import simple_keyword_fallback

User = get_user_model()


@override_settings(LLM_API_KEY="")
class AssistantUnderstandingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.seller = User.objects.create_user(email="s@x.com", password="pw12345678", name="Seller")
        cls.cust = User.objects.create_user(email="c@x.com", password="pw12345678", name="Cust")
        cats = {n: Category.objects.get_or_create(slug=s, defaults={"name": n})[0] for n, s in [
            ("Electronics", "electronics"), ("Home & Living", "home-living"), ("Grocery", "grocery"),
            ("Beauty", "beauty"), ("Sports", "sports"), ("Books", "books")]}
        def mk(name, cat, price, stock=10):
            return Product.objects.create(seller=cls.seller, category=cats[cat], name=name, price=price, stock=stock)
        mk("Wireless Bluetooth Headphones", "Electronics", 1499)
        mk("Decorative Indoor Plant", "Home & Living", 399, 2)
        cls.mug = mk("Ceramic Coffee Mug", "Home & Living", 249)
        mk("Premium Almonds 250g", "Grocery", 249)
        mk("Green Tea 100g", "Grocery", 179)
        mk("Matte Liquid Lipstick Set", "Beauty", 599)
        mk("Fitness Jump Rope", "Sports", 299)
        mk("Atomic Habits", "Books", 499)
        cls.plant = Product.objects.get(name="Decorative Indoor Plant")
        CartItem.objects.create(user=cls.cust, product=cls.plant, quantity=1)

    def ask(self, text, user=None, ctx=None, ids=None):
        return simple_keyword_fallback(text, user=user, product_ids=ids, conversation_context=ctx)

    def names(self, r):
        return {p["name"] for p in r["products"]}

    # --- normalisation ---
    def test_voice_normalisation(self):
        self.assertEqual(normalize_message("what's in my card"), "what's in my cart")
        self.assertIn("under 5000", normalize_message("Show me products under five thousand rupees"))
        self.assertIn("under 1000", normalize_message("um show uh fitness under 1k"))
        self.assertIn("5000", normalize_message("under ₹5,000"))
        self.assertEqual(parse_intent("my card was declined").kind, "general")  # payment, not cart

    # --- the exact failures from the screenshot ---
    def test_cart_typos_are_cart(self):
        for t in ("What's in my card", "What's in my cat", "what's in my cart?"):
            r = self.ask(t, user=self.cust)
            self.assertIn("1 item in your cart", r["reply"], t)
            self.assertEqual(self.names(r), {"Decorative Indoor Plant"})

    def test_budget_without_category_does_not_inherit_garbage(self):
        poisoned = {"theme": "accessories", "domain": "fashion", "had_results": True}
        r = self.ask("Show some product under 5,000 rupees", ctx=poisoned)
        self.assertGreater(len(r["products"]), 3)
        self.assertNotIn("accessories", r["reply"])
        r = self.ask("Show me some products under 5,000 rupees")
        self.assertGreater(len(r["products"]), 3)

    def test_healthy_products(self):
        r = self.ask("Show some healthy products")
        self.assertTrue({"Premium Almonds 250g", "Green Tea 100g"} <= self.names(r))
        self.assertNotIn("trouble", r["reply"])

    def test_decorative_products(self):
        r = self.ask("Show some decorative products")
        self.assertEqual(self.names(r), {"Decorative Indoor Plant", "Ceramic Coffee Mug"})
        self.assertNotIn("(s)", r["reply"])

    def test_cheaper_alternatives_for_cart_item_ignores_stale_context(self):
        r = self.ask("Cheaper alternatives", user=self.cust, ids=[self.plant.id],
                     ctx={"theme": "accessories", "domain": "fashion"})
        self.assertEqual(self.names(r), {"Ceramic Coffee Mug"})

    # --- voice phrasing ---
    def test_spoken_budget(self):
        r = self.ask("show me fitness products under one thousand rupees")
        self.assertEqual(self.names(r), {"Fitness Jump Rope"})

    def test_specific_product_and_typo(self):
        self.assertIn("Matte Liquid Lipstick Set", self.names(self.ask("show me lip stick")))
        self.assertIn("Matte Liquid Lipstick Set", self.names(self.ask("lipstic please")))
        self.assertIn("Wireless Bluetooth Headphones", self.names(self.ask("head phones under 2000")))

    def test_refinement_keeps_subject_only_when_short(self):
        ctx = {"theme": "grocery", "had_results": True}
        r = self.ask("under 200", ctx=ctx)
        self.assertEqual(self.names(r), {"Green Tea 100g"})

    def test_cheapest_sort(self):
        r = self.ask("cheapest grocery products")
        self.assertEqual(r["products"][0]["name"], "Green Tea 100g")

    # --- honesty: never off-topic filler ---
    def test_unknown_product_is_honest(self):
        r = self.ask("show me a wireless charger")
        self.assertEqual(r["products"], [])
        self.assertIn("couldn't find", r["reply"])
        self.assertIn("Grocery", r["reply"])

    def test_budget_too_low_shows_closest(self):
        r = self.ask("books under 100")
        self.assertIn("closest", r["reply"])
        self.assertEqual(self.names(r), {"Atomic Habits"})

    def test_garbled_voice_is_unclear(self):
        self.assertIn("didn't catch", self.ask("uh")["reply"])
        self.assertEqual(self.ask("???")["products"], [])

    def test_starter_chips_work(self):
        self.assertNotIn("couldn't find an active offer", self.ask("Show festival offers")["reply"])
        self.assertTrue(self.ask("Show Home & Living products")["products"])
