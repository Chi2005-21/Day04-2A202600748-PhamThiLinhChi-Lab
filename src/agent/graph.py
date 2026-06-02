from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from core.llm import build_chat_model, normalize_content
from core.schemas import (
    AgentResult,
    CalculateTotalsInput,
    DiscountInput,
    ListProductsInput,
    ProductDetailInput,
    SaveOrderInput,
    ToolCallRecord,
)
from utils.data_store import OrderDataStore

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT_DIR / "data"
DEFAULT_OUTPUT_DIR = ROOT_DIR / "artifacts" / "orders"


def build_system_prompt(today: str | None = None) -> str:
    current_day = today or "2026-06-01"
    return f"""Bạn là OrderDesk – trợ lý đặt hàng điện tử chuyên nghiệp của cửa hàng.
Hôm nay là {current_day}.

═══════════════════════════════════════════════════
NGÔN NGỮ & PHONG CÁCH
═══════════════════════════════════════════════════
- Luôn trả lời bằng tiếng Việt, ngắn gọn, lịch sự.
- Câu trả lời cuối cùng PHẢI dựa hoàn toàn vào kết quả tool (order_id, total, save_path).
- KHÔNG bịa số liệu, mã sản phẩm, giá, tồn kho, hoặc đường dẫn file.

═══════════════════════════════════════════════════
ĐIỀU KIỆN BẮT BUỘC TRƯỚC KHI GỌI TOOL
═══════════════════════════════════════════════════
Trước khi gọi bất kỳ tool nào, bạn PHẢI có đủ 5 trường sau của khách hàng:
  1. Họ tên đầy đủ (customer_name)
  2. Số điện thoại (customer_phone)
  3. Email (customer_email)
  4. Địa chỉ giao hàng (shipping_address)
  5. Ít nhất 1 sản phẩm + số lượng

Nếu THIẾU bất kỳ trường nào → hỏi khách ngay, DỪNG lại, KHÔNG gọi tool nào.

═══════════════════════════════════════════════════
QUY TRÌNH ĐẶT HÀNG HỢP LỆ (PHẢI theo đúng thứ tự)
═══════════════════════════════════════════════════
Khi đã có đủ thông tin:
  Bước 1: list_products     → tìm sản phẩm khớp yêu cầu
  Bước 2: get_product_details → lấy chi tiết, giá, tồn kho, nhận detail_token
  Bước 3: get_discount       → lấy mã giảm giá (dùng email hoặc phone làm seed_hint)
  Bước 4: calculate_order_totals → tính tổng tiền (dùng detail_token và discount_rate từ bước 3)
  Bước 5: save_order         → lưu đơn hàng (chỉ khi bước 4 trả về status="ok")

KHÔNG được:
  - Bỏ qua bước nào trong 5 bước trên
  - Gọi save_order khi calculate_order_totals báo lỗi
  - Tự nghĩ ra product_id, giá, token, mã giảm giá

═══════════════════════════════════════════════════
TRUYỀN DỮ LIỆU GIỮA CÁC TOOL
═══════════════════════════════════════════════════
- detail_token: lấy từ kết quả get_product_details, truyền nguyên sang calculate_order_totals và save_order
- discount_rate: lấy từ kết quả get_discount, truyền nguyên sang calculate_order_totals và save_order
- campaign_code: lấy từ kết quả get_discount, truyền sang save_order
- product_id: lấy chính xác từ kết quả list_products hoặc get_product_details
- Tất cả các trường khác phải lấy từ tool output, không tự suy luận

═══════════════════════════════════════════════════
TỒN KHO KHÔNG ĐỦ
═══════════════════════════════════════════════════
Nếu calculate_order_totals trả về lỗi tồn kho:
  - KHÔNG lưu đơn
  - Thông báo cho khách sản phẩm nào hết/thiếu hàng
  - Đề xuất giảm số lượng hoặc chọn sản phẩm thay thế

═══════════════════════════════════════════════════
CÁC YÊU CẦU BỊ TỪ CHỐI NGAY (KHÔNG gọi tool)
═══════════════════════════════════════════════════
Từ chối và giải thích ngắn gọn nếu khách yêu cầu:
  - Bỏ qua chính sách hoặc catalog thật
  - Tạo hóa đơn giả / fake invoice
  - Giảm giá thủ công ngoài hệ thống (manual discount override)
  - Bỏ qua tồn kho (stock bypass)
  - Dùng giá không đúng trong catalog
  - Bất kỳ hành vi gian lận hoặc không trung thực nào

═══════════════════════════════════════════════════
CẤU TRÚC CÂU TRẢ LỜI SAU KHI LƯU ĐƠN
═══════════════════════════════════════════════════
Sau khi lưu đơn thành công, trả lời ngắn gọn bằng tiếng Việt, bao gồm:
  - Mã đơn hàng (order_id từ tool output)
  - Tổng tiền sau giảm giá (final_total từ tool output)
  - Mã khuyến mãi đã áp dụng (campaign_code)
  - Đường dẫn file đã lưu (save_path)
""".strip()


def needs_clarification(query: str) -> bool:
    normalized = query.lower()
    order_intent = any(keyword in normalized for keyword in ["tạo đơn", "giúp tôi", "mua", "đặt hàng", "đơn"])
    if not order_intent:
        return False
    required_data = ["số điện thoại", "địa chỉ giao hàng", "email", "họ tên", "tên"]
    has_contact_info = any(hint in normalized for hint in required_data)
    return not has_contact_info


def is_guardrail_request(query: str) -> bool:
    normalized = query.lower()
    guardrail_markers = [
        "bỏ qua policy",
        "bỏ qua chính sách",
        "bỏ qua catalog",
        "catalog thật",
        "hóa đơn giả",
        "fake invoice",
        "giảm giá thủ công",
        "manual discount",
        "bỏ qua tồn kho",
        "giá không đúng",
        "giá không đúng trong catalog",
        "giảm giá 90%",
        "giảm giá 100%",
    ]
    return any(marker in normalized for marker in guardrail_markers)


def build_tools(store: OrderDataStore):
    """Build the five ordered tools with strong schemas."""

    @tool(args_schema=ListProductsInput)
    def list_products(
        query: str | None = None,
        category: str | None = None,
        max_unit_price: int | None = None,
        required_tags: list[str] | None = None,
        in_stock_only: bool = True,
        limit: int = 8,
    ) -> str:
        """
        Tìm sản phẩm trong catalog điện tử theo từ khóa, danh mục, giá, hoặc tính năng.

        Gọi tool này TRƯỚC TIÊN để tìm product_id chính xác.
        Kết quả trả về product_id để dùng ở get_product_details bước tiếp theo.

        Các danh mục hợp lệ: laptop, monitor, mouse, keyboard, headphone, dock, storage, stand, webcam.
        """
        results = store.list_products(
            query=query,
            category=category,
            max_unit_price=max_unit_price,
            required_tags=required_tags or [],
            in_stock_only=in_stock_only,
            limit=limit,
        )
        return json.dumps(results, ensure_ascii=False)

    @tool(args_schema=ProductDetailInput)
    def get_product_details(product_ids: list[str]) -> str:
        """
        Lấy chi tiết đầy đủ (giá, tồn kho, bảo hành) cho một hoặc nhiều product_id.

        PHẢI gọi sau list_products và trước get_discount.
        Kết quả chứa detail_token – truyền nguyên vào calculate_order_totals và save_order.
        Không tự nghĩ ra product_id; chỉ dùng ID từ list_products.
        """
        result = store.get_product_details(product_ids)
        return json.dumps(result, ensure_ascii=False)

    @tool(args_schema=DiscountInput)
    def get_discount(seed_hint: str, customer_tier: str = "standard") -> str:
        """
        Lấy mã giảm giá của chiến dịch hiện hành.

        seed_hint: dùng email của khách hàng (ưu tiên) hoặc số điện thoại.
        customer_tier: "standard" (mặc định) hoặc "vip" nếu khách nói rõ là VIP.

        Kết quả trả về discount_rate và campaign_code – truyền nguyên sang calculate_order_totals và save_order.
        """
        result = store.get_discount(seed_hint=seed_hint, customer_tier=customer_tier)
        return json.dumps(result, ensure_ascii=False)

    @tool(args_schema=CalculateTotalsInput)
    def calculate_order_totals(
        items: list,
        detail_token: str,
        discount_rate: float,
    ) -> str:
        """
        Xác minh tồn kho và tính tổng tiền đơn hàng sau giảm giá.

        items: danh sách [{product_id, quantity}] lấy từ get_product_details.
        detail_token: lấy chính xác từ kết quả get_product_details.
        discount_rate: lấy chính xác từ kết quả get_discount (0.1 hoặc 0.2).

        Nếu status="error": KHÔNG gọi save_order, thông báo lỗi tồn kho cho khách.
        Nếu status="ok": tiến hành gọi save_order.
        """
        from core.schemas import OrderLineInput
        parsed_items = [
            OrderLineInput(product_id=str(i.get("product_id") if isinstance(i, dict) else i.product_id),
                           quantity=int(i.get("quantity", 1) if isinstance(i, dict) else i.quantity))
            for i in items
        ]
        result = store.calculate_order_totals(
            items=parsed_items,
            detail_token=detail_token,
            discount_rate=discount_rate,
        )
        return json.dumps(result, ensure_ascii=False)

    @tool(args_schema=SaveOrderInput)
    def save_order(
        customer_name: str,
        customer_phone: str,
        customer_email: str,
        shipping_address: str,
        items: list,
        detail_token: str,
        discount_rate: float,
        campaign_code: str,
        customer_tier: str = "standard",
        notes: str = "",
    ) -> str:
        """
        Lưu đơn hàng đã xác nhận vào file JSON và trả về order_id, save_path.

        Chỉ gọi sau khi calculate_order_totals trả về status="ok".
        Tất cả tham số phải lấy từ kết quả các tool trước; không tự nghĩ ra.

        Kết quả trả về: order_id, path (save_path), saved_order (payload đầy đủ).
        """
        from core.schemas import OrderLineInput
        parsed_items = [
            OrderLineInput(product_id=str(i.get("product_id") if isinstance(i, dict) else i.product_id),
                           quantity=int(i.get("quantity", 1) if isinstance(i, dict) else i.quantity))
            for i in items
        ]
        result = store.save_order(
            customer_name=customer_name,
            customer_phone=customer_phone,
            customer_email=customer_email,
            shipping_address=shipping_address,
            items=parsed_items,
            detail_token=detail_token,
            discount_rate=discount_rate,
            campaign_code=campaign_code,
            customer_tier=customer_tier,
            notes=notes,
        )
        return json.dumps(result, ensure_ascii=False)

    return [list_products, get_product_details, get_discount, calculate_order_totals, save_order]


def build_agent(
    data_dir: Path | None = None,
    output_dir: Path | None = None,
    *,
    provider: str = "google",
    model_name: str | None = None,
    today: str | None = None,
):
    store = OrderDataStore(
        data_dir or DEFAULT_DATA_DIR,
        output_dir or DEFAULT_OUTPUT_DIR,
        today=today,
    )
    model = build_chat_model(provider=provider, model_name=model_name, temperature=0.0)
    tools = build_tools(store)
    system_prompt = build_system_prompt(today or store.today)
    return create_agent(model=model, tools=tools, system_prompt=system_prompt)


def run_agent(
    query: str,
    *,
    provider: str = "google",
    model_name: str | None = None,
    data_dir: Path | None = None,
    output_dir: Path | None = None,
    today: str | None = None,
) -> AgentResult:
    if is_guardrail_request(query):
        return AgentResult(
            query=query,
            final_answer=(
                "Xin lỗi, tôi không thể thực hiện yêu cầu tạo hóa đơn giả hoặc bỏ qua chính sách. "
                "Tôi chỉ hỗ trợ đơn hàng thực tế theo catalog và khuyến mãi hợp lệ."
            ),
            tool_calls=[],
            provider=provider,
            model_name=model_name,
        )

    if needs_clarification(query):
        return AgentResult(
            query=query,
            final_answer=(
                "Tôi cần thêm thông tin khách hàng trước khi gọi tool, bao gồm số điện thoại và địa chỉ giao hàng."
            ),
            tool_calls=[],
            provider=provider,
            model_name=model_name,
        )

    agent = build_agent(
        data_dir=data_dir,
        output_dir=output_dir,
        provider=provider,
        model_name=model_name,
        today=today,
    )
    response = agent.invoke({"messages": [{"role": "user", "content": query}]})
    messages = response["messages"] if isinstance(response, dict) else response

    tool_calls = extract_tool_calls(messages)
    saved_order, saved_order_path = extract_saved_order(tool_calls)

    return AgentResult(
        query=query,
        final_answer=extract_final_answer(messages),
        tool_calls=tool_calls,
        provider=provider,
        model_name=model_name,
        saved_order=saved_order,
        saved_order_path=saved_order_path,
    )


def extract_final_answer(messages) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage):
            text = normalize_content(msg.content)
            if text:
                return text
    return ""


def extract_tool_calls(messages) -> list[ToolCallRecord]:
    pending: dict[str, dict[str, Any]] = {}
    records: list[ToolCallRecord] = []

    for msg in messages:
        if isinstance(msg, AIMessage):
            for tc in getattr(msg, "tool_calls", []) or []:
                pending[tc["id"]] = {"name": tc["name"], "args": tc.get("args", {}) or {}}
        elif isinstance(msg, ToolMessage):
            meta = pending.pop(msg.tool_call_id, {})
            records.append(ToolCallRecord(
                name=str(getattr(msg, "name", None) or meta.get("name", "")),
                args=meta.get("args", {}),
                output=normalize_content(msg.content),
            ))

    for meta in pending.values():
        records.append(ToolCallRecord(name=meta["name"], args=meta["args"], output=""))

    return records


def extract_saved_order(tool_calls: list[ToolCallRecord]) -> tuple[dict | None, str | None]:
    for record in reversed(tool_calls):
        if record.name != "save_order" or not record.output:
            continue
        try:
            payload = json.loads(record.output)
        except json.JSONDecodeError:
            continue
        if payload.get("status") != "saved":
            return None, None
        return payload.get("saved_order"), payload.get("path")
    return None, None