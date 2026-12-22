"""Gateway 视图：只用内存合成样本，不连接编辑器。"""
from base64 import b64decode, b64encode
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from unittest import TestCase, skipUnless
from unittest.mock import patch

from reda.integrations import gateway_view as view


class ViewContract(TestCase):
    def test_arguments_are_not_send_permissions(self):
        self.assertEqual(view.CONFIRM_VIEW_ACTIONS, {'screenshot', 'preview3d', 'render'})
        self.assertEqual(view.view_args('screenshot'), {'action': 'take_screenshot'})
        self.assertEqual(view.view_args('preview3d'), {'action': 'take_screenshot_3d'})
        self.assertEqual(view.view_args('render'), {'action': 'render_page', 'format': 'png'})
        view.view_args('render')['path'] = 'ignored'
        self.assertNotIn('path', view.view_args('render'))
        for action in ('zoom_to_all', 'zoom_to_region', 'zoom_to_selected', 'render_page', [], None):
            with self.subTest(action=action), self.assertRaises(ValueError):
                view.view_args(action)


def inline(action='screenshot', fmt='PNG', size=(8, 4)):
    from PIL import Image, PngImagePlugin
    image = Image.new('RGB', size, 'black')
    image.putpixel((size[0] // 2, size[1] // 2), (0, 255, 0))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text('Description', 'omit-marker', zip=True)
    stream = BytesIO()
    image.save(stream, fmt, pnginfo=metadata, icc_profile=b'omit-marker')
    raw = stream.getvalue()
    preview = {'screenshot': '2d', 'preview3d': '3d', 'render': 'render'}[action]
    return dict(view.view_args(action), ok=True, warnings=['omit-marker'], saved=False,
                fileName='omit-marker.png', browser=True, mime='image/' + fmt.lower(),
                bytes=len(raw), base64=b64encode(raw).decode('ascii'), tabId='omit-marker',
                previewType=preview, note='omit-marker')


@skipUnless(find_spec('PIL'), '需要 Pillow')
class LocalImages(TestCase):
    def rejected(self, data, region=None, action='screenshot'):
        result = view.image_result(action, data, region)
        self.assertFalse(result['complete'])
        self.assertTrue(result['issues'])
        self.assertEqual((result['items'], result['summary'], result['image']), ([], {}, ''))
        self.assertNotIn('omit-marker', str(result))

    def test_inline_only_reencoded_without_metadata(self):
        from PIL import Image
        for action, fmt in [('screenshot', 'PNG'), ('preview3d', 'JPEG'), ('render', 'PNG')]:
            data = inline(action, fmt)
            if action == 'render':
                data.update(page='omit-marker', schematicName='omit-marker', region={'minX': -10})
            else:
                data.update(previewTabId='omit-marker')
            before = deepcopy(data)
            with self.subTest(action=action), patch('builtins.open', side_effect=AssertionError) as opened:
                result = view.image_result(action, data)
                opened.assert_not_called()
                self.assertEqual(before, data)
                self.assertTrue(result['complete'], result['issues'])
                self.assertFalse(result['summary']['verified'])
                self.assertEqual(result['items'], [])
                self.assertNotIn('omit-marker', str(result))
                prefix, body = result['image'].split(',', 1)
                self.assertEqual(prefix, 'data:image/png;base64')
                raw = b64decode(body, validate=True)
                self.assertNotIn(b'omit-marker', raw)
                with Image.open(BytesIO(raw)) as image:
                    self.assertEqual((image.format, image.size, image.info), ('PNG', (8, 4), {}))

    def test_local_percent_crop(self):
        from PIL import Image
        data = inline('render')
        data.update(mime='application/octet-stream', region={'minX': 2700, 'minY': -400})
        result = view.image_result('render', data, [50, 50, 25, 50])
        self.assertTrue(result['summary']['cropped'])
        raw = b64decode(result['image'].split(',')[1])
        with Image.open(BytesIO(raw)) as image:
            self.assertEqual(image.size, (2, 2))
            self.assertEqual(image.getpixel((0, 0)), (0, 255, 0))
        for region in ([99.9, 99.9, 0.1, 0.1], [0, 0, 0.01, 0.01]):
            summary = view.image_result('render', data, region)['summary']
            self.assertEqual((summary['width'], summary['height']), (1, 1))

    def test_reject_bad_percentages(self):
        data = inline()
        for region in ([], [0, 0, 1], [False, 0, 1, 1], ['0', 0, 1, 1], [-1, 0, 1, 1],
                       [50, 50, 51, 50], [0, 90, 1, 11], [0, 0, 0, 1], [0, 0, 1, -1],
                       [0, float('nan'), 1, 1], [0, 0, float('inf'), 1]):
            with self.subTest(region=region):
                self.rejected(data, region)

    def test_reject_file_blob_and_dialog_even_alongside_pixels(self):
        data = inline()
        with patch('builtins.open', side_effect=AssertionError) as opened:
            for field in ('path', 'blob', 'blobPath', 'url', 'dialog', 'truncated', 'fileName'):
                self.rejected(dict(data, **{field: 'folder/omit-marker'}))
            self.rejected(dict(data, saved=True))
            self.rejected({'blobPath': 'omit-marker', 'truncated': True})
            opened.assert_not_called()

    def test_reject_mismatches_and_malformed_payloads(self):
        data = inline()
        for changes in (dict(ok=False), dict(action='render_page'), dict(previewType='3d'),
                        dict(mime='image/jpeg'), dict(mime='image/svg+xml'), dict(bytes=True),
                        dict(bytes=0), dict(base64=''), dict(base64='omit-marker!')):
            self.rejected(dict(data, **changes))
        raw = b64decode(data['base64'])
        for broken in (raw[:-1], raw + b'extra', raw[:30] + b'bad' + raw[33:], b'<svg/>'):
            self.rejected(dict(data, bytes=len(broken), base64=b64encode(broken).decode()))
        self.rejected(inline('render', 'JPEG'), action='render')
        self.rejected(dict(inline('render'), format='svg'), action='render')
        self.rejected(data, action='zoom_to_all')
        self.rejected(None)

    def test_limits_apply_before_crop_and_during_encoding(self):
        data = inline()
        with patch.object(view, 'b64decode') as decode:
            self.rejected(dict(data, base64='A' * (view._MAX_INLINE + 1)))
            decode.assert_not_called()
        for limit in ('MAX_SIDE', 'MAX_PIXELS', '_MAX_PNG'):
            with self.subTest(limit=limit), patch.object(view, limit, 7):
                self.rejected(data, [0, 0, 1, 1])
