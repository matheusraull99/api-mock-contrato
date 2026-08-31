"""O mock gerado do contrato: recusa o que não obedece e não devolve o que não pode."""
import unittest

import apoio
from api_mock_contrato import servidor as mod_servidor
from api_mock_contrato.cliente import RoboPedidos, pedido_exemplo
from api_mock_contrato.gravacao import TransporteHttp
from api_mock_contrato.servidor import MockDoContrato


class BaseMock(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()
        self.mock = MockDoContrato(self.ct).__enter__()
        self.transporte = TransporteHttp(self.mock.base)
        self.relogio = apoio.RelogioFalso()
        self.robo = RoboPedidos(self.transporte, self.ct, dormir=self.relogio)

    def tearDown(self):
        self.mock.__exit__(None, None, None)


class TestCaminhoFeliz(BaseMock):
    def test_cria_pedido_e_resposta_obedece_ao_schema(self):
        ch = self.robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.status, 201)
        self.assertEqual(ch.div_volta, [])
        self.assertEqual(ch.corpo["status"], "recebido")
        self.assertAlmostEqual(ch.corpo["valor_total"], 435.20, places=2)

    def test_consulta_devolve_o_mesmo_pedido(self):
        pid = self.robo.criar_pedido(pedido_exemplo()).corpo["id"]
        ch = self.robo.consultar(pid)
        self.assertEqual(ch.status, 200)
        self.assertTrue(ch.ok)

    def test_relogio_do_mock_e_deterministico(self):
        ch = self.robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.corpo["criado_em"], "2026-12-22T09:30:01Z")

    def test_listagem_pagina(self):
        for i in range(3):
            self.robo.criar_pedido(pedido_exemplo(referencia=f"PED-000{i}"))
        ch = self.robo.listar(pagina=2)
        self.assertEqual(ch.corpo["pagina"], 2)
        self.assertEqual(ch.corpo["total"], 3)
        self.assertEqual(len(ch.corpo["itens"]), 1)

    def test_cancelar_muda_o_status(self):
        pid = self.robo.criar_pedido(pedido_exemplo()).corpo["id"]
        self.assertEqual(self.robo.cancelar(pid).corpo["status"], "cancelado")


class TestRecusa(BaseMock):
    def _enviar_cru(self, corpo, caminho="/v1/pedidos", metodo="POST", cabecalhos=None):
        cab = {"X-Api-Key": "chave-a1b2c3d4"}
        cab.update(cabecalhos or {})
        return self.transporte.enviar(metodo, caminho, cab, corpo)

    def test_requisicao_invalida_e_recusada_com_caminho_do_campo(self):
        torto = {
            "cnpj_cliente": "12.345.678/0001-99",
            "itens": [{"sku": "10477", "quantidade": 0, "preco_unitario": "45.50"}],
            "entrega": {"cep": "01310100"},
            "urgente": True,
        }
        resp = self._enviar_cru(torto)
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 400)
        self.assertEqual(corpo["erro"], "requisicao_invalida")
        campos = {d["campo"] for d in corpo["detalhes"]}
        self.assertIn("corpo.itens[0].quantidade", campos)
        self.assertIn("corpo.itens[0].sku", campos)
        self.assertIn("corpo.itens[0].preco_unitario", campos)
        self.assertIn("corpo.entrega.prazo_maximo_dias", campos)
        self.assertIn("corpo.urgente", campos)
        self.assertIn("corpo.cnpj_cliente", campos)

    def test_corpo_ausente_e_recusado(self):
        resp = self._enviar_cru(None)
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 400)
        self.assertEqual(corpo["detalhes"][0]["campo"], "corpo")

    def test_chave_de_api_fora_do_padrao(self):
        resp = self._enviar_cru(pedido_exemplo(), cabecalhos={"X-Api-Key": "123"})
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 400)
        self.assertEqual(corpo["detalhes"][0]["campo"], "cabecalho.X-Api-Key")

    def test_parametro_de_consulta_com_tipo_errado(self):
        resp = self._enviar_cru(None, caminho="/v1/pedidos?pagina=abc", metodo="GET")
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 400)
        self.assertEqual(corpo["detalhes"][0]["campo"], "consulta.pagina")

    def test_parametro_de_caminho_fora_do_padrao(self):
        resp = self._enviar_cru(None, caminho="/v1/pedidos/42", metodo="GET")
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 400)
        self.assertEqual(corpo["detalhes"][0]["campo"], "caminho.pedido_id")

    def test_rota_desconhecida_e_metodo_errado(self):
        self.assertEqual(self._enviar_cru(None, "/v1/notas", "GET").status, 404)
        self.assertEqual(self._enviar_cru(None, "/v1/pedidos", "DELETE").status, 405)

    def test_json_quebrado_nao_derruba_o_mock(self):
        import http.client
        conexao = http.client.HTTPConnection(self.mock.base.split("//")[1], timeout=5)
        conexao.request("POST", "/v1/pedidos", body=b"{isso nao e json",
                        headers={"X-Api-Key": "chave-a1b2c3d4", "Content-Length": "16"})
        resp = conexao.getresponse()
        self.assertEqual(resp.status, 400)
        conexao.close()

    def test_erro_404_tambem_obedece_ao_contrato(self):
        ch = self.robo.consultar("PD-999999")
        self.assertEqual(ch.status, 404)
        self.assertEqual(ch.div_volta, [])


class TestMockNaoMente(unittest.TestCase):
    def test_resposta_incoerente_vira_500_em_vez_de_mentira(self):
        """Se o manipulador montar algo fora do contrato, o mock se acusa."""
        ct = apoio.contrato()
        original = mod_servidor.MANIPULADORES["POST /v1/pedidos"]
        mod_servidor.MANIPULADORES["POST /v1/pedidos"] = \
            lambda estado, ctx: (201, {"id": "PD-000001", "status": "voando"})
        try:
            with MockDoContrato(ct) as mock:
                transporte = TransporteHttp(mock.base)
                resp = transporte.enviar("POST", "/v1/pedidos",
                                         {"X-Api-Key": "chave-a1b2c3d4"},
                                         pedido_exemplo())
        finally:
            mod_servidor.MANIPULADORES["POST /v1/pedidos"] = original
        corpo, _ = resp.json()
        self.assertEqual(resp.status, 500)
        self.assertEqual(corpo["erro"], "mock_incoerente")
        campos = {d["campo"] for d in corpo["detalhes"]}
        self.assertIn("resposta.status", campos)
        self.assertIn("resposta.valor_total", campos)


if __name__ == "__main__":
    unittest.main()
