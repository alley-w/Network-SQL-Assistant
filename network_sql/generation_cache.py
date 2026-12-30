"""Bounded session-owned SQL cache; never caches provider errors or API keys."""
import hashlib
import json
import os


def cache_key(messages):
    context = {'messages': messages, 'model': os.environ.get('LLM_MODEL', ''),
               'base_url': os.environ.get('LLM_BASE_URL', '')}
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()


def get_or_generate(messages, cache, generate, *, fresh=False):
    key = cache_key(messages)
    if not fresh and key in cache:
        return cache[key], True
    sql = generate(messages)
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError('The model returned no SQL text.')
    sql = sql.strip()
    # Refresh insertion order for the most recently requested question.
    cache.pop(key, None)
    cache[key] = sql
    while len(cache) > 10:
        cache.pop(next(iter(cache)))
    return sql, False
