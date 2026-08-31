"""Detector de deriva e o par gravar/reproduzir (que roda sem rede)."""
import copy
import json
import os
import socket
import tempfile
import unittest

import apoio
from api_mock_contrato import deriva as mod_deriva
from api_mock_contrato import exemplos
from api_mock_contrato.cliente import RoboPedidos, pedido_exemplo
from api_mock_contrato.gravacao import (InteracaoNaoGravada, TransporteGravacao,
                                        TransporteHttp, TransporteReproducao)
from api_mock_contrato.servidor import MockDoContrato


class TestDeriva(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()
        with open(apoio.FIXTURE, encoding="utf-8") as f:
            self.real = json.load(f)

    def test_fixture_real_acusa_cinco_derivas(self):
        derivas = mod_deriva.detectar(self.ct, "Pedido", self.real)
        res = mod_deriva.resumo(derivas)
        self.assertEqual(res["total"], 5)
        self.assertEqual(res["quebram"], 3)

    def test_campo_renomeado_e_apontado_com_caminho(self):
        derivas = mod_deriva.detectar(self.ct, "Pedido", self.real)
        renomeado = [d for d in derivas if d.tipo == "renomeado"]
        self.assertEqual(len(renomeado), 1)
        self.assertEqual(renomeado[0].caminho, "resposta.prazo_entrega")
        self.assertIn("prazoEntrega", renomeado[0].detalhe)
        self.assertTrue(renomeado[0].quebra)

    def test_tipo_mudou_e_enum_novo(self):
        tipos = {d.caminho: d.tipo for d in mod_deriva.detectar(self.ct, "Pedido",
                                                               self.real)}
        self.assertEqual(tipos["resposta.valor_total"], "tipo_mudou")
        self.assertEqual(tipos["resposta.status"], "enum_novo")

    def test_campo_novo_dentro_de_lista_leva_indice(self):
        caminhos = [d.caminho for d in mod_deriva.detectar(self.ct, "Pedido", self.real)]
        self.assertIn("resposta.itens[0].desconto", caminhos)

    def test_campo_novo_e_aviso_e_nao_quebra(self):
        novos = [d for d in mod_deriva.detectar(self.ct, "Pedido", self.real)
                 if d.tipo == "campo_novo"]
        self.assertEqual(len(novos), 2)
        self.assertFalse(any(d.quebra for d in novos))

    def test_resposta_igual_ao_contrato_nao_tem_deriva(self):
        limpa = exemplos.gerar({"$ref": "Pedido"}, self.ct.componentes, 3)
        self.assertEqual(mod_deriva.detectar(self.ct, "Pedido", limpa), [])

    def test_campo_obrigatorio_sumido_quebra(self):
        real = copy.deepcopy(self.real)
        del real["criado_em"]
        ausentes = [d for d in mod_deriva.detectar(self.ct, "Pedido", real)
                    if d.tipo == "campo_ausente"]
        self.assertEqual(ausentes[0].caminho, "resposta.criado_em")
        self.assertTrue(ausentes[0].quebra)

    def test_formato_mudou_no_id(self):
        real = copy.deepcopy(self.real)
        real["id"] = "42"
        tipos = [d.tipo for d in mod_deriva.detectar(self.ct, "Pedido", real)]
        self.assertIn("formato_mudou", tipos)

    def test_deteccao_a_partir_do_arquivo(self):
        derivas = mod_deriva.detectar_em_arquivo(self.ct, "Pedido", apoio.FIXTURE)
        self.assertEqual(len(derivas), 5)
        self.assertIn("QUEBRA", str(derivas[0]))


class TestGravarEReproduzir(unittest.TestCase):
    def setUp(self):
        self.ct = apoio.contrato()
        self.tmp = tempfile.mkdtemp()
        self.cassete = os.path.join(self.tmp, "cassete.json")
        with MockDoContrato(self.ct) as mock:
            gravador = TransporteGravacao(TransporteHttp(mock.base), self.cassete)
            robo = RoboPedidos(gravador, self.ct, dormir=apoio.RelogioFalso())
            self.pid = robo.criar_pedido(pedido_exemplo()).corpo["id"]
            robo.consultar(self.pid)
            robo.consultar(self.pid)
            gravador.salvar()
        self.gravadas = len(gravador.interacoes)

    def test_gravou_as_tres_interacoes(self):
        self.assertEqual(self.gravadas, 3)
        self.assertTrue(os.path.getsize(self.cassete) > 0)

    def test_reproducao_nao_abre_socket(self):
        """A prova de que o teste não depende do fornecedor: socket desligado."""
        original = socket.socket

        def proibido(*a, **k):
            raise AssertionError("a reprodução tentou abrir socket")

        socket.socket = proibido
        try:
            fita = TransporteReproducao(self.cassete)
            robo = RoboPedidos(fita, self.ct, dormir=apoio.RelogioFalso())
            criado = robo.criar_pedido(pedido_exemplo())
            consulta = robo.consultar(self.pid)
        finally:
            socket.socket = original
        self.assertEqual(criado.status, 201)
        self.assertEqual(criado.corpo["id"], self.pid)
        self.assertTrue(consulta.ok)
        self.assertEqual(fita.chamadas, 2)

    def test_resposta_reproduzida_ainda_passa_pela_verificacao(self):
        fita = TransporteReproducao(self.cassete)
        robo = RoboPedidos(fita, self.ct, dormir=apoio.RelogioFalso())
        ch = robo.criar_pedido(pedido_exemplo())
        self.assertEqual(ch.div_volta, [])

    def test_mesma_requisicao_repetida_sai_na_ordem_gravada(self):
        fita = TransporteReproducao(self.cassete)
        robo = RoboPedidos(fita, self.ct, dormir=apoio.RelogioFalso())
        robo.criar_pedido(pedido_exemplo())
        self.assertTrue(robo.consultar(self.pid).ok)
        self.assertTrue(robo.consultar(self.pid).ok)

    def test_interacao_nao_gravada_falha_alto(self):
        fita = TransporteReproducao(self.cassete)
        with self.assertRaises(InteracaoNaoGravada):
            fita.enviar("GET", "/v1/pedidos/PD-999999", {"X-Api-Key": "chave-a1b2c3d4"})


if __name__ == "__main__":
    unittest.main()
