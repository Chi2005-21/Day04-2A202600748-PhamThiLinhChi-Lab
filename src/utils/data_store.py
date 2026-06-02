from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from core.schemas import OrderLineInput, ProductRecord


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    compact = re.sub(r"[^a-zA-Z0-9]+", " ", stripped.lower())
    return re.sub(r"\s+", " ", compact).strip()


class OrderDataStore:
    """
    Production-grade data store for the OrderDesk agent.
    Handles product lookup, discount simulation, order calculation and persistence.
    """

    CATEGORY_ALIASES: dict[str, str] = {
        "laptop": "laptop",
        "notebook": "laptop",
        "may tinh xach tay": "laptop",
        "monitor": "monitor",
        "man hinh": "monitor",
        "screen": "monitor",
        "display": "monitor",
        "mouse": "mouse",
        "chuot": "mouse",
        "keyboard": "keyboard",
        "ban phim": "keyboard",
        "headphone": "headphone",
        "headphones": "headphone",
        "tai nghe": "headphone",
        "earphone": "headphone",
        "dock": "dock",
        "hub": "dock",
        "storage": "storage",
        "ssd": "storage",
        "o cung": "storage",
        "stand": "stand",
        "gia do": "stand",
        "webcam": "webcam",
        "camera": "webcam",
    }

    def __init__(self, data_dir: Path, output_dir: Path, *, today: str | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.today = today or "2026-06-01"

        raw = json.loads((self.data_dir / "products.json").read_text(encoding="utf-8"))
        self.products: list[ProductRecord] = [ProductRecord(**item) for item in raw]
        self.product_index: dict[str, ProductRecord] = {p.product_id: p for p in self.products}

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def build_detail_token(product_ids: list[str]) -> str:
        key = "|".join(sorted(product_ids))
        return "DET-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10].upper()

    def validate_detail_token(self, product_ids: list[str], token: str) -> bool:
        return token == self.build_detail_token(product_ids)

    def _canonicalize_category(self, value: str | None) -> str | None:
        if not value:
            return None
        norm = _normalize(value)
        return self.CATEGORY_ALIASES.get(norm, norm)

    # ------------------------------------------------------------------ tools

    def list_products(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        max_unit_price: int | None = None,
        required_tags: list[str] | None = None,
        in_stock_only: bool = True,
        limit: int = 8,
    ) -> list[dict]:
        norm_query = _normalize(query or "")
        query_terms = [t for t in norm_query.split() if t and not t.isdigit() and len(t) > 1]
        wanted_category = self._canonicalize_category(category)
        wanted_tags = {_normalize(t) for t in (required_tags or []) if t.strip()}

        results: list[tuple[int, int, str, dict]] = []

        for p in self.products:
            if in_stock_only and p.stock <= 0:
                continue
            if wanted_category and p.category != wanted_category:
                continue
            if max_unit_price is not None and p.unit_price > max_unit_price:
                continue

            haystack = _normalize(" ".join([p.name, p.brand, p.category, p.description, *p.tags]))
            score = 0
            matched: list[str] = []

            for term in query_terms:
                if term in haystack:
                    score += 2
                    matched.append(term)

            for tag in wanted_tags:
                if tag in haystack:
                    score += 3
                    matched.append(tag)
                else:
                    score -= 1

            if wanted_category:
                score += 3

            if query_terms and not matched:
                continue

            results.append((
                score,
                p.stock,
                p.product_id,
                {
                    "product_id": p.product_id,
                    "name": p.name,
                    "brand": p.brand,
                    "category": p.category,
                    "unit_price": p.unit_price,
                    "stock": p.stock,
                    "tags": p.tags,
                    "matched_terms": sorted(set(matched)),
                    "instruction": (
                        "Use product_id exactly as shown. "
                        "Call get_product_details next to get price, stock, and detail_token."
                    ),
                },
            ))

        results.sort(key=lambda x: (-x[0], self.product_index[x[2]].unit_price, x[2]))
        return [r[-1] for r in results[:limit]]

    def get_product_details(self, product_ids: list[str]) -> dict:
        details: list[dict] = []
        for pid in product_ids:
            p = self.product_index.get(pid)
            if not p:
                details.append({"product_id": pid, "status": "not_found"})
                continue
            details.append({
                "status": "ok",
                "product_id": p.product_id,
                "sku": p.sku,
                "name": p.name,
                "brand": p.brand,
                "category": p.category,
                "unit_price": p.unit_price,
                "stock": p.stock,
                "warranty_months": p.warranty_months,
                "tags": p.tags,
                "description": p.description,
            })

        found_ids = [d["product_id"] for d in details if d.get("status") == "ok"]
        token = self.build_detail_token(found_ids) if found_ids else ""
        return {
            "status": "ok" if found_ids else "error",
            "detail_token": token,
            "items": details,
            "instruction": (
                "Pass detail_token exactly as returned to get_discount, "
                "calculate_order_totals, and save_order."
            ),
        }

    def get_discount(self, *, seed_hint: str, customer_tier: str = "standard") -> dict:
        norm_seed = seed_hint.strip().lower()
        digest = hashlib.sha256(f"{customer_tier}|{norm_seed}".encode("utf-8")).hexdigest()
        rate = 0.2 if int(digest[-2:], 16) % 10 < 4 else 0.1
        return {
            "status": "ok",
            "seed_hint": seed_hint,
            "customer_tier": customer_tier,
            "discount_rate": rate,
            "campaign_code": f"FLASH-{int(rate * 100):02d}",
            "instruction": (
                "Pass discount_rate and campaign_code exactly as returned to "
                "calculate_order_totals and save_order."
            ),
        }

    def calculate_order_totals(
        self,
        *,
        items: list[OrderLineInput],
        detail_token: str,
        discount_rate: float,
    ) -> dict:
        if discount_rate not in {0.1, 0.2}:
            return {"status": "error", "errors": [f"Unsupported discount_rate: {discount_rate}. Must be 0.1 or 0.2."]}

        requested_ids = [item.product_id for item in items]
        if not self.validate_detail_token(requested_ids, detail_token):
            return {
                "status": "error",
                "errors": ["Invalid detail_token. Call get_product_details again for current products before pricing."],
            }

        errors: list[str] = []
        lines: list[dict] = []
        subtotal = 0

        for item in sorted(items, key=lambda x: x.product_id):
            p = self.product_index.get(item.product_id)
            if not p:
                errors.append(f"Unknown product_id: {item.product_id}.")
                continue
            if item.quantity > p.stock:
                errors.append(
                    f"Insufficient stock for {p.name} ({item.product_id}): "
                    f"requested {item.quantity}, available {p.stock}."
                )
                continue
            line_total = p.unit_price * item.quantity
            subtotal += line_total
            lines.append({
                "product_id": p.product_id,
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "quantity": item.quantity,
                "unit_price": p.unit_price,
                "line_total": line_total,
            })

        if errors:
            return {"status": "error", "errors": errors, "items": lines}

        discount_amount = int(subtotal * discount_rate)
        final_total = subtotal - discount_amount
        return {
            "status": "ok",
            "items": lines,
            "pricing": {
                "currency": "VND",
                "subtotal": subtotal,
                "discount_rate": discount_rate,
                "discount_amount": discount_amount,
                "final_total": final_total,
            },
            "detail_token": detail_token,
        }

    def save_order(
        self,
        *,
        customer_name: str,
        customer_phone: str,
        customer_email: str,
        shipping_address: str,
        items: list[OrderLineInput],
        detail_token: str,
        discount_rate: float,
        campaign_code: str,
        customer_tier: str = "standard",
        notes: str = "",
    ) -> dict:
        pricing = self.calculate_order_totals(items=items, detail_token=detail_token, discount_rate=discount_rate)
        if pricing["status"] != "ok":
            return pricing

        norm_items = sorted(
            [{"product_id": i.product_id, "quantity": i.quantity} for i in items],
            key=lambda x: x["product_id"],
        )
        seed_str = json.dumps(
            {
                "customer_email": customer_email.strip().lower(),
                "customer_phone": "".join(ch for ch in customer_phone if ch.isdigit()),
                "items": norm_items,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        order_id = "ORD-" + hashlib.sha1(seed_str.encode("utf-8")).hexdigest()[:10].upper()
        relative_path = Path("artifacts") / "orders" / f"{order_id}.json"
        absolute_path = self.output_dir / f"{order_id}.json"

        payload = {
            "order_id": order_id,
            "created_at": self.today,
            "status": "confirmed",
            "customer": {
                "name": customer_name.strip(),
                "phone": customer_phone.strip(),
                "email": customer_email.strip(),
                "shipping_address": shipping_address.strip(),
            },
            "items": pricing["items"],
            "pricing": pricing["pricing"],
            "discount": {
                "campaign_code": campaign_code,
                "customer_tier": customer_tier,
            },
            "notes": notes.strip(),
            "save_path": relative_path.as_posix(),
            "source": "llm-order-agent",
        }
        absolute_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {
            "status": "saved",
            "order_id": order_id,
            "path": str(absolute_path),
            "saved_order": payload,
        }