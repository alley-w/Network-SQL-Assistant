"""Train a compact metric classifier and a latent semantic index for browser inference."""
import json
import re
from pathlib import Path
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import normalize

root = Path(__file__).resolve().parent
# Each group describes an analytical concept. Questions used for evaluation are stored separately.
concepts = {
    'revenue': ('items','revenue|sales|gross sales|merchandise value|gmv|total income|money earned|turnover|sales revenue|sales amount|total spend|earnings|sold value|revenue generated'),
    'orders': ('orders','orders|order count|number of orders|purchases|order volume|total transactions|how many purchases|orders placed|how many orders|delivered orders|purchase count'),
    'buyers': ('customers','buyers|customers|unique customers|distinct buyers|shoppers|number of customers|unique purchasers|customer count|people bought|active customers|customer base'),
    'freight': ('items','freight|freight cost|shipping costs|shipping charges|total shipping|freight fees|cost of shipping|delivery fees|shipping spend'),
    'units': ('items','items sold|units sold|items purchased|products sold|number of items|units|sales volume|quantity sold|pieces sold|item count'),
    'aov': ('items','average order value|aov|average basket size|average order amount|mean order value|average spend per order|revenue per order|average purchase amount|average sale value'),
    'price': ('items','average price|average item price|mean product price|unit price|average selling price|mean item price|average cost per item'),
    'rating': ('reviews','rating|average rating|reviews|review scores|customer satisfaction|star rating|average score|review rating|customer feedback|average stars'),
    'delivery': ('orders','delivery time|delivery days|average time to deliver|shipping time|days to deliver|delivery speed|how long delivery takes|delivery duration|time to delivery|days shipping took'),
    'merchants': ('sellers','merchants|seller count|number of sellers|distinct vendors|active sellers|how many sellers|number of merchants|unique sellers'),
}
dims = {
    'products':'by category|product categories|by product category|categories|product type|each category|category breakdown',
    'orders':'monthly|by month|by year|quarterly|by quarter|yearly|over time|monthly trend|in 2017|each month|by day',
    'customers':'customer state|by state|by city|by region|customer locations|buyer states|cities|city|in sao paulo|states',
    'sellers':'by seller state|merchant locations|vendor states|by seller|seller location|seller states'
}
schema=json.loads((root/'schema.json').read_text())
docs={t:[t,*d['columns']] for t,d in schema.items()}
texts,labels,corpus=[],[],[]
for metric,(table,words) in concepts.items():
    phrases=words.split('|')
    docs[table]+=phrases
    corpus.append(' '.join(phrases))
    for phrase in phrases:
        for prefix in ('','compare total ','show me ','find the '):
            texts.append(prefix+phrase)
            labels.append(metric)
            corpus.append(phrase+' '+phrases[0]+' '+phrases[1])
for table, words in dims.items():
    docs[table]+=words.split('|')
    corpus.extend([words.replace('|',' ')]*2)
    corpus.extend([p+' '+table for p in words.split('|')])
docs={k:' '.join(v).replace('_',' ') for k,v in docs.items()}
vector=TfidfVectorizer(token_pattern=r'[a-z0-9]+',sublinear_tf=True)
x=vector.fit_transform(corpus+list(docs.values())+texts)
lsa=TruncatedSVD(n_components=24,random_state=42).fit(x)
clf=LogisticRegression(C=12,max_iter=500).fit(vector.transform(texts),labels)
def arr(x):
    return x.round(6).tolist()
out=dict(vocab=vector.get_feature_names_out().tolist(),idf=arr(vector.idf_),axes=arr(lsa.components_),
         docs=docs,vectors=arr(normalize(lsa.transform(vector.transform(docs.values())))),
         classes=clf.classes_.tolist(),weights=arr(clf.coef_),bias=arr(clf.intercept_))
(root/'model.json').write_text(json.dumps(out,separators=(',',':')))
print(len(labels),'training texts,',len(out['vocab']),'features')
