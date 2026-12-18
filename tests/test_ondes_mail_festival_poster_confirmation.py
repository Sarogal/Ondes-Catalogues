"""Synthetic geometric poster cases, no real organizer image in Git."""
import unittest
from unittest.mock import patch

from scripts import ondes_mail_festival_poster_confirmation as poster
from scripts import ondes_mail_ocr_geometry as geometry
from test_ondes_mail_festival_confirmation import mail,GO,CAT


def grid(*lines):
    words=[]
    for i,line in enumerate(lines):
        x=10
        for token in line.split():
            w=len(token)*8
            words.append({"text":token,"confidence":95,"box":[x,10+i*40,w,18],
                          "review_only":True})
            x+=w+5
    return {"schema":geometry.SCHEMA,"width":1200,"height":1200,"words":words}


class FestivalPosterConfirmationTests(unittest.TestCase):
    def preview(self,*lines):
        with patch.object(poster.documents,"isolated_text",return_value=grid(*lines)) as reader:
            r=poster.preview(mail(),GO,CAT)
        reader.assert_called_once()
        self.assertFalse(r["publicationAllowed"])
        self.assertFalse(r["lineupInferred"])
        self.assertFalse(r["venueInferred"])
        self.assertEqual(r["productionWrites"],0)
        return r

    def test_explicit_date_city_and_labelled_prices(self):
        r=self.preview("22/05/2027","SAINT EXEMPLE (38160)","PAF 25€ PREV 22€","live 19H")
        self.assertEqual(r["status"],"simulated",r)
        self.assertEqual((r["dateOutcome"],r["cityOutcome"]),("matching","matching"))
        self.assertEqual(r["postalCodeOutcome"],"review")
        self.assertEqual((r["priceLabelsRead"],r["timeLabelsRead"]),(2,1))
        self.assertNotIn("38160",repr(r))
        self.assertNotIn("25",repr(r))

    def test_conflicting_dates_cities_and_price_labels_hold(self):
        for lines in (("23/05/2027",),("22/05/2027","23/05/2027"),
                      ("AUTRE VILLE (38160)",),("PREV 22€","PREVENTE 24€")):
            r=self.preview(*lines)
            self.assertEqual((r["status"],r["reason"]),("held","poster_conflict"),r)

    def test_unlabelled_times_and_logos_not_inferred(self):
        r=self.preview("FI XT URE","18H / live 19H","22€ 25€")
        self.assertEqual(r["status"],"simulated")
        self.assertEqual((r["dateOutcome"],r["cityOutcome"]),("unread","unread"))
        self.assertEqual((r["priceLabelsRead"],r["timeLabelsRead"]),(0,0))

    def test_low_confidence_and_wide_gap_never_form_date(self):
        data=grid("22/05/2027")
        data["words"][0]["confidence"]=80
        with patch.object(poster.documents,"isolated_text",return_value=data):
            r=poster.preview(mail(),GO,CAT)
        self.assertEqual(r["dateOutcome"],"unread")
        data=grid("SAINT EXEMPLE (38160)")
        data["words"][-1]["box"][0]+=100
        with patch.object(poster.documents,"isolated_text",return_value=data):
            r=poster.preview(mail(),GO,CAT)
        self.assertEqual(r["cityOutcome"],"unread")

    def test_worker_failure_privacy_and_missing_image(self):
        for value in ("22/05/2027",grid("Sous embargo")):
            with patch.object(poster.documents,"isolated_text",return_value=value):
                r=poster.preview(mail(),GO,CAT)
            self.assertEqual((r["status"],r["reason"]),("held","poster_worker_held"))
        with patch.object(poster.documents,"isolated_text",side_effect=ValueError):
            self.assertEqual(poster.preview(mail(),GO,CAT)["reason"],"poster_worker_held")
        with patch.object(poster.documents,"isolated_text") as reader:
            self.assertEqual(poster.preview(mail(image=False),GO,CAT)["reason"],"image_missing")
            reader.assert_not_called()
