"""Order service.

  * EventBridge 'CartCheckedOut' -> stores the order (DynamoDB by default,
    Aurora via RDS Data API when enabled), queues inventory decrement
    (SQS FIFO), clears the cart, emits 'OrderPlaced'.
  * HTTP API -> read a user's orders.
"""
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

log = logging.getLogger()
log.setLevel(logging.INFO)

CLUSTER = os.environ.get("DB_CLUSTER_ARN", "")
SECRET = os.environ.get("DB_SECRET_ARN", "")
DB = os.environ.get("DB_NAME", "")
USE_AURORA = bool(CLUSTER)
QUEUE_URL = os.environ["INVENTORY_QUEUE_URL"]
BUS = os.environ["EVENT_BUS_NAME"]

rds = boto3.client("rds-data") if USE_AURORA else None
sqs = boto3.client("sqs")
events = boto3.client("events")
_ddb = boto3.resource("dynamodb")
carts = _ddb.Table(os.environ["CARTS_TABLE"])
orders_tbl = _ddb.Table(os.environ["ORDERS_TABLE"])

_schema_ready = False

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS orders (
         order_id UUID PRIMARY KEY,
         user_id TEXT NOT NULL,
         email TEXT,
         total_cents BIGINT NOT NULL,
         currency TEXT NOT NULL DEFAULT 'USD',
         status TEXT NOT NULL DEFAULT 'CONFIRMED',
         created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS order_items (
         order_id UUID NOT NULL REFERENCES orders(order_id),
         product_id TEXT NOT NULL,
         name TEXT NOT NULL,
         unit_price_cents BIGINT NOT NULL,
         quantity INT NOT NULL,
         PRIMARY KEY (order_id, product_id))""",
    "CREATE INDEX IF NOT EXISTS idx_orders_user ON orders (user_id, created_at DESC)",
]


def _json_default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError


def respond(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, default=_json_default)}


# ======================= Aurora (optional) =======================
def _p(name, value, hint=None):
    if value is None:
        v = {"isNull": True}
    elif isinstance(value, int) and not isinstance(value, bool):
        v = {"longValue": value}
    else:
        v = {"stringValue": str(value)}
    d = {"name": name, "value": v}
    if hint:
        d["typeHint"] = hint
    return d


def run(sql, params=None, tx=None, as_json=False):
    kw = {"resourceArn": CLUSTER, "secretArn": SECRET, "database": DB, "sql": sql, "parameters": params or []}
    if tx:
        kw["transactionId"] = tx
    if as_json:
        kw["formatRecordsAs"] = "JSON"
    return rds.execute_statement(**kw)


def rows(res):
    return json.loads(res.get("formattedRecords") or "[]")


def ensure_schema():
    global _schema_ready
    if _schema_ready or not USE_AURORA:
        return
    for stmt in SCHEMA:
        try:
            run(stmt)
        except rds.exceptions.BadRequestException:
            log.warning("schema statement raced, continuing")
    _schema_ready = True


def _create_order_aurora(d, oid, uid, items, total):
    ensure_schema()
    tx = rds.begin_transaction(resourceArn=CLUSTER, secretArn=SECRET, database=DB)["transactionId"]
    try:
        res = run(
            "INSERT INTO orders (order_id, user_id, email, total_cents, currency) "
            "VALUES (:id, :uid, :email, :total, :cur) ON CONFLICT (order_id) DO NOTHING",
            [_p("id", oid, "UUID"), _p("uid", uid), _p("email", d.get("email")), _p("total", total),
             _p("cur", d.get("currency", "USD"))], tx)
        created = res["numberOfRecordsUpdated"] == 1
        if created:
            for i in items:
                run("INSERT INTO order_items (order_id, product_id, name, unit_price_cents, quantity) "
                    "VALUES (:id, :pid, :name, :price, :qty)",
                    [_p("id", oid, "UUID"), _p("pid", i["productId"]), _p("name", i["name"]),
                     _p("price", int(i["unitPriceCents"])), _p("qty", int(i["quantity"]))], tx)
        rds.commit_transaction(resourceArn=CLUSTER, secretArn=SECRET, transactionId=tx)
        return created
    except Exception:
        try:
            rds.rollback_transaction(resourceArn=CLUSTER, secretArn=SECRET, transactionId=tx)
        except Exception:
            log.exception("rollback failed")
        raise


# ======================= DynamoDB (default) =======================
def _create_order_dynamodb(d, oid, uid, items, total):
    try:
        orders_tbl.put_item(
            Item={
                "userId": uid,
                "orderId": oid,
                "email": d.get("email") or "",
                "totalCents": total,
                "currency": d.get("currency", "USD"),
                "status": "CONFIRMED",
                "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                "items": [{"productId": i["productId"], "name": i["name"],
                           "unitPriceCents": int(i["unitPriceCents"]), "quantity": int(i["quantity"])}
                          for i in items],
            },
            ConditionExpression="attribute_not_exists(orderId)",  # idempotent on retry
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def _ddb_to_api(o, with_items=False):
    out = {"order_id": o["orderId"], "total_cents": int(o["totalCents"]), "currency": o["currency"],
           "status": o["status"], "created_at": o["createdAt"]}
    if with_items:
        out["items"] = [{"product_id": i["productId"], "name": i["name"],
                         "unit_price_cents": int(i["unitPriceCents"]), "quantity": int(i["quantity"])}
                        for i in o.get("items", [])]
    return out


# ======================= EventBridge: CartCheckedOut =======================
def process_checkout(d):
    oid, uid, items = d["orderId"], d["userId"], d["items"]
    uuid.UUID(oid)
    total = sum(int(i["unitPriceCents"]) * int(i["quantity"]) for i in items)
    if not items or total != int(d["totalCents"]):
        raise ValueError(f"invalid order payload {oid}")

    created = (_create_order_aurora if USE_AURORA else _create_order_dynamodb)(d, oid, uid, items, total)

    # Side effects are safe to repeat on EventBridge retry:
    # FIFO dedup id = orderId, cart deletes are idempotent.
    sqs.send_message(
        QueueUrl=QUEUE_URL,
        MessageBody=json.dumps({"orderId": oid, "items": [{"productId": i["productId"], "quantity": int(i["quantity"])} for i in items]}),
        MessageGroupId=oid,
        MessageDeduplicationId=oid,
    )
    with carts.batch_writer() as batch:
        for i in items:
            batch.delete_item(Key={"userId": uid, "productId": i["productId"]})
    if created:
        events.put_events(
            Entries=[{"Source": "shop.orders", "DetailType": "OrderPlaced",
                      "Detail": json.dumps({"orderId": oid, "userId": uid, "totalCents": total}),
                      "EventBusName": BUS}]
        )
    log.info("order %s processed created=%s backend=%s", oid, created, "aurora" if USE_AURORA else "dynamodb")


# ======================= HTTP =======================
def list_orders(user_id):
    if USE_AURORA:
        res = run("SELECT order_id, total_cents, currency, status, created_at FROM orders "
                  "WHERE user_id = :uid ORDER BY created_at DESC LIMIT 50", [_p("uid", user_id)], as_json=True)
        return respond(200, {"items": rows(res)})
    items = orders_tbl.query(KeyConditionExpression=Key("userId").eq(user_id)).get("Items", [])
    items.sort(key=lambda o: o["createdAt"], reverse=True)
    return respond(200, {"items": [_ddb_to_api(o) for o in items[:50]]})


def get_order(user_id, order_id):
    try:
        uuid.UUID(order_id)
    except ValueError:
        return respond(400, {"error": "invalid order id"})
    if USE_AURORA:
        head = rows(run("SELECT order_id, total_cents, currency, status, created_at FROM orders "
                        "WHERE order_id = :id AND user_id = :uid",
                        [_p("id", order_id, "UUID"), _p("uid", user_id)], as_json=True))
        if not head:
            return respond(404, {"error": "order not found (it may still be processing)"})
        items = rows(run("SELECT product_id, name, unit_price_cents, quantity FROM order_items WHERE order_id = :id",
                         [_p("id", order_id, "UUID")], as_json=True))
        return respond(200, {**head[0], "items": items})
    o = orders_tbl.get_item(Key={"userId": user_id, "orderId": order_id}).get("Item")
    if not o:
        return respond(404, {"error": "order not found (it may still be processing)"})
    return respond(200, _ddb_to_api(o, with_items=True))


def handler(event, context):
    if event.get("detail-type") == "CartCheckedOut":
        process_checkout(event["detail"])  # raise on failure -> EventBridge retries -> DLQ
        return {"ok": True}
    try:
        ensure_schema()
        user_id = event["requestContext"]["authorizer"]["jwt"]["claims"]["sub"]
        key = event.get("routeKey")
        if key == "GET /api/orders":
            return list_orders(user_id)
        if key == "GET /api/orders/{orderId}":
            return get_order(user_id, event["pathParameters"]["orderId"])
        return respond(404, {"error": "not found"})
    except Exception:
        log.exception("unhandled")
        return respond(500, {"error": "internal error"})