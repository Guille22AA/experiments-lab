"""Los textos del bot en español y en inglés."""
import unittest
from string import Formatter

from textos import TEXTOS


def huecos(plantilla):
    """Los {campos} que hay que rellenar en un texto."""
    return {campo for _, campo, _, _ in Formatter().parse(plantilla) if campo}


class Idiomas(unittest.TestCase):
    def test_mismas_claves_y_mismos_huecos(self):
        self.assertEqual(set(TEXTOS["es"]), set(TEXTOS["en"]))
        for clave, texto in TEXTOS["es"].items():
            if isinstance(texto, str):
                with self.subTest(clave=clave):
                    self.assertEqual(huecos(texto), huecos(TEXTOS["en"][clave]))
