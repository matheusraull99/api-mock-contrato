"""Contrato: leitura, checagem de sanidade e casamento de rota. E o gerador de exemplos."""
import copy
import json
import unittest

import apoio
from api_mock_contrato import contrato as mod_contrato
from api_mock_contrato import exemplos
from api_mock_contrato.esquema import validar


def bruto():
    with open(apoio.CONTRATO, encoding="utf-8") as f:
        return json.load(f)


class TestContrato(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()

    def test_contrato_do_repo_nao_tem_problema(self):
        self.assertEqual(mod_contrato.checar(self.ct), [])
        self.assertEqual(len(self.ct.rotas), 4)

    def test_ref_inexistente_derruba_a_carga(self):
        b = bruto()
        b["rotas"][0]["requisicao"]["schema"] = {"$ref": "NaoExiste"}
        with self.assertRaises(mod_contrato.ContratoInvalido):
            mod_contrato.de_dict(b)

    def test_texto_com_padrao_sem_exemplo_e_recusado(self):
        """Sem exemplo o gerador não produz valor que case com a regex."""
        b = bruto()
        del b["componentes"]["Item"]["propriedades"]["sku"]["exemplo"]
        with self.assertRaises(mod_contrato.ContratoInvalido) as ctx:
            mod_contrato.de_dict(b)
        self.assertIn("precisa de 'exemplo'", str(ctx.exception))

    def test_exemplo_que_nao_casa_com_o_proprio_padrao(self):
        b = bruto()
        b["componentes"]["Item"]["propriedades"]["sku"]["exemplo"] = "10001"
        with self.assertRaises(mod_contrato.ContratoInvalido):
            mod_contrato.de_dict(b)

    def test_rota_sem_resposta_2xx(self):
        b = bruto()
        b["rotas"][0]["respostas"].pop("201")
        with self.assertRaises(mod_contrato.ContratoInvalido):
            mod_contrato.de_dict(b)

    def test_parametro_de_caminho_nao_declarado(self):
        b = bruto()
        b["rotas"][1]["parametros"] = [p for p in b["rotas"][1]["parametros"]
                                       if p["nome"] != "pedido_id"]
        with self.assertRaises(mod_contrato.ContratoInvalido) as ctx:
            mod_contrato.de_dict(b)
        self.assertIn("pedido_id", str(ctx.exception))

    def test_casamento_de_rota_com_parametro(self):
        rota, params = self.ct.rota("GET", "/v1/pedidos/PD-000009")
        self.assertEqual(rota.chave, "GET /v1/pedidos/{pedido_id}")
        self.assertEqual(params, {"pedido_id": "PD-000009"})

    def test_metodo_errado_da_405_e_rota_desconhecida_da_404(self):
        self.assertEqual(self.ct.rota("DELETE", "/v1/pedidos")[1], 405)
        self.assertEqual(self.ct.rota("GET", "/v1/notas")[1], 404)

    def test_rota_com_sufixo_nao_engole_o_parametro(self):
        rota, _ = self.ct.rota("POST", "/v1/pedidos/PD-000009/cancelar")
        self.assertEqual(rota.chave, "POST /v1/pedidos/{pedido_id}/cancelar")


class TestExemplos(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()

    def test_todo_exemplo_gerado_obedece_ao_schema_que_o_gerou(self):
        """Gerador x validador cruzados: 15 combinações rota/status."""
        gerados = 0
        for rota in self.ct.rotas:
            for status in rota.respostas:
                schema = rota.schema_resposta(status)
                amostra = exemplos.gerar(schema, self.ct.componentes, 7,
                                         f"{rota.chave}:{status}")
                self.assertEqual(
                    validar(amostra, schema, self.ct.componentes), [],
                    f"{rota.chave} {status}")
                gerados += 1
        self.assertEqual(gerados, 15)

    def test_geracao_e_deterministica(self):
        a = exemplos.gerar({"$ref": "Pedido"}, self.ct.componentes, 99)
        b = exemplos.gerar({"$ref": "Pedido"}, self.ct.componentes, 99)
        self.assertEqual(a, b)

    def test_semente_diferente_muda_o_exemplo(self):
        a = exemplos.gerar({"$ref": "Item"}, self.ct.componentes, 1)
        b = exemplos.gerar({"$ref": "Item"}, self.ct.componentes, 2)
        self.assertNotEqual(a["quantidade"], b["quantidade"])

    def test_valor_depende_do_caminho_e_nao_da_ordem(self):
        """Acrescentar campo no meio do schema não pode mexer nos valores vizinhos."""
        comp = copy.deepcopy(self.ct.componentes)
        antes = exemplos.gerar({"$ref": "Item"}, comp, 5)
        comp["Item"]["propriedades"] = {
            "sku": comp["Item"]["propriedades"]["sku"],
            "lote": {"tipo": "inteiro", "minimo": 1, "maximo": 9},
            "quantidade": comp["Item"]["propriedades"]["quantidade"],
            "preco_unitario": comp["Item"]["propriedades"]["preco_unitario"],
        }
        comp["Item"]["obrigatorios"] = ["sku", "lote", "quantidade", "preco_unitario"]
        depois = exemplos.gerar({"$ref": "Item"}, comp, 5)
        self.assertEqual(antes["quantidade"], depois["quantidade"])
        self.assertEqual(antes["preco_unitario"], depois["preco_unitario"])

    def test_enum_gera_o_primeiro_valor_declarado(self):
        schema = {"tipo": "texto", "enum": ["recebido", "faturado"]}
        self.assertEqual(exemplos.gerar(schema, {}), "recebido")


if __name__ == "__main__":
    unittest.main()
