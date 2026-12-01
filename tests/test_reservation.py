import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import reservation_tools as r


class RestaurantTests(unittest.TestCase):
    query = dict(query="Italian", city="San Francisco", date="2030-01-02", time="19:00", party_size=2)
    raw = dict(offer_id="saved-slot", restaurant="Bay Kitchen", expires_at="2099-01-01T00:00:00Z",
               terms="No deposit or guarantee.", time="19:15", fee_minor=0)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, DAYBOOK_DATA_DIR=tmp.name, DAYBOOK_BOOKING_ENDPOINT="https://provider.example/service")
        env.start()
        self.addCleanup(env.stop)

    def offer(self):
        with patch.object(r, "post", return_value={"offers": [self.raw]}):
            result = r.execute("search_restaurants", self.query)
        choice = result["offers"][0]
        return dict(request_id=str(uuid4()), offer_id=choice["offer_id"], terms=choice["terms"])

    def test_handoff(self):
        with patch.dict(os.environ, DAYBOOK_BOOKING_ENDPOINT=""), patch.object(r,"post") as send:
            f = r.execute("search_restaurants", self.query)
            self.assertEqual(f["status"],"handoff")
            target = urlsplit(f["url"])
            self.assertEqual((target.scheme, target.netloc, target.path), ("https", "www.opentable.com", "/s/"))
            self.assertEqual(parse_qs(target.query), {"term": ["Italian San Francisco"],
                                                      "dateTime": ["2030-01-02T19:00"], "covers": ["2"]})
            send.assert_not_called()

    def test_only_free_unexpired_offers(self):
        bad = [dict(self.raw, fee_minor=2), dict(self.raw, fee_minor=False), dict(self.raw, expires_at="2000-01-01T00:00:00Z")]
        with patch.object(r,"post",return_value={"offers":bad}):
            self.assertEqual(r.execute("search_restaurants", self.query)["offers"], [])

    def test_book_retry_and_cancel(self):
        args = self.offer()
        with self.assertRaises(r.BookingError):
            r.execute("book_restaurant", dict(args, terms="different"))
        reply = dict(status="confirmed", confirmation_id="BK723", cancel_fee_minor=0, cancel_terms="Cancel anytime.")
        with patch.object(r,"post",return_value=reply) as send:
            result = r.execute("book_restaurant", args)
            self.assertEqual(r.execute("book_restaurant", args), result)
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[2]["maximum_charge_minor"],0)
        args2 = dict(request_id=str(uuid4()), confirmation_id="BK723", terms=result["cancel_terms"])
        with patch.object(r,"post",return_value=dict(status="cancelled",confirmation_id="BK723")) as send:
            self.assertEqual(r.execute("cancel_restaurant",args2)["status"],"cancelled")
            self.assertEqual(r.execute("cancel_restaurant",args2)["status"],"cancelled")
            self.assertEqual(send.call_count,1)

    def test_uncertain_receipt_blocks_resubmit(self):
        args = self.offer()
        with patch.object(r,"post",return_value={"status":"confirmed"}) as send:
            self.assertEqual(r.execute("book_restaurant", args)["status"],"uncertain")
            self.assertEqual(r.execute("book_restaurant", args)["status"],"uncertain")
            with self.assertRaises(r.BookingError):
                r.execute("book_restaurant", dict(args,request_id=str(uuid4())))
            self.assertEqual(send.call_count,1)

    def test_untrusted_inputs(self):
        with self.assertRaises(r.BookingError):
            r.execute("search_restaurants", dict(self.query, url="https://other.example"))
        with patch.dict(os.environ,DAYBOOK_BOOKING_ENDPOINT="http://other.example"):
            with self.assertRaises(r.BookingError):
                r.execute("search_restaurants",self.query)
