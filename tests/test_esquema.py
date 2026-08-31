"""Validador de schema: tipos, caminhos e as armadilhas de tipagem do Python."""
import unittest

import apoio  # noqa: F401  (ajusta o sys.path)
from api_mock_contrato.esquema import converter_texto, tipo_de, validar

COMPONENTES = {
    "Item": {
        "tipo": "objeto",
        "obrigatorios": ["sku", "quantidade"],
        "adicionais": False,
        "propriedades": {
            "sku": {"tipo": "texto", "padrao": "^SKU-[0-9]{5}$", "exemplo": "SKU-10001"},
            "quantidade": {"tipo": "inteiro", "minimo": 1, "maximo": 10},
        },
    },
    "Caixa": {
        "tipo": "objeto",
        "obrigatorios": ["itens"],
        "adicionais": False,
        "propriedades": {
            "itens": {"tipo": "lista", "min_itens": 1, "itens": {"$ref": "Item"}},
            "nota": {"tipo": "texto", "max_tam": 5, "nulo_permitido": True},
        },
    },
}


class TestTipos(unittest.TestCase):
    def test_booleano_nao_e_inteiro(self):
        """True é int em Python; no contrato não é. Essa confusão passa despercebida."""
        self.assertEqual(tipo_de(True), "booleano")
        div = validar(True, {"tipo": "inteiro"}, {})
        self.assertEqual(div[0].codigo, "tipo")

    def test_inteiro_serve_de_decimal(self):
        self.assertEqual(validar(7, {"tipo": "decimal"}, {}), [])

    def test_decimal_nao_serve_de_inteiro(self):
        div = validar(7.5, {"tipo": "inteiro"}, {})
        self.assertEqual(div[0].detalhe, "esperado inteiro, veio decimal")

    def test_nulo_so_quando_permitido(self):
        self.assertEqual(validar(None, {"tipo": "texto", "nulo_permitido": True}, {}), [])
        self.assertEqual(validar(None, {"tipo": "texto"}, {})[0].codigo, "nulo")


class TestCaminhos(unittest.TestCase):
    def test_caminho_dentro_de_lista_de_objetos(self):
        caixa = {"itens": [{"sku": "SKU-10001", "quantidade": 1},
                           {"sku": "10477", "quantidade": 1}]}
        div = validar(caixa, {"$ref": "Caixa"}, COMPONENTES)
        self.assertEqual([d.caminho for d in div], ["corpo.itens[1].sku"])

    def test_campo_obrigatorio_ausente_aponta_o_campo(self):
        div = validar({"itens": [{"sku": "SKU-10001"}]}, {"$ref": "Caixa"}, COMPONENTES)
        self.assertEqual(div[0].caminho, "corpo.itens[0].quantidade")
        self.assertEqual(div[0].codigo, "obrigatorio")

    def test_campo_nao_declarado_e_recusado(self):
        caixa = {"itens": [{"sku": "SKU-10001", "quantidade": 1}], "urgente": True}
        div = validar(caixa, {"$ref": "Caixa"}, COMPONENTES)
        self.assertEqual(div[0].codigo, "nao_declarado")
        self.assertEqual(div[0].caminho, "corpo.urgente")

    def test_faixa_tamanho_e_enum(self):
        div = validar({"itens": [{"sku": "SKU-10001", "quantidade": 99}],
                       "nota": "texto longo demais"},
                      {"$ref": "Caixa"}, COMPONENTES)
        codigos = sorted(d.codigo for d in div)
        self.assertEqual(codigos, ["faixa", "tamanho"])

    def test_enum_fora_da_lista(self):
        div = validar("pago", {"tipo": "texto", "enum": ["aberto", "fechado"]}, {})
        self.assertEqual(div[0].codigo, "enum")

    def test_lista_abaixo_do_minimo(self):
        div = validar({"itens": []}, {"$ref": "Caixa"}, COMPONENTES)
        self.assertEqual(div[0].codigo, "tamanho")

    def test_formato_data_hora(self):
        schema = {"tipo": "texto", "formato": "data-hora"}
        self.assertEqual(validar("2026-12-22T09:30:00Z", schema, {}), [])
        self.assertEqual(validar("22/12/2026", schema, {})[0].codigo, "formato")


class TestConversaoDeParametro(unittest.TestCase):
    def test_texto_vira_inteiro(self):
        self.assertEqual(converter_texto("42", {"tipo": "inteiro"}), (42, None))

    def test_inteiro_invalido_devolve_erro(self):
        valor, erro = converter_texto("abc", {"tipo": "inteiro"})
        self.assertIn("não é inteiro", erro)

    def test_booleano_da_query(self):
        self.assertEqual(converter_texto("true", {"tipo": "booleano"}), (True, None))


if __name__ == "__main__":
    unittest.main()
