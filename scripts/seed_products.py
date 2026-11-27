#!/usr/bin/env python3
"""Seed the products table.  Usage: python3 scripts/seed_products.py <table> [region]
Writing to DynamoDB triggers the stream -> OpenSearch indexer automatically."""
import sys

import boto3

PRODUCTS = [
    ("p-1001", "Wireless Noise-Cancelling Headphones", "Over-ear, 30h battery, USB-C", "electronics", 12999, 40),
    ("p-1002", "Mechanical Keyboard", "Hot-swappable switches, RGB", "electronics", 8999, 25),
    ("p-1003", "4K Webcam", "Auto-focus, dual microphones", "electronics", 6999, 60),
    ("p-1004", "Portable SSD 1TB", "USB 3.2, 1000 MB/s", "electronics", 9499, 35),
    ("p-1005", "Running Shoes", "Lightweight, breathable mesh", "sports", 7499, 50),
    ("p-1006", "Yoga Mat", "6mm non-slip", "sports", 1999, 100),
    ("p-1007", "Stainless Water Bottle", "750ml, insulated", "sports", 1599, 120),
    ("p-1008", "Cast Iron Skillet", "12-inch, pre-seasoned", "kitchen", 3499, 45),
    ("p-1009", "Chef's Knife", "8-inch German steel", "kitchen", 5999, 30),
    ("p-1010", "French Press", "1L borosilicate glass", "kitchen", 2799, 70),
    ("p-1011", "Desk Lamp", "LED, dimmable, USB charging", "home", 2499, 80),
    ("p-1012", "Ergonomic Office Chair", "Lumbar support, mesh back", "home", 18999, 15),
]

if len(sys.argv) < 2:
    sys.exit(__doc__)
region = sys.argv[2] if len(sys.argv) > 2 else None
table = boto3.resource("dynamodb", region_name=region).Table(sys.argv[1])
with table.batch_writer() as b:
    for pid, name, desc, cat, price, stock in PRODUCTS:
        b.put_item(Item={"productId": pid, "name": name, "description": desc, "category": cat,
                         "priceCents": price, "stock": stock, "imageUrl": "/assets/placeholder.svg"})
print(f"Seeded {len(PRODUCTS)} products into {sys.argv[1]}")
