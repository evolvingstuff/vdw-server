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


class ResponsiveImageTests(SimpleTestCase):
    def test_generated_logo_sizes_match_descriptors_and_save_bytes(self):
        from pages.article_images import IMAGES
        from scripts.responsive_images import LOGO_WIDTHS

        for width in LOGO_WIDTHS:
            path = IMAGES / f'logo-{width}.webp'
            with Image.open(path) as image:
                self.assertEqual(image.size, (width, round(width * 146 / 594)))
                self.assertEqual(image.format, 'WEBP')
            self.assertLess(path.stat().st_size, (IMAGES / 'logo.png').stat().st_size)

    def test_only_smaller_packaged_copies_appear_in_the_rendered_page(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from pages.article_images import available_variants
        from scripts.responsive_images import build_chart

        self.addCleanup(available_variants.cache_clear)
        key = 'png/chart.png'
        src = CDN + key
        with TemporaryDirectory() as work, patch('pages.article_images.image_sizes', return_value={key: [1400, 900]}):
            folder = Path(work)
            source = folder / key
            source.parent.mkdir()
            Image.new('RGB', (1400, 900), 'blue').save(source, compress_level=0)
            original = source.read_bytes()
            with patch('pages.article_images.IMAGES', folder):
                available_variants.cache_clear()
                tag = f'<img src="{src}" width="600" alt="Study">'
                self.assertNotIn('srcset', reserve_image_space(tag))
                files = build_chart(folder, key, folder / 'responsive')
                self.assertEqual(len(files), 3)
                self.assertEqual(source.read_bytes(), original)
                available_variants.cache_clear()
                output = prepare_content_html(tag)
                self.assertIn(f'{files[0]} 480w', output)
                self.assertIn(f'{src} 1400w', output)
                self.assertIn(f'src="{src}"', output)
                self.assertIn('alt="Study"', output)
                self.assertIn('height="386"', output)
                self.assertIn('min(92vw, 600px)', output)
                self.assertEqual(reserve_image_space(output), output)
                for attr in ['sizes="50vw"', 'style="width:50%"', 'height="300"', 'width="50%"']:
                    self.assertNotIn('srcset', reserve_image_space(f'<img src="{src}" {attr}>'))

    def test_mismatched_and_animated_images_are_never_replaced(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scripts.responsive_images import build_chart

        key = 'one.png'
        with TemporaryDirectory() as work, patch('pages.article_images.image_sizes', return_value={key: [800, 400]}):
            folder = Path(work)
            source = folder / key
            Image.new('RGB', (600, 400)).save(source)
            with self.assertRaisesRegex(ValueError, 'Size differs'):
                build_chart(folder, key, folder / 'out')
            Image.new('RGB', (800, 400)).save(source, save_all=True, append_images=[Image.new('RGB', (800, 400), 'red')])
            self.assertEqual(build_chart(folder, key, folder / 'out'), [])
            self.assertFalse((folder / 'out').exists())
