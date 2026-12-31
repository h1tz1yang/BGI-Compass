"""Golden module vectors independently decoded with OpenCV QRCodeDetector."""
import base64
import hashlib
import re
import unittest
from xml.etree import ElementTree

from src import qr_svg


class Encoding(unittest.TestCase):
    def test_svg_round_trip(self):
        url = 'https://user.mihoyo.com/login-platform/mobile.html?expire=1891555708&tk=example#/login/qr'
        for length, size, digest in (
            (152, 49, '26dc4820190c9e0efbf298045fa04ffc83ca8c75567ff00fb899baeb3f7e0e65'),
            (153, 57, 'c4d3632bc1906477ded4cbe2004fa64a3daf2715e841718194ac28f0a3ba680c'),
            (213, 57, '9cfb0f33bb154725f8a9abac47db88880b0b01d4b9b44011eceaa93c542a7f22'),
            (214, 65, 'f5ad188a0a9c0b3fe2686a12e2dd46dd30179911ecad83d04fb5544e6e79744e'),
            (287, 65, 'bb5c6cb66d586dfba121ead76475338b156415e7d9a0a97192a467d18da88d82'),
        ):
            with self.subTest(length=length):
                prefix, image = qr_svg.data_uri(url.ljust(length,'Q')).split(',',1)
                self.assertEqual(prefix, 'data:image/svg+xml;base64')
                svg = ElementTree.fromstring(base64.b64decode(image,validate=True))
                self.assertEqual(svg.attrib['viewBox'], f'0 0 {size+8} {size+8}')
                self.assertEqual(svg[0].attrib['fill'], 'white')
                modules = [[0]*size for _ in range(size)]
                for x,y,n,m in re.findall(r'M(\d+) (\d+)h(\d+)v1h-(\d+)z',svg[1].attrib['d']):
                    self.assertEqual(n,m)
                    x,y,n = int(x)-4,int(y)-4,int(n)
                    self.assertTrue(0 <= x < x+n <= size and 0 <= y < size)
                    modules[y][x:x+n] = [1]*n
                self.assertEqual(hashlib.sha256(bytes(sum(modules,[]))).hexdigest(),digest)
        with self.assertRaises(ValueError):
            qr_svg.data_uri('x'*288)
