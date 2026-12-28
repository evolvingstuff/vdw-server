import io
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

from django.http import JsonResponse
from django.test import SimpleTestCase
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from pages.article_images import CDN
from . import mcp, pdfs
from .queries import ApiError

URL = CDN + 'pdf/paper.pdf'


def example_pdf(*texts, password=None):
    """Small real PDF with one simple text stream per nonblank page."""
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(612, 792)
        if not text:
            continue
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                                 NameObject('/Subtype'): NameObject('/Type1'),
                                 NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
        stream = DecodedStreamObject()
        stream.set_data(f'BT /F1 14 Tf 10 20 Td ({text}) Tj ET'.encode('ascii'))
        page[NameObject('/Contents')] = stream
    if password:
        writer.encrypt(password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class PdfTests(SimpleTestCase):
    def setUp(self):
        pdfs._cache.clear()
        self.addCleanup(pdfs._cache.clear)

    @patch('wiki_api.pdfs.HTTPSConnection')
    def test_list_only_wiki_pdfs_once_in_document_order(self, connection):
        html = f"""
            <!-- <a href="{CDN}pdf/hidden.pdf">Comment</a> -->
            <a href="{URL}#page=2">paper</a><a href="{URL}?v=1">again</a>
            <a href="https://example.org/paper.pdf">external</a>
            <a href="{CDN}pdf/../other.pdf">wrong folder</a>
            <a href="{CDN}pdf/%2Fother.pdf">encoded separator</a>
            <a href="{CDN}pdf/file.doc">other type</a>
            <a href="{CDN}_unknown/legacy.PDF">legacy</a>
            <a href="{CDN}pdf/paper-2.pdf">second</a>"""
        article = SimpleNamespace(slug='sample', content_html=html)
        with patch.object(pdfs, 'published_page', return_value=article), patch.object(pdfs, 'LIST_SIZE', 2):
            first = pdfs.list_pdfs('sample')
            last = pdfs.list_pdfs('sample', first['next_offset'])
            self.assertEqual(first['total'], 3)
            self.assertNotIn('next_offset', last)
            self.assertEqual([r['filename'] for r in first['results'] + last['results']],
                             ['paper.pdf', 'legacy.PDF', 'paper-2.pdf'])
            article.content_html = f'<a href="{URL}">moved</a>'
            self.assertEqual(pdfs.list_pdfs('sample')['results'][0], first['results'][0])
            self.assertRaises(ApiError, pdfs.list_pdfs, 'sample', -1)
        connection.assert_not_called()

    @patch('wiki_api.pdfs.HTTPSConnection')
    def test_fetch_extract_and_cache_with_page_numbers(self, connection):
        data = example_pdf('Paper title', '', 'Third page')
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.length = 0
        response.read.side_effect = [data, b'']
        article = SimpleNamespace(slug='one', content_html=f'<a href="{URL}">study</a>')
        with patch.object(pdfs, 'published_page', return_value=article):
            ref = pdfs.list_pdfs('one')['results'][0]['pdf_id']
            result = pdfs.read_pdf('one', ref)
            self.assertEqual(result['total_pages'], 3)
            self.assertEqual(result['pages'][0]['text'], 'Paper title')
            self.assertIn('OCR', result['warning'])
            self.assertEqual(pdfs.read_pdf('one', ref, page=3)['pages'], [{'page': 3, 'text': 'Third page'}])
            self.assertRaises(ApiError, pdfs.read_pdf, 'one', ref, page=4)
            self.assertRaises(ApiError, pdfs.read_pdf, 'one', ref, offset=500)
        connection.assert_called_once_with('d378j1rmrlek7x.cloudfront.net', timeout=6)
        connection.return_value.close.assert_called_once()

    @patch('wiki_api.pdfs.HTTPSConnection')
    def test_reject_redirects_non_pdf_oversize_and_timeouts(self, connection):
        self.assertRaises(ApiError, pdfs._download, 'https://example.org/paper.pdf')
        connection.assert_not_called()
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 302
        with self.assertRaisesRegex(ApiError, '302'):
            pdfs._download(URL)
        response.status = 200
        response.length = pdfs.MAX_BYTES + 1
        with self.assertRaisesRegex(ApiError, 'limit'):
            pdfs._download(URL)
        response.read.assert_not_called()
        response.length = None
        response.read.side_effect = [b'%PDF-1', b'extra']
        with patch.object(pdfs, 'MAX_BYTES', 8), self.assertRaisesRegex(ApiError, 'limit'):
            pdfs._download(URL)
        response.read.side_effect = [b'not a PDF', b'']
        with self.assertRaisesRegex(ApiError, 'complete PDF'):
            pdfs._download(URL)
        response.read.side_effect = TimeoutError()
        with self.assertRaisesRegex(ApiError, 'downloaded'):
            pdfs._download(URL)

    def test_unreadable_inputs_and_bounded_process(self):
        with self.assertRaisesRegex(ApiError, 'OCR'):
            pdfs._extract(example_pdf(''))
        with self.assertRaisesRegex(ApiError, 'password'):
            pdfs._extract(example_pdf('Private', password='test'))
        with self.assertRaisesRegex(ApiError, 'extract'):
            pdfs._extract(b'%PDF-1.4\ninvalid file')
        with patch.object(subprocess, 'run', side_effect=subprocess.TimeoutExpired('reader', 16)):
            with self.assertRaisesRegex(ApiError, 'resource limits'):
                pdfs._extract(b'%PDF-')

    def test_pagination_preserves_every_character_and_bounds_mcp_json(self):
        pages = ['Introduction', '研究 \U0001f4c4 "\\' * 6000, 'x' * 120000, 'Conclusions']
        rebuilt = [''] * len(pages)
        page, offset = 1, 0
        for calls in range(1, 31):
            result = pdfs._chunk(pages, page, offset)
            with patch.object(pdfs, 'read_pdf', return_value=result):
                rpc = mcp.call_tool({'name': 'read_pdf', 'arguments': {'id': 'one', 'pdf_id': 'test'}})
            self.assertLess(len(JsonResponse(rpc).content), 150000)
            for row in result['pages']:
                rebuilt[row['page'] - 1] += row['text']
            if 'next_page' not in result:
                break
            page, offset = result['next_page'], result['next_offset']
        self.assertEqual(rebuilt, pages)
        self.assertLess(calls, 12)
