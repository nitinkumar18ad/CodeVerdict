import unittest

from codeverdict import source_language


class EngineTest(unittest.TestCase):
    def test_languages(self):
        for path, language in [
            ("src/main.py", "python"),
            ("file.JS", "javascript"),
            ("component.jsx", "javascript"),
            ("types.d.ts", "typescript"),
            ("index.tsx", "typescript"),
            ("file.py.txt", None),
            ("Makefile", None),
        ]:
            with self.subTest(path=path):
                self.assertEqual(source_language(path), language)
