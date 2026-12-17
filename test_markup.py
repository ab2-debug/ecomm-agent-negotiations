"""Offer markup tests. python -m unittest test_markup -v"""

import json
import re
import unittest
from dataclasses import replace

from offer_engine.policy import ProductPolicy
from web.markup import head_tags, product_jsonld

DAYBED = ProductPolicy(product_id="p1", title="Nordic Solid Oak Daybed",
                       list_price=1000, target_price=890, floor_price=850,
                       listing={"title": "Nordic Solid Oak Daybed",
                                "description": "Solid oak daybed."})
URL = "https://shop.example/apps/offer/nordic-oak-daybed"


class MarkupTests(unittest.TestCase):
    def test_price_matches_the_visible_list_price(self):
        data = product_jsonld(DAYBED, URL)
        self.assertEqual(data["offers"]["price"], "1000.00")
        self.assertIn("Offers considered.", data["description"])
        self.assertEqual(data["potentialAction"]["target"]["urlTemplate"], URL)

    def test_never_contains_target_or_floor(self):
        for policy in (DAYBED, replace(DAYBED, target_price=901, floor_price=777)):
            tags = head_tags(policy, URL)
            numbers = set(re.findall(r"\d+", tags))
            for secret in (policy.target_price, policy.floor_price):
                self.assertNotIn(str(secret), numbers)

    def test_output_is_valid_and_escaped(self):
        evil = replace(DAYBED, listing={"title": 'Bed</script><b>"x"',
                                        "description": "</script>"})
        tags = head_tags(evil, URL + '?a="1"&b=2')
        self.assertEqual(tags.count("</script>"), 1)
        self.assertIn('href="https://shop.example/apps/offer/nordic-oak-daybed'
                      '?a=&quot;1&quot;&amp;b=2"', tags)
        body = tags.split(">\n", 2)[2].rsplit("\n</script>", 1)[0]
        self.assertEqual(json.loads(body)["name"], 'Bed</script><b>"x"')


if __name__ == "__main__":
    unittest.main()
