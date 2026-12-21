import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.editorial_review import render, title_rows


class EditorialReviewTests(TestCase):
    item = dict(id='intro', kind='Introduction', article='Article', original='Heading',
                proposed='New text', placement='Before the heading', reason='Context',
                url='https://vitamindwiki.com/pages/example/')

    def test_data_is_literal_and_version_changes_with_the_draft(self):
        item = dict(self.item, proposed='</script><script>alert(1)</script>')
        page = render(dict(items=[item]))
        self.assertNotIn(item['proposed'], page)
        data = re.search(r'id="packet">(.*?)</script>', page)[1]
        self.assertEqual(json.loads(data)['items'], [item])
        version = re.search(r"const version = '([0-9a-f]+)'", page)[1]
        self.assertIn(version, render(dict(items=[item])))
        self.assertNotIn(version, render(dict(items=[self.item])))

    def test_ambiguous_or_invalid_packets_fail(self):
        for items in ([], [self.item, self.item], [dict(self.item, placement='')],
                      [dict(self.item, proposed=' ')], [dict(self.item, clicks=-1)],
                      [dict(self.item, source='javascript:alert(1)')],
                      [dict(self.item, url='https://other.example/pages/article/')],
                      [dict(self.item, kind='Link', target=self.item['url'], targetTitle='Self')],
                      [dict(self.item, kind='Title')]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                render(dict(items=items))

    def test_option_20_import_excludes_non_rewrites_and_preserves_warnings(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'titles.csv'
            path.write_text('result,page_id,original_title,suggested_title,reason,url,check,tags_removed\n'
                            'blocked,1,Example,Ignore,Blocked,invalid,,\n'
                            'keep,2,Example,,Keep,invalid,,\n'
                            'rewrite,3,Example,New,Why,https://vitamindwiki.com/pages/example/,'
                            'Check number,rct\n', encoding='utf-8-sig')
            rows = list(title_rows(path))
        self.assertEqual([row['id'] for row in rows], ['title-3'])
        self.assertIn('Check number', rows[0]['reason'])
        self.assertIn('rct', rows[0]['reason'])
        self.assertIn('New', render(dict(items=rows)))
