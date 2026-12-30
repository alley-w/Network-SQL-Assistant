// A bounded analytical grammar. Only the expressions in this catalog enter SQL.
export const metrics = {
  revenue: [
    "Revenue",
    "ROUND(SUM(items.price), 2)",
    "items",
    "BRL",
    "Sum of item prices, excluding freight.",
  ],
  orders: [
    "Orders",
    "COUNT(DISTINCT orders.order_id)",
    "orders",
    "count",
    "Distinct delivered orders.",
  ],
  buyers: [
    "Unique customers",
    "COUNT(DISTINCT customers.buyer_id)",
    "customers",
    "count",
    "Distinct buyer IDs, including repeat buyers once per group.",
  ],
  units: [
    "Units sold",
    "COUNT(*)",
    "items",
    "count",
    "Each order line represents one unit.",
  ],
  freight: [
    "Freight",
    "ROUND(SUM(items.freight), 2)",
    "items",
    "BRL",
    "Sum of freight charged across items.",
  ],
  price: [
    "Average item price",
    "ROUND(AVG(items.price), 2)",
    "items",
    "BRL",
    "Mean item price, excluding freight.",
  ],
  aov: [
    "Average order value",
    "ROUND(SUM(items.price)/COUNT(DISTINCT items.order_id), 2)",
    "items",
    "BRL",
    "Merchandise value divided by distinct orders within each group.",
  ],
  rating: [
    "Review score",
    "ROUND(AVG(reviews.rating), 2)",
    "reviews",
    "stars",
    "Mean order rating on a 1–5 scale. Multiple reviews are averaged per order.",
  ],
  delivery: [
    "Delivery time",
    "ROUND(AVG(orders.delivery_days), 2)",
    "orders",
    "days",
    "Mean days from purchase to delivery.",
  ],
  merchants: [
    "Active sellers",
    "COUNT(DISTINCT sellers.seller_id)",
    "sellers",
    "count",
    "Distinct sellers with delivered items.",
  ],
};
export const dims = {
  month: ["Month", "substr(orders.purchased, 1, 7)", "orders"],
  year: ["Year", "substr(orders.purchased, 1, 4)", "orders"],
  quarter: [
    "Quarter",
    "substr(orders.purchased, 1, 4) || '-Q' || ((CAST(substr(orders.purchased, 6, 2) AS INTEGER) + 2) / 3)",
    "orders",
  ],
  day: ["Date", "orders.purchased", "orders"],
  category: ["Product category", "products.category", "products"],
  state: ["Customer state", "customers.state", "customers"],
  city: ["Customer city", "customers.city", "customers"],
  seller_state: ["Seller state", "sellers.state", "sellers"],
  seller: ["Seller", "sellers.seller_id", "sellers"],
};
export const calendar = ["day", "month", "quarter", "year"];
export const modes = {
  graph: "Hybrid + graph",
  hybrid: "Hybrid",
  dense: "Dense",
  full: "Full schema",
};
const months =
  "january february march april may june july august september october november december".split(
    " ",
  );
const states =
  "AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split(
    " ",
  );
const names =
  "acre|alagoas|amapa|amazonas|bahia|ceara|distrito federal|espirito santo|goias|maranhao|mato grosso|mato grosso do sul|minas gerais|para|paraiba|parana|pernambuco|piaui|rio de janeiro|rio grande do norte|rio grande do sul|rondonia|roraima|santa catarina|sao paulo|sergipe|tocantins".split(
    "|",
  );
const clean = (s) =>
  s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
const tokens = (s) => clean(s).split(" ").filter(Boolean);
const dot = (x, y) => x.reduce((s, a, i) => s + a * y[i], 0);
const unit = (x) => {
  const n = Math.sqrt(dot(x, x)) || 1;
  return x.map((v) => v / n);
};
function vector(model, q) {
  const freq = {};
  for (const t of tokens(q)) freq[t] = (freq[t] || 0) + 1;
  return unit(
    model.vocab.map((t, i) =>
      freq[t] ? (1 + Math.log(freq[t])) * model.idf[i] : 0,
    ),
  );
}
export function rank(model, q, mode) {
  const x = vector(model, q),
    query = unit(model.axes.map((row) => dot(row, x)));
  const docs = Object.values(model.docs).map(tokens),
    N = docs.length,
    mean = docs.reduce((n, d) => n + d.length, 0) / N;
  const kw = [...new Set(tokens(q))].filter(
    (t) =>
      !["the", "in", "by", "for", "of", "a", "to", "show", "me"].includes(t),
  );
  const bm = docs.map((d) =>
    kw.reduce((s, t) => {
      const f = d.filter((w) => w === t).length,
        df = docs.filter((v) => v.includes(t)).length;
      return (
        s +
        (Math.log(1 + (N - df + 0.5) / (df + 0.5)) * f * 2.2) /
          (f + 1.2 * (0.25 + (0.75 * d.length) / mean))
      );
    }, 0),
  );
  return Object.keys(model.docs)
    .map((table, i) => {
      const dense = dot(query, model.vectors[i]),
        lexical = bm[i] / (Math.max(...bm) || 1);
      return {
        table,
        dense,
        lexical,
        score: mode === "dense" ? dense : 0.55 * dense + 0.45 * lexical,
      };
    })
    .sort((a, b) => b.score - a.score);
}
export function connect(schema, seeds) {
  const path = [...seeds.slice(0, 1)],
    edges = [];
  for (const dest of seeds.slice(1)) {
    if (path.includes(dest)) continue;
    const queue = path.map((t) => [t, []]),
      seen = new Set(path);
    while (queue.length) {
      const [u, steps] = queue.shift();
      if (u === dest) {
        for (const edge of steps) {
          path.push(edge.to);
          edges.push(edge);
        }
        break;
      }
      for (const [a, info] of Object.entries(schema))
        for (const [key, b] of info.links) {
          const v = a === u ? b : b === u ? a : null;
          if (!v || seen.has(v)) continue;
          seen.add(v);
          queue.push([v, [...steps, { from: u, to: v, key }]]);
        }
    }
    if (!path.includes(dest)) throw Error("Missing join path to " + dest);
  }
  return { path, edges };
}
function metricFor(model, q) {
  if (
    /\b(average order|aov|mean order|per order|average basket|average purchase)/.test(
      q,
    )
  )
    return "aov";
  if (
    /\b(products|items|units) (were |have been |did we )?(sold|sell)\b/.test(q)
  )
    return "units";
  if (
    /\b(sales volume|items sold|units sold|products sold|quantity|pieces)\b/.test(
      q,
    )
  )
    return "units";
  if (
    /\b(shipping time|deliver\w* (time|speed|days|duration)|days to deliver|time to deliver|how long)\b/.test(
      q,
    )
  )
    return "delivery";
  if (/\b(freight|shipping|delivery fees)\b/.test(q)) return "freight";
  if (/\b(stars?|reviews?|ratings?|satisfaction|feedback|scores?)\b/.test(q))
    return "rating";
  const focus = q
    .replace(/\b(?:top|bottom) \d+ (sellers|customers) by /g, "")
    .replace(
      /\b(by|per|each|across|grouped by) (product |customer |seller )?(states?|cities|city|categor\w*|months?|quarter|year|sellers?)\b/g,
      "",
    )
    .replace(/\b(customer|seller) (states?|cities|city)\b/g, "");
  if (
    !/\b(orders?|purchases?|transactions?|sales|revenue|income|earned|gmv|merchandise|turnover|earnings|spend|units?|items?|price|buyers?|shoppers?|customers?|people|purchasers?|merchants?|sellers?|vendors?)\b/.test(
      focus,
    )
  )
    return null;
  const x = vector(model, focus);
  const scores = model.weights.map((w, i) => dot(w, x) + model.bias[i]);
  return model.classes[scores.indexOf(Math.max(...scores))];
}
export function parse(model, question, prev = null) {
  const q = clean(question);
  if (
    !q ||
    /\b(drop|delete|update|insert|alter|create|select|write|truncate|attach|pragma|refunds?|profit|margin|net|cancel\w*|returns?|forecast\w*|predict\w*|median|percent\w*|growth|versus|vs|last|this year|today|yesterday|discounts?|payment\w*|undelivered|late|repeat|between|before|after|excluding|except|without|why)\b/.test(
      q,
    )
  )
    throw Error(
      "Try a delivered-order metric, such as revenue, order count, delivery time or review score. Use a specific date from Sep 2016 to Aug 2018.",
    );
  const follow =
    prev &&
    /^(and |what about |how about |now |instead |only |break |split |by |for |in |same |group )/.test(
      q,
    );
  const metric = metricFor(model, q) || (follow ? prev.metric : null);
  if (
    !metric ||
    (/\b(best|popular|popularity)\b/.test(q) &&
      !/\b(revenue|sales|orders|units|rating)\b/.test(q))
  )
    throw Error(
      "Which metric should I use? Try “Top 10 categories by revenue” or “Top 10 categories by units sold”.",
    );
  if (
    /\b(revenue|sales)\b.*\band\b.*\b(orders|ratings?|freight|customers|units)\b/.test(
      q,
    )
  )
    throw Error("Choose one metric at a time so each chart has a single unit.");
  let dim = /categor|product type/.test(q)
    ? "category"
    : /seller state|merchant state|vendor state/.test(q)
      ? "seller_state"
      : /\bcit(y|ies)\b/.test(q)
        ? "city"
        : /\bstates?\b|\bregion/.test(q)
          ? "state"
          : /by seller|top \d+ sellers|per seller/.test(q)
            ? "seller"
            : /quarter|\bqtr/.test(q)
              ? "quarter"
              : /\bmonths?\b|monthly|over time|trend/.test(q)
                ? "month"
                : /yearly|by year|each year|annually|per year/.test(q)
                  ? "year"
                  : /daily|by day|each day|per day/.test(q)
                    ? "day"
                    : null;
  if (!dim && follow && !/overall|total only/.test(q)) dim = prev.dim;
  if (
    /\b(top|bottom) (\d+ )?(customers|products|buyers)\b|\b(by|per) (customer|buyer|product)\b(?! (state|cit|categor|type))/.test(
      q,
    )
  )
    throw Error(
      "Try grouping by customer state, city, seller or product category.",
    );
  if (
    /\b(across|by|per) (week|weekday|zip|hour|date of delivery|country|payment|brand|gender)|\bweekly\b/.test(
      q,
    )
  )
    throw Error(
      "Try grouping by day, month, quarter, year, state, city or category.",
    );
  if (
    /\b(category|state|city|seller)\b/.test(q) &&
    /\b(monthly|quarterly|by month|by quarter|by year)\b/.test(q)
  )
    throw Error(
      "Choose one grouping, for example monthly revenue in SP or revenue by state in 2017.",
    );
  const years = q.match(/\b(?:19|20)\d\d\b/g) || [];
  if (years.length > 1 || years.some((y) => !/^201[678]$/.test(y)))
    throw Error(
      "Choose a single year from 2016 to 2018, or leave the year out to see all available dates.",
    );
  let year = years[0] || (follow ? prev.year : null);
  const m = months.findIndex((t) =>
    new RegExp("\\b(" + t + "|" + t.slice(0, 3) + ")\\b").test(q),
  );
  let month =
    m >= 0
      ? String(m + 1).padStart(2, "0")
      : follow && !years.length
        ? prev.month
        : null;
  if (month && !year)
    throw Error(
      "Please include a year with the month, for example “June 2018”.",
    );
  let state = follow ? prev.state : null;
  const matches = names
    .map((n, i) => [n, states[i]])
    .sort((a, b) => b[0].length - a[0].length);
  for (const [name, code] of matches)
    if (
      new RegExp(
        "\\b(in|from|for|only|state of) (" +
          name +
          "|" +
          code.toLowerCase() +
          ")\\b",
      ).test(q)
    ) {
      state = code;
      break;
    }
  if (/all states|nationwide/.test(q)) state = null;
  if (
    /\b(in|from) [a-z]/.test(q) &&
    !state &&
    m < 0 &&
    !/\bin (brazil|total|each|every|the dataset|all)\b/.test(q)
  )
    throw Error(
      "Use a Brazilian state name or code, such as “in SP”, or a month and year.",
    );
  if (
    /\bq[1-4]\b|\b20\d\d \d{1,2}\b|\b(under|above|more than|less than|at least)\b/.test(
      q,
    )
  )
    throw Error(
      "This view supports a year or named month, plus an optional customer state.",
    );
  const cap = q.match(/\b(?:top|bottom|first|lowest|highest) (\d+)\b/);
  const limit =
    /\b(which|what) (was the |is the )?(month|state|city|category|seller)\b/.test(
      q,
    ) && /highest|most|lowest|least/.test(q)
      ? 1
      : cap
        ? Math.min(100, Math.max(1, +cap[1]))
        : follow && dim === prev.dim
          ? prev.limit
          : calendar.includes(dim)
            ? 1000
            : 10;
  const asc = /bottom|lowest|smallest|least|fastest/.test(q);
  return {
    metric,
    dim,
    year,
    month,
    state,
    limit,
    asc,
    ranked: !!cap || asc || /highest|biggest|most/.test(q),
  };
}
export function plan(schema, model, question, mode = "graph", previous = null) {
  const intent = parse(model, question, previous),
    { metric, dim, year, month, state, limit, asc, ranked } = intent;
  const [label, expr, source, unit, description] = metrics[metric],
    group = dims[dim];
  const needed = [
    ...new Set(
      [
        source,
        group?.[2],
        year && "orders",
        state && "customers",
        metric === "merchants" && "items",
      ].filter(Boolean),
    ),
  ];
  const { path, edges } = connect(schema, needed);
  const ranking = rank(model, question, mode);
  const seeds = ranking.slice(0, 2).map((x) => x.table);
  // Retrieval is evaluated independently from semantic parsing. Graph repair uses catalog constraints.
  const context =
    mode === "full"
      ? Object.keys(schema)
      : mode === "graph"
        ? connect(schema, seeds).path
        : seeds;
  const missing = path.filter((t) => !context.includes(t));
  const joins = edges.map(
    ({ from, to, key }) =>
      "JOIN " + to + " ON " + from + "." + key + " = " + to + "." + key,
  );
  const filters = [];
  if (year)
    filters.push(
      "orders.purchased LIKE '" +
        year +
        "-" +
        (month ? month + "-" : "") +
        "%'",
    );
  if (state) filters.push("customers.state = '" + state + "'");
  const time = calendar.includes(dim) && !ranked;
  const value = metric === "rating" ? "reviews.rating" : "orders.delivery_days";
  let sql = [
    "SELECT " +
      (group ? group[1] + " AS " + dim + ",\n       " : "") +
      expr +
      " AS " +
      metric,
    "FROM " + source,
    ...joins,
    filters.length ? "WHERE " + filters.join("\n  AND ") : "",
    group ? "GROUP BY 1" : "",
    group
      ? "ORDER BY " +
        (time ? "1 ASC" : "2 " + (asc ? "ASC" : "DESC") + ", 1 ASC")
      : "",
    group ? "LIMIT " + limit : "",
  ]
    .filter(Boolean)
    .join("\n");
  // De-duplicate orders before averaging when a one-to-many join fans out a measure.
  if (["rating", "delivery"].includes(metric) && path.includes("items")) {
    const inner = sql.slice(sql.indexOf("FROM ")).split("\nGROUP BY")[0];
    sql =
      "WITH per_order AS (\n  SELECT DISTINCT " +
      group[1] +
      " AS " +
      dim +
      ", items.order_id, " +
      value +
      " AS measure\n  " +
      inner.replaceAll("\n", "\n  ") +
      "\n)\nSELECT " +
      dim +
      ", ROUND(AVG(measure), 2) AS " +
      metric +
      "\nFROM per_order\nGROUP BY 1\nORDER BY 2 " +
      (asc ? "ASC" : "DESC") +
      ", 1 ASC\nLIMIT " +
      limit;
  }
  return {
    sql: sql + ";",
    intent,
    label,
    unit,
    description,
    group: group?.[0],
    time,
    path,
    edges,
    ranking,
    context,
    missing,
  };
}
