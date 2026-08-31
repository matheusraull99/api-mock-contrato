"""Modo caos declarado: o fornecedor no dia ruim, escrito num arquivo.

Dois modos, os dois determinísticos:

* ``roteiro``  — a sequência de eventos é declarada na ordem (para demo e para teste
  de regressão do robô: "na terceira chamada ele toma 429");
* ``probabilidade`` — cada evento tem uma chance, sorteada com semente fixa; mesma
  semente, mesma sequência de desastres.

Eventos: ``ok``, ``latencia``, ``erro_500``, ``limite_429``, ``truncada``,
``campo_faltando``.
"""
from __future__ import annotations

import json
import random
import threading

EVENTOS = {"ok", "latencia", "erro_500", "limite_429", "truncada", "campo_faltando"}


class CaosInvalido(Exception):
    """Configuração de caos que o motor não sabe executar."""


class Caos:
    """Motor de caos. Sorteia (ou lê do roteiro) o próximo evento, com trava."""

    def __init__(self, config: dict):
        self.modo = config.get("modo", "probabilidade")
        self.semente = config.get("semente", 20261222)
        self.eventos = config.get("eventos", [])
        self.roteiro = config.get("roteiro", [])
        self._rng = random.Random(self.semente)
        self._passo = 0
        self._trava = threading.Lock()
        self._validar()

    def _validar(self):
        if self.modo not in ("roteiro", "probabilidade"):
            raise CaosInvalido(f"modo desconhecido: {self.modo}")
        if self.modo == "roteiro":
            if not self.roteiro:
                raise CaosInvalido("modo roteiro sem 'roteiro'")
            for passo in self.roteiro:
                if passo["tipo"] not in EVENTOS:
                    raise CaosInvalido(f"evento desconhecido: {passo['tipo']}")
        else:
            if not self.eventos:
                raise CaosInvalido("modo probabilidade sem 'eventos'")
            for ev in self.eventos:
                if ev["tipo"] not in EVENTOS:
                    raise CaosInvalido(f"evento desconhecido: {ev['tipo']}")
                if not 0.0 <= ev.get("probabilidade", 0) <= 1.0:
                    raise CaosInvalido(f"probabilidade fora de 0..1 em {ev['tipo']}")

    def reiniciar(self):
        """Volta ao começo — mesma semente, mesma sequência."""
        with self._trava:
            self._rng = random.Random(self.semente)
            self._passo = 0

    def proximo(self) -> dict:
        """Devolve o evento desta chamada (sempre um dict com ao menos 'tipo')."""
        with self._trava:
            if self.modo == "roteiro":
                passo = self.roteiro[self._passo % len(self.roteiro)]
                self._passo += 1
                return dict(passo)
            for ev in self.eventos:
                if self._rng.random() < ev.get("probabilidade", 0.0):
                    return dict(ev)
            return {"tipo": "ok"}


def carregar(caminho: str) -> Caos:
    with open(caminho, encoding="utf-8") as f:
        return Caos(json.load(f))


def aplicar(evento: dict, status: int, corpo, cabecalhos: dict):
    """Traduz o evento em (status, corpo, cabeçalhos, atraso_s, rótulo).

    Os eventos ``truncada`` e ``campo_faltando`` violam o contrato DE PROPÓSITO: é
    exatamente isso que o fornecedor faz no dia ruim, e é isso que o robô precisa
    aguentar sem inventar dado.
    """
    tipo = evento["tipo"]
    cabecalhos = dict(cabecalhos)
    if tipo == "ok":
        return status, corpo, cabecalhos, 0.0, ""
    if tipo == "latencia":
        return status, corpo, cabecalhos, evento.get("ms", 500) / 1000.0, "latencia"
    if tipo == "erro_500":
        corpo = {"erro": "indisponivel", "mensagem": "erro interno do fornecedor"}
        return 500, corpo, cabecalhos, 0.0, "erro_500"
    if tipo == "limite_429":
        espera = evento.get("retry_after", 2)
        cabecalhos["Retry-After"] = str(espera)
        corpo = {"erro": "limite_excedido",
                 "mensagem": f"aguarde {espera}s antes de tentar de novo"}
        return 429, corpo, cabecalhos, 0.0, "limite_429"
    if tipo == "truncada":
        return status, corpo, cabecalhos, 0.0, "truncada"
    if tipo == "campo_faltando":
        campo = evento.get("campo")
        if isinstance(corpo, dict) and campo in corpo:
            corpo = {k: v for k, v in corpo.items() if k != campo}
        return status, corpo, cabecalhos, 0.0, f"campo_faltando:{campo}"
    raise CaosInvalido(f"evento desconhecido: {tipo}")
