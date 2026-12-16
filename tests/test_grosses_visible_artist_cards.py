import unittest

from scripts.grossesondes_visible_artist_cards import read_artist_cards


KNOWN = ["Old Thunder", "Iron Wolf"]


def card(name, *, image=False, classes="artist-card"):
    label = ('<img src="/picture.svg" alt="' + name + '">' if image
             else '<h3>' + name + '</h3>')
    return '<div class="' + classes + '">' + label + '</div>'


def programme(extra="", known=True):
    return ('<section id="programmation">'
            + (card("Old Thunder", image=True) + card("Iron Wolf") if known else "")
            + extra + "</section>")


class VisibleArtistCardsTests(unittest.TestCase):
    def names(self, html, known=KNOWN):
        return [r["name"] for r in read_artist_cards(html, known)]

    def test_logo_alt_and_text_labels_are_observed_without_network(self):
        rows = read_artist_cards(programme(
            card("New Storm", image=True) + card("Dark River")), KNOWN)
        self.assertEqual([r["name"] for r in rows],
                         ["Old Thunder", "Iron Wolf", "New Storm", "Dark River"])
        self.assertEqual([r["already_known"] for r in rows],
                         [True, True, False, False])
        self.assertTrue(all(r["publication_authorized"] is False for r in rows))

    def test_semantic_article_with_listening_link(self):
        article = ('<article><img alt="New Storm" src="/logo.svg">'
                   '<p>Noise rock</p><a href="https://open.spotify.com/artist/123">'
                   'Ecouter</a></article>')
        self.assertIn("New Storm", self.names(programme(article)))
        self.assertNotIn("New Storm", self.names(programme(
            article.replace("open.spotify.com", "fake.example"))))

    def test_ambiguous_label_and_alt_are_not_two_bands(self):
        extra = ('<div class="artist-card"><h3>New Storm</h3>'
                 '<img alt="Other Artist"></div>')
        self.assertEqual(self.names(programme(extra)), KNOWN)

    def test_dedicated_name_overrides_genre_heading(self):
        extra = ('<div class="artist-card"><h3>Black metal</h3>'
                 '<span class="artist-name">New Storm</span>'
                 '<img alt="New Storm"></div>')
        self.assertEqual(self.names(programme(extra)), KNOWN + ["New Storm"])

    def test_outside_programme_and_hidden_content_ignored(self):
        extra = ('<div hidden>' + card("Hidden Band") + '</div>'
                 '<div aria-hidden="true">' + card("Invisible Band") + '</div>'
                 '<div style="display: none">' + card("Invisible Group") + '</div>'
                 '<script>' + card("Script Band") + '</script>'
                 '<aside>' + card("Sponsor Band") + '</aside>')
        self.assertEqual(self.names(programme(extra) + card("Outside Band")), KNOWN)

    def test_filename_placeholder_and_free_text_not_names(self):
        extra = ('<div class="artist-card"><img src="/unknown-group.svg"></div>'
                 + card("Photo de groupe", image=True)
                 + card("A venir")
                 + '<p>Free Text Artist</p>')
        self.assertEqual(self.names(programme(extra)), KNOWN)

    def test_duplicate_names_normalized(self):
        extra = card("NEW STORM") + card("New-Storm", image=True)
        self.assertEqual(self.names(programme(extra)), KNOWN + ["NEW STORM"])

    def test_no_scope_no_anchors_and_ambiguous_scopes_reject(self):
        self.assertEqual(self.names(card("Old Thunder") + card("Iron Wolf")), [])
        self.assertEqual(self.names(programme(card("New Storm"), known=False)), [])
        self.assertEqual(self.names(programme() + programme(card("New Storm"))), [])

    def test_one_known_artist_can_anchor_small_roster(self):
        self.assertEqual(self.names(programme(), ["Iron Wolf"]), KNOWN)

    def test_cms_div_name_with_exact_named_artist_link(self):
        extra = ('<article class="site-card"><span>Post-metal</span>'
                 '<div class="site-c-name">Storm &amp; River</div>'
                 '<p>Description of the band.</p>'
                 '<a aria-label="Écouter Storm &amp; River" '
                 'href="https://open.spotify.com/intl-fr/artist/Ab123">'
                 'Écouter</a></article>')
        self.assertEqual(self.names(programme(extra)), KNOWN + ["Storm & River"])

    def test_named_link_without_visible_exact_name_is_not_evidence(self):
        extra = ('<article><p>We like New Storm in this scene.</p>'
                 '<a aria-label="Écouter New Storm" '
                 'href="https://open.spotify.com/artist/Ab123">Écouter</a></article>')
        self.assertEqual(self.names(programme(extra)), KNOWN)

    def test_playlist_or_foreign_link_does_not_corroborate_div(self):
        extra = ('<article><div>New Storm</div>'
                 '<a aria-label="Écouter New Storm" '
                 'href="https://open.spotify.com/playlist/Ab123">Écouter</a></article>')
        self.assertEqual(self.names(programme(extra)), KNOWN)
        self.assertEqual(self.names(programme(extra.replace(
            "open.spotify.com/playlist", "example.com/artist"))), KNOWN)

    def test_conflicting_logo_and_named_link_is_ambiguous(self):
        extra = ('<article><img alt="New Storm">'
                 '<a aria-label="Écouter Other Name" '
                 'href="https://open.spotify.com/artist/Ab123">Écouter</a></article>')
        self.assertEqual(self.names(programme(extra)), KNOWN)

    def test_invalid_input_is_not_evidence(self):
        for value in (None, {}, "", "x" * 1_400_001):
            self.assertEqual(self.names(value), [])
        self.assertEqual(self.names(programme(), []), [])
        self.assertEqual(self.names(programme(), [None]), [])


if __name__ == "__main__":
    unittest.main()
