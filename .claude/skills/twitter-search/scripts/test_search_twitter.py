import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from search_twitter import TwitterAPIClient


@patch.dict(os.environ, {"BLIPBIRD_API_KEY": "new", "TWITTER_API_KEY": "old"}, clear=True)
@patch.object(httpx.AsyncClient, "get", new_callable=AsyncMock)
class ReaderTest(unittest.IsolatedAsyncioTestCase):
    async def test_top_limit(self, get):
        get.return_value = httpx.Response(
            200, json={"tweets": [{"id": "1"}, {"id": "2"}]},
            request=httpx.Request("GET", "https://api.blipbird.com"),
        )
        rows = await TwitterAPIClient().search_tweets("$SOL", 1, "Top")
        self.assertEqual([r.id for r in rows], ["1"])
        self.assertEqual(get.await_args.kwargs["params"], {"query": "$SOL", "queryType": "Top"})
        self.assertEqual(get.await_args.kwargs["headers"]["X-API-Key"], "new")
        self.assertEqual(get.await_args.args[0], "https://api.blipbird.com/twitter/tweet/advanced_search")

    async def test_timeline_cursor_cycle(self, get):
        get.side_effect = [
            httpx.Response(200, json={
                "data": {"tweets": [{"id": i}]}, "has_next_page": True, "next_cursor": "same"
            }, request=httpx.Request("GET", "https://api.blipbird.com"))
            for i in ("1", "2")
        ]
        rows = await TwitterAPIClient().get_user_tweets(username="ada")
        self.assertEqual([r.id for r in rows], ["1", "2"])
        self.assertEqual(get.await_count, 2)

    async def test_explicit_legacy_key(self, get):
        get.return_value = httpx.Response(410, request=httpx.Request("GET", "https://api.twitterapi.io"))
        with self.assertRaisesRegex(ValueError, "410"):
            await TwitterAPIClient("explicit").search_tweets("abc")
        self.assertEqual(get.await_args.kwargs["headers"]["X-API-Key"], "explicit")
        self.assertTrue(get.await_args.args[0].startswith("https://api.twitterapi.io/"))
