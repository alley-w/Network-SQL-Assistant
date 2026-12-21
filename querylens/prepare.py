"""Build a compact, reproducible analytical snapshot from Olist's Kaggle archive."""
import csv
import io
import json
import sqlite3
import sys
import zipfile
from pathlib import Path

out = Path(__file__).resolve().parents[1] / 'data'
out.mkdir(exist_ok=True)
archive = zipfile.ZipFile(sys.argv[1])

def rows(table):
    name = 'product_category_name_translation.csv' if table == 'translation' else f'olist_{table}_dataset.csv'
    with archive.open(name) as stream:
        yield from csv.DictReader(io.TextIOWrapper(stream, encoding='utf-8-sig'))

db = sqlite3.connect(':memory:')
db.executescript("""
PRAGMA foreign_keys = ON;
CREATE TABLE customers (customer_id INTEGER PRIMARY KEY, buyer_id INTEGER, state TEXT, city TEXT);
CREATE TABLE orders (order_id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers, purchased TEXT, delivery_days REAL);
CREATE TABLE products (product_id INTEGER PRIMARY KEY, category TEXT);
CREATE TABLE sellers (seller_id INTEGER PRIMARY KEY, state TEXT);
CREATE TABLE items (order_id INTEGER REFERENCES orders, product_id INTEGER REFERENCES products,
                    seller_id INTEGER REFERENCES sellers, price REAL, freight REAL);
CREATE TABLE reviews (order_id INTEGER PRIMARY KEY REFERENCES orders, rating REAL);
""")
from datetime import datetime
orders,customers,buyers,products,sellers = {},{},{},{},{}
facts = []
for r in rows('orders'):
    when = r['order_purchase_timestamp']
    if r['order_status'] != 'delivered' or not r['order_delivered_customer_date'] or when[:10] >= '2018-09-01':
        continue
    delivery = datetime.fromisoformat(r['order_delivered_customer_date']) - datetime.fromisoformat(when)
    orders[r['order_id']] = len(orders)+1
    customers[r['customer_id']] = len(customers)+1
    facts.append((len(orders),len(customers),when[:10],round(delivery.total_seconds()/86400,3)))
for r in rows('customers'):
    if r['customer_id'] in customers:
        buyer = buyers.setdefault(r['customer_unique_id'],len(buyers)+1)
        db.execute('INSERT INTO customers VALUES (?,?,?,?)',(customers[r['customer_id']],buyer,r['customer_state'],r['customer_city'].title()))
db.executemany('INSERT INTO orders VALUES (?,?,?,?)',facts)
translation = {r['product_category_name']:r['product_category_name_english'] for r in rows('translation')}
for r in rows('products'):
    products[r['product_id']] = len(products)+1
    name = r['product_category_name']
    category = translation.get(name,name or 'Unspecified').replace('_',' ').title()
    db.execute('INSERT INTO products VALUES (?,?)',(len(products),category))
for r in rows('sellers'):
    sellers[r['seller_id']] = len(sellers)+1
    db.execute('INSERT INTO sellers VALUES (?,?)',(len(sellers),r['seller_state']))
for r in rows('order_items'):
    if r['order_id'] in orders:
        db.execute('INSERT INTO items VALUES (?,?,?,?,?)',(orders[r['order_id']], products[r['product_id']],
                   sellers[r['seller_id']],float(r['price']),float(r['freight_value'])))
ratings = {}
for r in rows('order_reviews'):
    if r['order_id'] in orders:
        ratings.setdefault(orders[r['order_id']],[]).append(int(r['review_score']))
db.executemany('INSERT INTO reviews VALUES (?,?)',((k,sum(v)/len(v)) for k,v in ratings.items()))
db.executescript("""
CREATE INDEX ix_items_orders ON items(order_id);
CREATE INDEX ix_orders_date ON orders(purchased);
""")
assert not db.execute('PRAGMA foreign_key_check').fetchall()
assert not db.execute('SELECT order_id FROM orders EXCEPT SELECT order_id FROM items').fetchall()
db.commit()
meta = {}
for t, in db.execute("select name from sqlite_master where type='table'"):
    meta[t] = dict(count=db.execute(f"select count(*) from {t}").fetchone()[0],
                   columns=[r[1] for r in db.execute(f"pragma table_info({t})")],
                   links=[[r[3],r[2]] for r in db.execute(f"pragma foreign_key_list({t})")])
expected=json.loads(Path(__file__).with_name('schema.json').read_text())
if meta != expected:
    raise ValueError('Unexpected Olist snapshot. Check the input dataset version.')
with (out/'olist.db').open('xb') as target:
    target.write(db.serialize())
print('Created data/olist.db with',len(orders),'delivered orders')
