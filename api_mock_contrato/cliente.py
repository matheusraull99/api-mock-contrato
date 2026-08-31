"""Robô-cliente de exemplo — o que o mock existe para exercitar.

Ele faz o que um robô de integração faz todo dia: monta o pedido, envia, aguenta 429 e
500, e confere se a resposta obedece ao contrato antes de gravar qualquer coisa. É de
propósito que ele NÃO tenta consertar resposta fora do contrato: prefere falhar alto.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .verificacao import Relatorio, verificar_requisicao, verificar_resposta


@dataclass
class Chamada:
    """O que aconteceu numa chamada, do ponto de vista do robô."""

    metodo: str
    caminho: str
    status: int | None = None
    corpo: object = None
    tentativas: int = 0
    eventos: list = field(default_factory=list)
    div_ida: list = field(default_factory=list)
    div_volta: list = field(default_factory=list)
    erro: str | None = None

    @property
    def ok(self) -> bool:
        return self.erro is None and not self.div_ida and not self.div_volta


class RoboPedidos:
    """Cliente da API de pedidos do fornecedor."""

    def __init__(self, transporte, contrato, api_key="chave-a1b2c3d4",
                 tentativas=3, dormir=time.sleep, autoverificar=True,
                 relatorio=None):
        self.transporte = transporte
        self.contrato = contrato
        self.api_key = api_key
        self.tentativas = tentativas
        self.dormir = dormir
        self.autoverificar = autoverificar
        self.relatorio = relatorio or Relatorio()
        self.esperou = 0.0

    # ---------- operações ----------

    def criar_pedido(self, pedido: dict) -> Chamada:
        return self._chamar("POST", "/v1/pedidos", corpo=pedido)

    def consultar(self, pedido_id: str) -> Chamada:
        return self._chamar("GET", f"/v1/pedidos/{pedido_id}")

    def listar(self, pagina: int = 1, status: str | None = None) -> Chamada:
        caminho = f"/v1/pedidos?pagina={pagina}"
        if status:
            caminho += f"&status={status}"
        return self._chamar("GET", caminho)

    def cancelar(self, pedido_id: str) -> Chamada:
        return self._chamar("POST", f"/v1/pedidos/{pedido_id}/cancelar")

    # ---------- motor ----------

    def _chamar(self, metodo, caminho, corpo=None) -> Chamada:
        ch = Chamada(metodo, caminho)
        cabecalhos = {"X-Api-Key": self.api_key}

        rota, div_ida = verificar_requisicao(
            self.contrato, metodo, caminho, cabecalhos, corpo)
        self.relatorio.registrar("ida", f"{metodo} {caminho}", div_ida)
        ch.div_ida = div_ida
        if div_ida and self.autoverificar:
            ch.erro = "barrado pelo próprio robô antes de sair"
            return ch
        if rota is None:
            ch.erro = "rota fora do contrato"
            return ch

        for tentativa in range(1, self.tentativas + 1):
            ch.tentativas = tentativa
            resp = self.transporte.enviar(metodo, caminho, cabecalhos, corpo)
            rotulo = resp.cabecalhos.get("X-Mock-Caos") or resp.cabecalhos.get("x-mock-caos")
            if rotulo:
                ch.eventos.append(rotulo)
            ch.status = resp.status

            if resp.status == 429 and tentativa < self.tentativas:
                espera = float(resp.cabecalhos.get("Retry-After", 1))
                self.esperou += espera
                self.dormir(espera)
                continue
            if resp.status >= 500 and tentativa < self.tentativas:
                self.dormir(0.05 * tentativa)
                continue

            corpo_resp, erro = resp.json()
            if erro:
                if tentativa < self.tentativas:
                    self.dormir(0.05 * tentativa)
                    continue
                ch.erro = erro
                return ch

            ch.corpo = corpo_resp
            div_volta = verificar_resposta(self.contrato, rota, resp.status, corpo_resp)
            self.relatorio.registrar("volta", f"{metodo} {caminho} -> {resp.status}",
                                     div_volta)
            ch.div_volta = div_volta
            if div_volta:
                ch.erro = f"{len(div_volta)} campo(s) da resposta fora do contrato"
            elif resp.status >= 400:
                ch.erro = corpo_resp.get("erro", f"http {resp.status}")
            return ch

        ch.erro = f"esgotou {self.tentativas} tentativas"
        return ch


def pedido_exemplo(referencia="PED-0001", quantidade=3, cnpj="12345678000199") -> dict:
    """Um pedido válido segundo o contrato — a base dos cenários do demo."""
    return {
        "cnpj_cliente": cnpj,
        "referencia_externa": referencia,
        "itens": [
            {"sku": "SKU-10001", "quantidade": quantidade, "preco_unitario": 129.90},
            {"sku": "SKU-20477", "quantidade": 1, "preco_unitario": 45.50},
        ],
        "entrega": {"cep": "01310100", "prazo_maximo_dias": 7},
    }
