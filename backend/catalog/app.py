"""Catalog service.

One Lambda, three triggers:
  1. HTTP API  -> product listing / detail (DynamoDB) and search (OpenSearch)
  2. DynamoDB stream -> keeps the OpenSearch index in sync
  3. SQS (FIFO) -> inventory decrements published by the order service

Uses only boto3/botocore (bundled in the Lambda runtime): no packaging step.
"""
import json
import logging
import os
from decimal import Decimal
from urllib import error, parse, request

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import ClientError

log = logging.getLogger()
log.setLevel(logging.INFO)

TABLE_NAME = os.environ["PRODUCTS_TABLE"]
OS_HOST = os.environ["OPENSEARCH_ENDPOINT"]
REGION = os.environ["AWS_REGION"]
INDEX = "products"

table = boto3.resource("dynamodb").Table(TABLE_NAME)
ddb_client = boto3.client("dynamodb")
_session = boto3.Session()
_deser = TypeDeserializer()
_index_ready = False


# ---------- helpers ----------
def _json_default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(f"not serializable: {type(o)}")


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=_json_default),
    }


class OpenSearchError(RuntimeError):
    def __init__(self, status, text):
        super().__init__(f"OpenSearch {status}: {text}")
        self.status = status
        self.text = text


def os_request(method, path, body=None):
    """SigV4-signed call to the OpenSearch domain (service name 'es')."""
    url = f"https://{OS_HOST}{path}"
    data = json.dumps(body, default=_json_default) if body is not None else None
    headers = {"Content-Type": "application/json"}
    aws_req = AWSRequest(method=method, url=url, data=data, headers=headers)
    SigV4Auth(_session.get_credentials().get_frozen_credentials(), "es", REGION).add_auth(aws_req)
    req = request.Request(
        url,
        data=data.encode() if data else None,
        method=method,
        headers=dict(aws_req.headers.items()),
    )
    try:
        with request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}
    except error.HTTPError as e:
        raise OpenSearchError(e.code, e.read().decode(errors="replace"))


def ensure_index():
    global _index_ready
    if _index_ready:
        return
    mapping = {
        "mappings": {
            "properties": {
                "productId": {"type": "keyword"},
                "name": {"type": "text"},
                "description": {"type": "text"},
                "category": {"type": "keyword"},
                "priceCents": {"type": "long"},
                "stock": {"type": "integer"},
                "imageUrl": {"type": "keyword", "index": False},
            }
        }
    }
    try:
        os_request("PUT", f"/{INDEX}", mapping)
    except OpenSearchError as e:
        if "resource_already_exists_exception" not in e.text:
            raise
    _index_ready = True


# ---------- 1. HTTP ----------
def list_products():
    items = table.scan(Limit=100).get("Items", [])  # demo-sized catalog; see README
    items.sort(key=lambda i: i.get("name", ""))
    return respond(200, {"items": items})


def get_product(product_id):
    item = table.get_item(Key={"productId": product_id}).get("Item")
    return respond(200, item) if item else respond(404, {"error": "product not found"})


def search(params):
    q = (params.get("q") or "").strip()[:100]
    category = (params.get("category") or "").strip()[:50]
    must = (
        [{"multi_match": {"query": q, "fields": ["name^3", "description", "category"], "fuzziness": "AUTO"}}]
        if q
        else [{"match_all": {}}]
    )
    flt = [{"term": {"category": category}}] if category else []
    ensure_index()
    res = os_request("POST", f"/{INDEX}/_search", {"size": 20, "query": {"bool": {"must": must, "filter": flt}}})
    return respond(200, {"items": [h["_source"] for h in res.get("hits", {}).get("hits", [])]})


def route_http(event):
    key = event.get("routeKey")
    params = event.get("queryStringParameters") or {}
    path = event.get("pathParameters") or {}
    if key == "GET /api/products":
        return list_products()
    if key == "GET /api/products/{productId}":
        return get_product(path["productId"])
    if key == "GET /api/search":
        return search(params)
    return respond(404, {"error": "not found"})


# ---------- 2. DynamoDB stream -> OpenSearch ----------
def index_stream(records):
    ensure_index()
    for r in records:
        try:
            keys = {k: _deser.deserialize(v) for k, v in r["dynamodb"]["Keys"].items()}
            doc_path = f"/{INDEX}/_doc/{parse.quote(keys['productId'], safe='')}"
            if r["eventName"] in ("INSERT", "MODIFY"):
                doc = {k: _deser.deserialize(v) for k, v in r["dynamodb"]["NewImage"].items()}
                os_request("PUT", doc_path, doc)
            elif r["eventName"] == "REMOVE":
                try:
                    os_request("DELETE", doc_path)
                except OpenSearchError as e:
                    if e.status != 404:
                        raise
        except Exception:
            log.exception("index failure")
            # Report first failing record; Lambda retries from there (keeps ordering).
            return {"batchItemFailures": [{"itemIdentifier": r["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}


# ---------- 3. SQS inventory ----------
def consume_inventory(records):
    failures = []
    for rec in records:
        try:
            msg = json.loads(rec["body"])
            actions = [
                {
                    "Update": {
                        "TableName": TABLE_NAME,
                        "Key": {"productId": {"S": i["productId"]}},
                        "UpdateExpression": "SET stock = stock - :q",
                        "ConditionExpression": "attribute_exists(productId) AND stock >= :q",
                        "ExpressionAttributeValues": {":q": {"N": str(int(i["quantity"]))}},
                    }
                }
                for i in msg["items"]
            ]
            ddb_client.transact_write_items(TransactItems=actions)  # all-or-nothing
            log.info("inventory updated order=%s", msg.get("orderId"))
        except ClientError as e:
            if e.response["Error"]["Code"] == "TransactionCanceledException":
                # Business failure (insufficient stock): retrying will not help.
                log.error("inventory rejected body=%s reasons=%s", rec["body"], e.response.get("CancellationReasons"))
            else:
                log.exception("inventory error")
                failures.append({"itemIdentifier": rec["messageId"]})
        except Exception:
            log.exception("inventory error")
            failures.append({"itemIdentifier": rec["messageId"]})
    return {"batchItemFailures": failures}


# ---------- entrypoint ----------
def handler(event, context):
    records = event.get("Records")
    if records:
        source = records[0].get("eventSource")
        if source == "aws:dynamodb":
            return index_stream(records)
        if source == "aws:sqs":
            return consume_inventory(records)
    try:
        return route_http(event)
    except OpenSearchError:
        log.exception("search backend error")
        return respond(502, {"error": "search unavailable"})
    except Exception:
        log.exception("unhandled")
        return respond(500, {"error": "internal error"})
