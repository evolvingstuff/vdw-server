from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase
from PIL import Image

from pages.article_images import CDN, image_sizes, reserve_image_space
from pages.views import prepare_content_html
from scripts.image_sizes import dimensions


class ArticleImageTests(SimpleTestCase):
    def test_image_headers(self):
        for kind in ('JPEG', 'PNG', 'GIF', 'WEBP'):
            with self.subTest(kind=kind):
                data = BytesIO()
                Image.new('RGB', (744, 494)).save(data, format=kind)
                self.assertEqual(dimensions(data.getvalue()), (744, 494))

    def test_manifest_and_article_pipeline(self):
        self.assertEqual(image_sizes()['jpg/gominak-2012.jpg'], [744, 494])
        self.assertTrue(all(0 < w <= 50000 and 0 < h <= 50000 for w, h in image_sizes().values()))
        src = CDN + 'jpg/gominak-2012.jpg'
        body = f'<img src="{src}" alt="chart" width="600"><img src="{src}">'
        result = prepare_content_html(body)
        self.assertIn(f'<img height="398" src="{src}" alt="chart" width="600">', result)
        self.assertIn(f'<img width="744" height="494" loading="lazy" src="{src}">', result)
        self.assertEqual(reserve_image_space(result), result)

    @patch('pages.article_images.image_sizes', return_value={'a.png': [40, 20]})
    def test_preserve_unmatched_and_custom_layouts(self, _):
        for tag in (f'<img src="{CDN}other.png">', '<img src="https://example.org/a.png">',
                    f'<img data-src="{CDN}a.png">', f'<img src="{CDN}a.png" width="90%">',
                    f'<img src="{CDN}a.png" height="80">', f'<img src="{CDN}a.png" srcset="b.png">',
                    f'<img width="50" height="50" src="{CDN}a.png">'):
            self.assertEqual(reserve_image_space(tag), tag)
        image = f"<img alt='x > y' src='{CDN}a.png' width='34' />"
        self.assertIn('height="17"', reserve_image_space(image))
