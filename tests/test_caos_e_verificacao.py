"""Modo caos declarado e verificação de contrato nos dois sentidos."""
import unittest

import apoio
from api_mock_contrato import caos as mod_caos
from api_mock_contrato.cliente import RoboPedidos, pedido_exemplo
from api_mock_contrato.gravacao import TransporteHttp
from api_mock_contrato.servidor import MockDoContrato
from api_mock_contrato.verificacao import (Relatorio, verificar_requisicao,
                                           verificar_resposta)


class TestMotorDeCaos(unittest.TestCase):
    def test_roteiro_sai_na_ordem_declarada(self):
        caos = mod_caos.carregar(apoio.CAOS_RUIM)
        tipos = [caos.proximo()["tipo"] for _ in range(4)]
        self.assertEqual(tipos, ["ok", "latencia", "limite_429", "ok"])

    def test_roteiro_da_a_volta(self):
        caos = mod_caos.Caos({"modo": "roteiro", "roteiro": [{"tipo": "ok"},
                                                            {"tipo": "erro_500"}]})
        self.assertEqual([caos.proximo()["tipo"] for _ in range(3)],
                         ["ok", "erro_500", "ok"])

    def test_probabilidade_com_mesma_semente_da_mesma_sequencia(self):
        a = mod_caos.carregar(apoio.CAOS_INSTAVEL)
        b = mod_caos.carregar(apoio.CAOS_INSTAVEL)
        self.assertEqual([a.proximo()["tipo"] for _ in range(30)],
                         [b.proximo()["tipo"] for _ in range(30)])

    def test_reiniciar_volta_ao_comeco(self):
        caos = mod_caos.carregar(apoio.CAOS_INSTAVEL)
        primeiro = [caos.proximo()["tipo"] for _ in range(10)]
        caos.reiniciar()
        self.assertEqual([caos.proximo()["tipo"] for _ in range(10)], primeiro)

    def test_evento_desconhecido_e_recusado(self):
        with self.assertRaises(mod_caos.CaosInvalido):
            mod_caos.Caos({"modo": "roteiro", "roteiro": [{"tipo": "explodir"}]})

    def test_probabilidade_fora_da_faixa_e_recusada(self):
        with self.assertRaises(mod_caos.CaosInvalido):
            mod_caos.Caos({"modo": "probabilidade",
                           "eventos": [{"tipo": "erro_500", "probabilidade": 3}]})


class TestCaosContraORobo(unittest.TestCase):
    def _robo(self, roteiro):
        self.ct = apoio.contrato()
        caos = mod_caos.Caos({"modo": "roteiro", "roteiro": roteiro})
        self.mock = MockDoContrato(self.ct, caos=caos).__enter__()
        self.relogio = apoio.RelogioFalso()
        return RoboPedidos(TransporteHttp(self.mock.base), self.ct,
                           dormir=self.relogio)

    def tearDown(self):
        if getattr(self, "mock", None):
            self.mock.__exit__(None, None, None)

    def test_429_traz_retry_after_e_o_robo_reenvia(self):
        robo = self._robo([{"tipo": "limite_429", "retry_after": 2}, {"tipo": "ok"}])
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.status, 201)
        self.assertEqual(ch.tentativas, 2)
        self.assertEqual(robo.esperou, 2.0)

    def test_500_intermitente_e_absorvido(self):
        robo = self._robo([{"tipo": "erro_500"}, {"tipo": "ok"}])
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual((ch.status, ch.tentativas), (201, 2))

    def test_resposta_truncada_nao_estoura_o_robo(self):
        robo = self._robo([{"tipo": "truncada"}, {"tipo": "ok"}])
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.status, 201)
        self.assertIn("truncada", ch.eventos)

    def test_truncada_sempre_esgota_tentativas_e_falha_alto(self):
        robo = self._robo([{"tipo": "truncada"}])
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.tentativas, 3)
        self.assertIn("não é JSON válido", ch.erro)

    def test_campo_faltando_e_apontado_com_o_caminho(self):
        robo = self._robo([{"tipo": "ok"},
                           {"tipo": "campo_faltando", "campo": "prazo_entrega"}])
        pid = robo.criar_pedido(pedido_exemplo()).corpo["id"]
        ch = robo.consultar(pid)
        self.assertEqual(ch.status, 200)
        self.assertEqual([d.caminho for d in ch.div_volta], ["resposta.prazo_entrega"])
        self.assertFalse(ch.ok)

    def test_latencia_e_aplicada_no_servidor(self):
        robo = self._robo([{"tipo": "latencia", "ms": 120}])
        import time
        inicio = time.monotonic()
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.status, 201)
        self.assertGreaterEqual(time.monotonic() - inicio, 0.10)


class TestDoisSentidos(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()

    def test_ida_barra_o_robo_antes_de_gastar_rede(self):
        with MockDoContrato(self.ct) as mock:
            transporte = TransporteHttp(mock.base)
            robo = RoboPedidos(transporte, self.ct, dormir=apoio.RelogioFalso())
            ch = robo.criar_pedido({"cnpj_cliente": "123", "itens": [],
                                    "entrega": {"cep": "01310100",
                                                "prazo_maximo_dias": 7}})
        self.assertEqual(transporte.chamadas, 0)
        self.assertIn("barrado pelo próprio robô", ch.erro)
        self.assertEqual({d.caminho for d in ch.div_ida},
                         {"corpo.cnpj_cliente", "corpo.itens"})

    def test_ida_aponta_rota_fora_do_contrato(self):
        rota, div = verificar_requisicao(self.ct, "GET", "/v1/notas")
        self.assertIsNone(rota)
        self.assertEqual(div[0].codigo, "rota")

    def test_ida_aponta_metodo_nao_permitido(self):
        _, div = verificar_requisicao(self.ct, "DELETE", "/v1/pedidos")
        self.assertIn("método não permitido", div[0].detalhe)

    def test_ida_aponta_cabecalho_ausente(self):
        _, div = verificar_requisicao(self.ct, "POST", "/v1/pedidos", {},
                                      pedido_exemplo())
        self.assertEqual(div[0].caminho, "cabecalho.X-Api-Key")

    def test_volta_aponta_status_nao_declarado(self):
        rota = self.ct.por_chave("POST /v1/pedidos")
        div = verificar_resposta(self.ct, rota, 418, {"erro": "a", "mensagem": "b"})
        self.assertEqual(div[0].codigo, "status_nao_declarado")

    def test_relatorio_conta_os_dois_sentidos(self):
        rel = Relatorio()
        rel.registrar("ida", "POST /v1/pedidos", [])
        _, div = verificar_requisicao(self.ct, "GET", "/v1/notas")
        rel.registrar("ida", "GET /v1/notas", div)
        self.assertEqual((rel.ida_ok, rel.ida_falha), (1, 1))
        self.assertFalse(rel.conforme)
        self.assertEqual(len(rel.linhas()), 1)


if __name__ == "__main__":
    unittest.main()
