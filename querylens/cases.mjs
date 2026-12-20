// Each question pair shares an independently specified reference query.
// These are development checks, not a representative or blind test set.
const cases = [];
function add(a, b, sql, required) {
  for (const question of [a, b])
    cases.push({ question, sql, required: required.split(" ") });
}
const base = {
  revenue: ["revenue", "sales", "round(sum(price),2)", "items", "items"],
  orders: [
    "orders",
    "order count",
    "count(distinct order_id)",
    "orders",
    "orders",
  ],
  buyers: [
    "unique customers",
    "distinct buyers",
    "count(distinct buyer_id)",
    "customers",
    "customers",
  ],
  units: ["units sold", "items sold", "count(*)", "items", "items"],
  freight: [
    "freight",
    "shipping costs",
    "round(sum(freight),2)",
    "items",
    "items",
  ],
  price: [
    "average item price",
    "mean product price",
    "round(avg(price),2)",
    "items",
    "items",
  ],
  rating: [
    "average rating",
    "review score",
    "round(avg(rating),2)",
    "reviews",
    "reviews",
  ],
  delivery: [
    "delivery time",
    "delivery days",
    "round(avg(delivery_days),2)",
    "orders",
    "orders",
  ],
  aov: [
    "average order value",
    "AOV",
    "round(sum(price)/count(distinct order_id),2)",
    "items",
    "items",
  ],
};
for (const [a, b, expr, table, ts] of Object.values(base)) {
  add(
    "Show " + a,
    "What was the " + b + "?",
    "select " + expr + " from " + table,
    ts,
  );
  const source =
    table === "customers"
      ? "customers join orders using(customer_id)"
      : table === "orders"
        ? table
        : table + " join orders using(order_id)";
  const required = ts + (table === "orders" ? "" : " orders");
  add(
    a + " by month in 2017",
    "Monthly " + b + " for 2017",
    "select strftime('%Y-%m',purchased)," +
      expr +
      " from " +
      source +
      " where purchased >= '2017-01-01' and purchased < '2018-01-01' group by 1 order by 1",
    required,
  );
  if (table !== "customers") {
    add(
      "Top 5 states by " + a,
      "Top 5 customer states by " + b,
      "select state," +
        expr +
        " from " +
        source +
        " join customers using(customer_id) group by state order by 2 desc,state limit 5",
      required + " customers",
    );
  }
}
for (const key of [
  "revenue",
  "price",
  "orders",
  "units",
  "aov",
  "freight",
  "buyers",
]) {
  const [a, b, expr] = base[key];
  const join =
    key === "buyers"
      ? " join orders using(order_id) join customers using(customer_id)"
      : key === "orders"
        ? " join orders using(order_id)"
        : "";
  add(
    "Top 5 categories by " + a,
    "Top 5 product categories by " + b,
    "select category," +
      expr +
      " from products join items using(product_id)" +
      join +
      " group by category order by 2 desc,1 limit 5",
    "items products" +
      (join ? " orders" : "") +
      (key === "buyers" ? " customers" : ""),
  );
}
for (const year of [2017, 2018]) {
  add(
    "Top 5 categories by revenue in SP in " + year,
    "Top 5 product categories by sales in São Paulo for " + year,
    "select category,round(sum(price),2) from customers join orders using(customer_id) join items using(order_id) join products using(product_id) where state='SP' and strftime('%Y',purchased)='" +
      year +
      "' group by 1 order by 2 desc,1 limit 5",
    "customers orders items products",
  );
  add(
    "Orders by quarter in " + year,
    "Quarterly order count for " + year,
    "select '" +
      year +
      "-Q'||((cast(strftime('%m',purchased) as int)-1)/3+1),count(*) from orders where strftime('%Y',purchased)='" +
      year +
      "' group by 1 order by 1",
    "orders",
  );
}
add(
  "Revenue by seller state",
  "Sales by merchant state",
  "select state,round(sum(price),2) from sellers join items using(seller_id) group by 1 order by 2 desc,1 limit 10",
  "items sellers",
);
add(
  "Top 5 categories by review score",
  "Top 5 product categories by rating",
  "select category,round(avg(rating),2) from reviews join (select distinct order_id,category from items join products using(product_id)) using(order_id) group by 1 order by 2 desc,1 limit 5",
  "reviews items products orders".replace(" orders", ""),
);
add(
  "Top 5 cities by orders",
  "Top 5 customer cities by order count",
  "select city,count(*) from orders join customers using(customer_id) group by 1 order by 2 desc,1 limit 5",
  "orders customers",
);
export default cases;
