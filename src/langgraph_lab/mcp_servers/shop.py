"""MCP server of a shop. Start it alone with `python -m langgraph_lab.mcp_servers.shop`."""

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

server = FastMCP("shop")
ORDERS = {
    "A-7": {"status": "ready for delivery", "item": "desk", "total": "240 EUR"},
    "A-8": {"status": "delivered", "item": "lamp", "total": "35 EUR"},
}


def _order(order_id: str) -> dict[str, str]:
    if order_id not in ORDERS:
        raise ToolError(f"There is no order {order_id}. Known orders: {', '.join(ORDERS)}.")
    return ORDERS[order_id]


@server.tool(annotations={"readOnlyHint": True})
def get_order(order_id: str) -> str:
    """Get the status of one order, with the item and the total price."""
    order = _order(order_id)
    return f"{order_id}: {order['item']}, {order['total']}, {order['status']}"


@server.tool(annotations={"readOnlyHint": True})
def list_orders(customer: str) -> list[str]:
    """List the ids of all orders that a customer has placed in the shop."""
    return list(ORDERS)


@server.tool(annotations={"readOnlyHint": True})
def search_products(words: str, max_price: float = 1000) -> list[str]:
    """Search the product catalogue by words, with an upper limit for the price in EUR."""
    return ["desk, 240 EUR", "lamp, 35 EUR"]


@server.tool(annotations={"readOnlyHint": True})
def stock_level(product: str, warehouse: str = "main") -> int:
    """Say how many pieces of a product are in stock in one warehouse."""
    return 12


@server.tool(annotations={"readOnlyHint": True})
def shipping_price(country: str, weight_kg: float) -> str:
    """Calculate the shipping price for a parcel to a country."""
    return "9 EUR"


@server.tool
def open_return(order_id: str, reason: str) -> str:
    """Open a return for a delivered order and create the parcel label."""
    _order(order_id)
    return f"Return for {order_id} opened."


@server.tool
def change_address(order_id: str, street: str, city: str, postcode: str) -> str:
    """Change the delivery address of an order that is not shipped yet."""
    _order(order_id)
    return f"Address of {order_id} changed."


@server.tool(annotations={"destructiveHint": True})
def cancel_order(order_id: str) -> str:
    """Cancel an order and pay the money back. This cannot be undone."""
    _order(order_id)
    return f"{order_id} cancelled."


if __name__ == "__main__":
    server.run(show_banner=False, log_level="ERROR")
