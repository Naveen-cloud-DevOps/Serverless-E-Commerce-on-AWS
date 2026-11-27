"""Cart service (HTTP, Cognito-authenticated). Checkout publishes an
EventBridge event; the order service consumes it asynchronously."""
import json
import logging
import os
import time
import uuid
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_LINES = 50
MAX_QTY = 99
CART_TTL_SECONDS = 30 * 24 * 3600

_ddb = boto3.resource("dynamodb")
products = _ddb.Table(os.environ["PRODUCTS_TABLE"])
carts = _ddb.Table(os.environ["CARTS_TABLE"])
events = boto3.client("events")
BUS = os.environ["EVENT_BUS_NAME"]
PRODUCTS_TABLE_NAME = os.environ["PRODUCTS_TABLE"]


def _json_default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_json_default),
    }


def claims(event):
    return event["requestContext"]["authorizer"]["jwt"]["claims"]


def cart_lines(user_id):
    out, kwargs = [], {"KeyConditionExpression": Key("userId").eq(user_id)}
    while True:
        res = carts.query(**kwargs)
        out.extend(res["Items"])
        if "LastEvaluatedKey" not in res:
            return out
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def view_cart(user_id):
    lines = cart_lines(user_id)
    total = sum(int(l["priceCents"]) * int(l["quantity"]) for l in lines)
    return respond(200, {"items": lines, "totalCents": total, "currency": "USD"})


def add_item(user_id, event):
    try:
        body = json.loads(event.get("body") or "{}")
        product_id = str(body["productId"])
        qty = int(body["quantity"])
    except (ValueError, KeyError, TypeError):
        return respond(400, {"error": "productId and integer quantity required"})
    if not 1 <= qty <= MAX_QTY:
        return respond(400, {"error": f"quantity must be 1-{MAX_QTY}"})

    product = products.get_item(Key={"productId": product_id}).get("Item")
    if not product:
        return respond(404, {"error": "product not found"})
    if int(product.get("stock", 0)) < qty:
        return respond(409, {"error": "insufficient stock"})

    existing = cart_lines(user_id)
    if len(existing) >= MAX_LINES and not any(l["productId"] == product_id for l in existing):
        return respond(400, {"error": "cart is full"})

    carts.put_item(
        Item={
            "userId": user_id,
            "productId": product_id,
            "name": product["name"],
            "priceCents": product["priceCents"],
            "quantity": qty,
            "expiresAt": int(time.time()) + CART_TTL_SECONDS,
        }
    )
    return view_cart(user_id)


def remove_item(user_id, product_id):
    carts.delete_item(Key={"userId": user_id, "productId": product_id})
    return view_cart(user_id)


def checkout(user_id, email):
    lines = cart_lines(user_id)
    if not lines:
        return respond(400, {"error": "cart is empty"})

    # Re-price from the catalog: never trust prices stored in the cart.
    ids = [l["productId"] for l in lines]
    res = _ddb.batch_get_item(RequestItems={PRODUCTS_TABLE_NAME: {"Keys": [{"productId": i} for i in ids]}})
    catalog = {p["productId"]: p for p in res["Responses"][PRODUCTS_TABLE_NAME]}
    if len(catalog) != len(ids):
        return respond(409, {"error": "a product in your cart is no longer available"})

    items, total = [], 0
    for l in lines:
        p, qty = catalog[l["productId"]], int(l["quantity"])
        if int(p.get("stock", 0)) < qty:
            return respond(409, {"error": f"insufficient stock for {p['name']}"})
        price = int(p["priceCents"])
        total += price * qty
        items.append({"productId": l["productId"], "name": p["name"], "unitPriceCents": price, "quantity": qty})

    order_id = str(uuid.uuid4())
    detail = {"orderId": order_id, "userId": user_id, "email": email, "items": items, "totalCents": total, "currency": "USD"}
    out = events.put_events(
        Entries=[
            {
                "Source": "shop.cart",
                "DetailType": "CartCheckedOut",
                "Detail": json.dumps(detail, default=_json_default),
                "EventBusName": BUS,
            }
        ]
    )
    if out["FailedEntryCount"]:
        log.error("put_events failed: %s", out["Entries"])
        return respond(502, {"error": "could not submit order, try again"})
    return respond(202, {"orderId": order_id, "status": "PENDING", "totalCents": total})


def handler(event, context):
    try:
        c = claims(event)
        user_id, email = c["sub"], c.get("email")
        key = event.get("routeKey")
        if key == "GET /api/cart":
            return view_cart(user_id)
        if key == "POST /api/cart/items":
            return add_item(user_id, event)
        if key == "DELETE /api/cart/items/{productId}":
            return remove_item(user_id, event["pathParameters"]["productId"])
        if key == "POST /api/cart/checkout":
            return checkout(user_id, email)
        return respond(404, {"error": "not found"})
    except Exception:
        log.exception("unhandled")
        return respond(500, {"error": "internal error"})
