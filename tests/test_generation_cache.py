import unittest
from unittest.mock import Mock, patch

from network_sql.generation_cache import get_or_generate


class GenerationCacheTests(unittest.TestCase):
    def test_reuse_provider_context_and_bounded_storage(self):
        cache, model = {}, Mock(return_value='SELECT 1')
        messages = [{'role': 'user', 'content': 'one'}]
        self.assertEqual(get_or_generate(messages, cache, model), ('SELECT 1', False))
        self.assertEqual(get_or_generate(messages, cache, model), ('SELECT 1', True))
        self.assertEqual(model.call_count, 1)
        with patch.dict('os.environ', {'LLM_MODEL': 'different-model'}):
            self.assertEqual(get_or_generate(messages, cache, model)[1], False)
        for i in range(20):
            get_or_generate([{'role':'user','content':str(i)}], cache, model)
        self.assertEqual(len(cache), 10)

    def test_failed_or_empty_generation_is_not_cached(self):
        cache = {}
        with self.assertRaises(ValueError):
            get_or_generate([], cache, Mock(side_effect=ValueError('HTTP 429')))
        self.assertEqual(cache, {})
        for value in [None, '', '  ']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                get_or_generate([], cache, Mock(return_value=value))
        self.assertEqual(cache, {})

    def test_fresh_request_replaces_cached_sql(self):
        cache = {}
        get_or_generate([], cache, Mock(return_value='SELECT 1'))
        self.assertEqual(get_or_generate([], cache, Mock(return_value='SELECT 2'), fresh=True), ('SELECT 2', False))
        self.assertEqual(get_or_generate([], cache, Mock(side_effect=AssertionError('cached'))), ('SELECT 2', True))
