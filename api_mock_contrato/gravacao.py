"""Transportes HTTP do robô: rede de verdade, gravação e reprodução.

Gravar e reproduzir existe por um motivo prático: o teste que depende do ambiente de
homologação do fornecedor quebra no dia em que o fornecedor cai — e aí a suíte fica
vermelha por culpa de terceiros e o time aprende a ignorar vermelho.

A reprodução não abre socket nenhum (há teste que apaga ``socket.socket`` e roda mesmo
assim). O casamento é por método + caminho + hash do corpo, em ordem de ocorrência: a
mesma requisição repetida devolve 429 e depois 200, como aconteceu na gravação.
"""
from __future__ import annotations

import hashlib
import http.client
import json
from dataclasses import dataclass, field


@dataclass
class Resposta:
    """Resposta crua, do jeito que o robô recebe: texto, não objeto."""

    status: int
    texto: str
    cabecalhos: dict = field(default_factory=dict)

    def json(self):
        """Devolve (corpo, erro). Resposta truncada cai aqui, não estoura no robô."""
        try:
            return json.loads(self.texto), None
        except ValueError as exc:
            return None, f"resposta não é JSON válido: {exc}"


def _assinatura(metodo: str, caminho: str, corpo) -> str:
    bruto = json.dumps(corpo, sort_keys=True, ensure_ascii=False) if corpo else ""
    digest = hashlib.sha256(bruto.encode("utf-8")).hexdigest()[:12]
    return f"{metodo} {caminho} {digest}"


class TransporteHttp:
    """Fala com o mock (ou com o fornecedor de verdade) por http.client."""

    def __init__(self, base: str, tempo_limite: float = 10.0):
        self.base = base.rstrip("/")
        self.tempo_limite = tempo_limite
        self.chamadas = 0

    def enviar(self, metodo: str, caminho: str, cabecalhos: dict, corpo=None) -> Resposta:
        self.chamadas += 1
        host = self.base.split("//", 1)[1]
        conexao = http.client.HTTPConnection(host, timeout=self.tempo_limite)
        try:
            dados = None
            cab = dict(cabecalhos)
            if corpo is not None:
                dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
                cab["Content-Type"] = "application/json"
                cab["Content-Length"] = str(len(dados))
            conexao.request(metodo, caminho, body=dados, headers=cab)
            resp = conexao.getresponse()
            texto = resp.read().decode("utf-8", errors="replace")
            return Resposta(resp.status, texto, dict(resp.getheaders()))
        finally:
            conexao.close()


class TransporteGravacao:
    """Embrulha outro transporte e guarda tudo o que passou por ele."""

    def __init__(self, interno, caminho_cassete: str):
        self.interno = interno
        self.caminho_cassete = caminho_cassete
        self.interacoes = []

    def enviar(self, metodo, caminho, cabecalhos, corpo=None) -> Resposta:
        resp = self.interno.enviar(metodo, caminho, cabecalhos, corpo)
        self.interacoes.append({
            "assinatura": _assinatura(metodo, caminho, corpo),
            "metodo": metodo,
            "caminho": caminho,
            "requisicao": corpo,
            "resposta": {"status": resp.status, "texto": resp.texto,
                         "cabecalhos": {k: v for k, v in resp.cabecalhos.items()
                                        if k.lower() in ("retry-after", "x-mock-caos")}},
        })
        return resp

    def salvar(self) -> str:
        with open(self.caminho_cassete, "w", encoding="utf-8") as f:
            json.dump({"interacoes": self.interacoes}, f,
                      ensure_ascii=False, indent=2)
        return self.caminho_cassete


class InteracaoNaoGravada(Exception):
    """O robô pediu algo que não está no cassete — reproduzir não pode inventar."""


class TransporteReproducao:
    """Toca o cassete. Nenhum socket é aberto aqui."""

    def __init__(self, caminho_cassete: str):
        with open(caminho_cassete, encoding="utf-8") as f:
            dados = json.load(f)
        self.fila = {}
        for inter in dados["interacoes"]:
            self.fila.setdefault(inter["assinatura"], []).append(inter["resposta"])
        self.total = len(dados["interacoes"])
        self.chamadas = 0

    def enviar(self, metodo, caminho, cabecalhos, corpo=None) -> Resposta:
        chave = _assinatura(metodo, caminho, corpo)
        fila = self.fila.get(chave)
        if not fila:
            raise InteracaoNaoGravada(chave)
        self.chamadas += 1
        gravada = fila.pop(0)
        return Resposta(gravada["status"], gravada["texto"],
                        dict(gravada.get("cabecalhos", {})))
