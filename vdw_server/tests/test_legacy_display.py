from django.test import SimpleTestCase

from helper_functions.html_cleanup import repair_display_macros
from pages.legacy_links import repair_padded_links
from pages.views import prepare_content_html


class PaddedLinkTests(SimpleTestCase):
    def test_exercise_paper_keeps_its_label_and_attributes(self):
        url = 'https://doi.org/10.3390/nu13072336'
        markup = f'<a class="paper" href="%20{url}" rel="external">FREE PDF</a>'
        self.assertEqual(prepare_content_html(markup), markup.replace('%20', ''))

    def test_repairs_padding_before_file_icons_and_doi_punctuation(self):
        paper = '<a href="%20https://doi.org/10.3390/test.%20">Study.</a>'
        self.assertEqual(prepare_content_html(paper), '<a href="https://doi.org/10.3390/test">Study</a>.')
        file = '<a href="https://example.org/attachments/a%20guide.pdf%20">Guide</a>'
        self.assertIn('href="https://example.org/attachments/a%20guide.pdf"', prepare_content_html(file))
        self.assertIn('file-icon', prepare_content_html(file))

    def test_targets_only_clear_external_padding(self):
        for target in ('https://pubmed.ncbi.nlm.nih.gov/12345',
                       'http://www.ncbi.nlm.nih.gov/pubmed/12345',
                       'https://www.sciencedirect.com/science/article/pii/S001',
                       'https://clinicaltrials.gov/study/NCT1234', 'https://example.org/'):
            with self.subTest(target=target):
                html = f"<a href='\xa0{target}%20%20'>Study</a>"
                fixed = repair_padded_links(html)
                self.assertEqual(fixed, f"<a href='{target}'>Study</a>")
                self.assertEqual(repair_padded_links(fixed), fixed)

    def test_preserves_parameters_fragments_relative_links_and_unknown_paths(self):
        html = (
            '<a href="https://example.org/?q=vitamin%20">Results</a>'
            '<a href="https://example.org/#part%20">Section</a>'
            '<a href="https://example.org/some%20file%20">Unknown</a>'
            '<a href="/pages/relative%20">Local</a>'
            '<a href="%20javascript:void(0)">Ignore</a>'
            '<img src="%20https://example.org/photo.jpg">'
        )
        self.assertEqual(repair_padded_links(html), html)
        self.assertEqual(repair_padded_links('<a href="%20https://example.org/?q=value%20">Link</a>'),
                         '<a href="https://example.org/?q=value%20">Link</a>')


class LegacyDisplayTests(SimpleTestCase):
    macro = ('__ ~~#00F:{SQL(db="vitamind" delim="</td>\n  <td>" raw="1")}SELECT COUNT(*) '
             'FROM <code>tiki_category_objects</code> WHERE <code>categId</code>=54{SQL}~~ __')

    def test_study_count_returns_to_one_column_without_inventing_a_value(self):
        row = f'<tr><td>Magnesium</td><td>{self.macro}</td><td>Next</td></tr>'
        fixed = prepare_content_html(row)
        self.assertEqual(fixed, '<tr><td>Magnesium</td><td>Not available</td><td>Next</td></tr>')
        self.assertEqual(repair_display_macros(fixed), fixed)

    def test_inline_count_preserves_both_neighbors(self):
        row = f'<td><a href="/pages/iodine/">Iodine</a> {self.macro}&nbsp;</td><td>Other</td>'
        self.assertEqual(repair_display_macros(row), row.replace(self.macro, ''))
        unknown = row.replace('COUNT(*)', 'OTHER')
        self.assertEqual(repair_display_macros(unknown), unknown)

    def test_only_known_linked_chart_is_replaced(self):
        url = '/pages/getting-vitamin-d-into-your-blood-and-cells/'
        for width in (600, 700):
            code = f'{{img fileId="2696" width ="{width}"}}'
            link = f'<a href="{url}">{code}</a>'
            self.assertEqual(prepare_content_html(link), f'<a href="{url}">View chart and description</a>')
            other = link.replace(url, '/another/') + code
            self.assertEqual(repair_display_macros(other), other)
