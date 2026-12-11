import io
import json
import unittest
from unittest.mock import patch

import feed_ingest


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class FeedPaginationTests(unittest.TestCase):
    def test_fetch_feed_follows_same_origin_pages(self):
        pages = {
            "https://feed.example.test/items?page=1": {"products": [{"sku": "a"}], "next": "?page=2"},
            "https://feed.example.test/items?page=2": {"products": [{"sku": "b"}], "next": None},
        }

        def open_page(request, timeout):
            self.assertEqual(timeout, 15)
            self.assertEqual(request.get_header("Authorization"), "Bearer demo-token")
            return FakeResponse(json.dumps(pages[request.full_url]).encode())

        with patch.object(feed_ingest.urllib.request, "urlopen", side_effect=open_page):
            payload = feed_ingest.fetch_feed("https://feed.example.test/items?page=1", "demo-token")

        self.assertEqual(payload["products"], [{"sku": "a"}, {"sku": "b"}])

    def test_refuses_cross_origin_pagination(self):
        response = FakeResponse(json.dumps({"products": [], "next": "https://other.example.test/page"}).encode())
        with patch.object(feed_ingest.urllib.request, "urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "authorized feed origin"):
                feed_ingest.fetch_feed("https://feed.example.test/items", "demo-token")


if __name__ == "__main__":
    unittest.main()
